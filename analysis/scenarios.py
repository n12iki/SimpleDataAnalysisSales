"""What-if: total revenue and net margin with NO action vs accepting the XGBoost order proposals, the XGBoost sale
proposals, or both.

Simulation (week by week, per SKU, over settings.SCENARIO_WEEKS):
    available = stock + arriving POs (+ the new order, which arrives LEAD_TIME_WEEKS later)
    units sold = min(demand, available)                    unmet demand is lost
    net revenue = units x realised net price per unit      (last PRICE_LOOKBACK_WEEKS weeks of the SKU, net of VAT)
    net margin = net revenue - units x unit cost           (purchase cost of new orders is shown separately)
Sale proposals: models with more than EXCESS_COVER_WEEKS weeks of cover are sold at SALE_DISCOUNT_PCT off; demand becomes
    max(demand x (1 + elasticity x discount), SALE_MIN_CLEARANCE_PCT_PER_WEEK x stock)   -> assumptions in settings.py.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import settings as S

SCENARIOS = ["No action", "Accept XGBoost order proposals", "Accept XGBoost sale proposals", "Accept both"]


def realised_net_price(lines: pd.DataFrame, skus: pd.Series, snapshot: pd.Timestamp, prod: pd.DataFrame) -> np.ndarray:
    """Net revenue per unit of each SKU over the last PRICE_LOOKBACK_WEEKS weeks (VAT excluded); list price if no sales."""
    lo = pd.Timestamp(snapshot) - pd.Timedelta(weeks=S.PRICE_LOOKBACK_WEEKS)
    recent = lines[(lines["Fecha"] > lo) & (lines["Fecha"] <= snapshot) & (lines["Unidades"] > 0)]
    g = recent.groupby("SKU").agg(r=("net_revenue", "sum"), u=("Unidades", "sum"))
    price = (g["r"] / g["u"]).reindex(skus)
    pvp = prod.drop_duplicates("SKU").set_index("SKU")["PVP (€)"].reindex(skus).astype(float)
    pvp_net = pvp / (1 + S.VAT_RATE) if S.PVP_INCLUDES_VAT else pvp
    # fall back to the model's average, then to the list price
    return price.fillna(pvp_net).to_numpy(float)


def _run(demand, arrivals, stock0, price, cost, price_mult):
    n, H = demand.shape
    avail = stock0.copy()
    sold = np.zeros((n, H))
    for k in range(H):
        avail += arrivals[:, k]
        s = np.minimum(demand[:, k], avail)
        sold[:, k] = s
        avail -= s
    rev = sold * (price * price_mult)[:, None]
    cogs = sold * cost[:, None]
    return {"sold": sold, "revenue": rev, "cogs": cogs, "end_stock": avail, "unmet": (demand - sold).sum(axis=1)}


def simulate(state: pd.DataFrame, demand: np.ndarray, price: np.ndarray, order_units: np.ndarray,
             sale_models: set, weeks: int | None = None) -> dict:
    """Returns {"summary": table, "weekly": cumulative series, "detail": per model, "assumptions": table}."""
    H = min(weeks or S.SCENARIO_WEEKS, demand.shape[1])
    D = demand[:, :H]
    stock0 = state["stock"].to_numpy(float)
    cost = state["unit_cost"].to_numpy(float)
    arr = np.zeros((len(state), H))
    for k in range(H):
        arr[:, k] = state[f"pend_w{k + 1}"].to_numpy(float) if f"pend_w{k + 1}" in state else 0.0

    on_sale = state["Modelo"].isin(sale_models).to_numpy()
    d = S.SALE_DISCOUNT_PCT
    D_sale = D.copy()
    D_sale[on_sale] = np.maximum(D[on_sale] * (1 + S.SALE_PRICE_ELASTICITY * d),
                                 (S.SALE_MIN_CLEARANCE_PCT_PER_WEEK * stock0[on_sale])[:, None])
    mult_sale = np.where(on_sale, 1 - d, 1.0)

    arr_order = arr.copy()
    land = min(S.LEAD_TIME_WEEKS, H - 1)                       # a new order arrives at the start of week lead + 1
    arr_order[:, land] += order_units

    cfg = {
        "No action": (D, arr, np.ones(len(state)), np.zeros(len(state))),
        "Accept XGBoost order proposals": (D, arr_order, np.ones(len(state)), order_units),
        "Accept XGBoost sale proposals": (D_sale, arr, mult_sale, np.zeros(len(state))),
        "Accept both": (D_sale, arr_order, mult_sale, order_units),
    }
    runs, rows, weekly, per_model = {}, [], [], []
    for name, (dem, ar, mult, ordered) in cfg.items():
        r = _run(dem, ar, stock0, price, cost, mult)
        runs[name] = r
        rev, cogs = r["revenue"].sum(), r["cogs"].sum()
        rows.append({"Scenario": name, "Units sold": r["sold"].sum(), "Total net revenue (€)": rev, "COGS (€)": cogs,
                     "Net margin (€)": rev - cogs, "Net margin %": (rev - cogs) / rev * 100 if rev else np.nan,
                     "New purchases (€)": float((ordered * cost).sum()), "New units ordered": float(ordered.sum()),
                     "Unmet demand (units)": float(r["unmet"].sum()),
                     "Closing stock (units)": float(r["end_stock"].sum()),
                     "Closing stock at cost (€)": float((r["end_stock"] * cost).sum())})
        cum_rev = np.cumsum(r["revenue"].sum(axis=0))
        cum_mar = np.cumsum((r["revenue"] - r["cogs"]).sum(axis=0))
        for k in range(H):
            weekly.append({"Scenario": name, "Week": k + 1, "Cumulative net revenue (€)": cum_rev[k], "Cumulative net margin (€)": cum_mar[k]})
        pm = pd.DataFrame({"Modelo": state["Modelo"], "rev": r["revenue"].sum(axis=1), "mar": (r["revenue"] - r["cogs"]).sum(axis=1)}) \
            .groupby("Modelo").sum()
        pm.columns = [f"{name} - Revenue (€)", f"{name} - Margin (€)"]
        per_model.append(pm)
    summary = pd.DataFrame(rows)
    base = summary.iloc[0]
    summary["Δ revenue vs no action (€)"] = summary["Total net revenue (€)"] - base["Total net revenue (€)"]
    summary["Δ net margin vs no action (€)"] = summary["Net margin (€)"] - base["Net margin (€)"]
    detail = pd.concat(per_model, axis=1).reset_index()
    detail["Δ margin: order"] = detail["Accept XGBoost order proposals - Margin (€)"] - detail["No action - Margin (€)"]
    detail["Δ margin: sale"] = detail["Accept XGBoost sale proposals - Margin (€)"] - detail["No action - Margin (€)"]
    detail["Δ margin: both"] = detail["Accept both - Margin (€)"] - detail["No action - Margin (€)"]
    detail = detail.sort_values("Δ margin: both", ascending=False).reset_index(drop=True)
    assumptions = pd.DataFrame([
        ("Horizon", f"{H} weeks (lead time {S.LEAD_TIME_WEEKS} + coverage {S.COVERAGE_WEEKS})"),
        ("Demand", "XGBoost forecast (next week and in 8 weeks), interpolated per week, flat afterwards"),
        ("New orders arrive", f"after {S.LEAD_TIME_WEEKS} weeks; ordered units = XGBoost order proposal"),
        ("Price", f"realised net price per unit of the last {S.PRICE_LOOKBACK_WEEKS} weeks, VAT excluded"),
        ("Net margin", "net revenue - cost of the units SOLD (new purchases are shown separately; unsold stock stays an asset)"),
        ("Models on sale", f"{len(sale_models)} models with > {S.EXCESS_COVER_WEEKS} weeks of cover, {S.SALE_DISCOUNT_PCT:.0%} off"),
        ("Sale demand", f"max(demand x (1 + {S.SALE_PRICE_ELASTICITY} x discount), {S.SALE_MIN_CLEARANCE_PCT_PER_WEEK:.0%} of stock per week)  [ASSUMPTION]"),
        ("Lost sales", "demand that cannot be served is lost (no backorders); measured against each scenario's own demand, so it is higher when items are on sale"),
    ], columns=["Assumption", "Value"])
    return {"summary": summary, "weekly": pd.DataFrame(weekly), "detail": detail, "assumptions": assumptions, "horizon": H}
