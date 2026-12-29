"""Order proposals and sale proposals, from the 4-week derivative demand or from the XGBoost forecast.

Order rule (Reto 2):
    order = max(0, weekly demand x (lead time + coverage) - stock - pending orders)         [units, rounded up]
with lead time = settings.LEAD_TIME_WEEKS (6) and coverage = settings.COVERAGE_WEEKS (8), both editable.
'Weekly demand' is a vector over the next (lead + coverage) weeks:
    derivative : the flat average of the last 4 weeks
    xgboost    : the XGBoost forecasts (next week and in 8 weeks) interpolated week by week, flat after the last horizon
    blend      : settings.XGB_BLEND_WEIGHT x XGBoost + (1 - weight) x derivative
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import settings as S

METHODS = {"derivative": "Derivatives (4-week average)", "xgboost": "XGBoost"}


# ----------------------------------------------------------------------------------------------------------------
# state of every SKU
# ----------------------------------------------------------------------------------------------------------------
def sku_state(prod: pd.DataFrame, stocks: pd.DataFrame, purchases: pd.DataFrame, snapshot: pd.Timestamp,
              horizon_weeks: int | None = None) -> pd.DataFrame:
    """One row per SKU: product info, stock, unit cost and the pending purchase units of each coming week (pend_w1..)."""
    H = horizon_weeks or (S.LEAD_TIME_WEEKS + S.COVERAGE_WEEKS)
    cols = [c for c in ["SKU", "Modelo", "Producto", "Color", "Talla", "Categoría", "Coste unitario (€)", "PVP (€)"] if c in prod.columns]
    st = prod[cols].drop_duplicates("SKU").copy()
    stock_col = "Stock disponible (uds)"
    st = st.merge(stocks[["SKU", stock_col]].drop_duplicates("SKU"), on="SKU", how="left")
    st["stock"] = st[stock_col].fillna(0).clip(lower=0).astype(float)
    st = st.drop(columns=[stock_col])
    st["unit_cost"] = pd.to_numeric(st["Coste unitario (€)"], errors="coerce").fillna(0.0)

    pend = np.zeros((len(st), H))
    p = purchases[purchases["Fecha llegada efectiva"] > pd.Timestamp(snapshot)].copy()
    if len(p):
        wk = np.ceil((p["Fecha llegada efectiva"] - pd.Timestamp(snapshot)).dt.days / 7.0).astype(int).clip(lower=1)
        idx = pd.Index(st["SKU"]).get_indexer(p["SKU"])
        ok = (idx >= 0) & (wk <= H)
        np.add.at(pend, (idx[ok], wk[ok] - 1), p["Unidades"].to_numpy(float)[ok])
    for k in range(H):
        st[f"pend_w{k + 1}"] = pend[:, k]
    st["pending_units"] = pend.sum(axis=1)
    return st.reset_index(drop=True)


# ----------------------------------------------------------------------------------------------------------------
# demand
# ----------------------------------------------------------------------------------------------------------------
def demand_matrix(forecast_sku: pd.DataFrame, skus: pd.Series, method: str, H: int, horizons=(1, 8)) -> np.ndarray:
    """(n_sku x H) weekly demand for the given method, in the order of `skus`."""
    f = forecast_sku.drop_duplicates("SKU").set_index("SKU").reindex(skus)
    flat = f["avg_units_4w"].fillna(0).clip(lower=0).to_numpy(float)
    der = np.repeat(flat[:, None], H, axis=1)
    if method == "derivative":
        return der
    keys = {1: "next_week"}
    xs, cols = [], []
    for h in horizons:
        key = "next_week" if h == 1 else f"in_{h}_weeks"
        if f"xgb_units_{key}" in f.columns:
            xs.append(h)
            cols.append(f[f"xgb_units_{key}"].fillna(0).clip(lower=0).to_numpy(float))
    if not xs:
        raise ValueError("No XGBoost forecast columns found.")
    pts = np.vstack(cols)                                    # n_h x n_sku
    weeks = np.arange(1, H + 1)
    xgb = np.vstack([np.interp(weeks, xs, pts[:, i]) for i in range(pts.shape[1])])
    if method == "xgboost":
        w = S.XGB_BLEND_WEIGHT
        return w * xgb + (1 - w) * der
    raise ValueError(method)


# ----------------------------------------------------------------------------------------------------------------
# order proposals
# ----------------------------------------------------------------------------------------------------------------
def _sizes_text(g: pd.DataFrame, col: str) -> str:
    order = ["XS", "S", "M", "L", "XL", "XXL", "U"]
    g = g.assign(_o=g["Talla"].map({s: i for i, s in enumerate(order)}).fillna(99)).sort_values("_o")
    return "  ".join(f"{t}:{int(v)}" for t, v in zip(g["Talla"], g[col]) if v)


def order_proposals(state: pd.DataFrame, demand: np.ndarray, method: str) -> pd.DataFrame:
    """SKU-level proposals (see the module docstring)."""
    H_order = S.LEAD_TIME_WEEKS + S.COVERAGE_WEEKS
    H = demand.shape[1]
    horizon = min(H_order, H)
    need = demand[:, :horizon].sum(axis=1)
    pend = state[[f"pend_w{k + 1}" for k in range(horizon)]].sum(axis=1).to_numpy(float)
    stock = state["stock"].to_numpy(float)
    order = np.ceil(np.maximum(0.0, need - stock - pend) - 1e-9)
    weekly = demand[:, :horizon].mean(axis=1)
    out = state[["SKU", "Modelo", "Producto", "Color", "Talla"]].copy()
    out["Stock"] = stock
    out["Pending (PO)"] = pend
    out["Weekly demand"] = weekly.round(2)
    out[f"Demand next {horizon} wk"] = need.round(1)
    out["Weeks of cover (stock)"] = np.where(weekly > 0.005, np.minimum(stock / np.where(weekly > 0.005, weekly, 1), 999), np.where(stock > 0, 999, 0)).round(1)
    out["Proposed units"] = order.astype(int)
    out["Unit cost (€)"] = state["unit_cost"].round(2).to_numpy()
    out["Order cost (€)"] = (order * state["unit_cost"].to_numpy()).round(2)
    out["Method"] = METHODS[method]
    out["Adjusted units"] = out["Proposed units"]
    out["Approved"] = False
    out["Comment"] = ""
    return out.sort_values(["Proposed units", "Modelo"], ascending=[False, True]).reset_index(drop=True)


def group_by_model(sku_prop: pd.DataFrame) -> pd.DataFrame:
    """Model (product + colour) view with the sizes spelled out."""
    rows = []
    for m, g in sku_prop.groupby("Modelo", sort=False):
        rows.append({"Modelo": m, "Producto": g["Producto"].iloc[0], "Color": g["Color"].iloc[0],
                     "SKUs": len(g), "SKUs to order": int((g["Proposed units"] > 0).sum()),
                     "Stock": g["Stock"].sum(), "Pending (PO)": g["Pending (PO)"].sum(),
                     "Weekly demand": round(g["Weekly demand"].sum(), 2),
                     "Proposed units": int(g["Proposed units"].sum()),
                     "Sizes to order": _sizes_text(g, "Proposed units"),
                     "Order cost (€)": round(g["Order cost (€)"].sum(), 2)})
    out = pd.DataFrame(rows)
    return out.sort_values("Proposed units", ascending=False).reset_index(drop=True) if len(out) else out


def summarise(sku_prop: pd.DataFrame) -> dict:
    o = sku_prop[sku_prop["Proposed units"] > 0]
    return {"SKUs to order": int(len(o)), "Models": int(o["Modelo"].nunique()), "Units": int(o["Proposed units"].sum()),
            "Order cost (€)": float(o["Order cost (€)"].sum())}


def compare_order_proposals(der: pd.DataFrame, xgb: pd.DataFrame) -> dict:
    """Derivative vs XGBoost proposals: SKU table, model table and a summary."""
    keys = ["SKU", "Modelo", "Producto", "Color", "Talla"]
    a = der[keys + ["Stock", "Pending (PO)", "Weekly demand", "Proposed units", "Order cost (€)"]].rename(
        columns={"Weekly demand": "Demand/wk (deriv)", "Proposed units": "Derivatives units", "Order cost (€)": "Derivatives cost (€)"})
    b = xgb[["SKU", "Weekly demand", "Proposed units", "Order cost (€)"]].rename(
        columns={"Weekly demand": "Demand/wk (XGB)", "Proposed units": "XGBoost units", "Order cost (€)": "XGBoost cost (€)"})
    m = a.merge(b, on="SKU", how="outer")
    m["Difference (XGB - Deriv)"] = m["XGBoost units"] - m["Derivatives units"]
    m["Verdict"] = np.select(
        [(m["Derivatives units"] > 0) & (m["XGBoost units"] > 0), (m["Derivatives units"] == 0) & (m["XGBoost units"] > 0),
         (m["Derivatives units"] > 0) & (m["XGBoost units"] == 0)],
        ["Both order", "Only XGBoost orders", "Only derivatives order"], default="Neither")
    m = m[m["Verdict"] != "Neither"].sort_values("Difference (XGB - Deriv)", key=abs, ascending=False).reset_index(drop=True)

    model = m.groupby(["Modelo", "Producto", "Color"], as_index=False).agg(
        **{"Derivatives units": ("Derivatives units", "sum"), "XGBoost units": ("XGBoost units", "sum"),
           "Derivatives cost (€)": ("Derivatives cost (€)", "sum"), "XGBoost cost (€)": ("XGBoost cost (€)", "sum")})
    model["Difference (XGB - Deriv)"] = model["XGBoost units"] - model["Derivatives units"]
    model = model.sort_values("Difference (XGB - Deriv)", key=abs, ascending=False).reset_index(drop=True)

    sd, sx = summarise(der), summarise(xgb)
    summary = pd.DataFrame({"Derivatives (4-week avg)": sd, "XGBoost": sx})
    summary["Difference (XGB - Deriv)"] = summary["XGBoost"] - summary["Derivatives (4-week avg)"]
    summary.loc["SKUs both order"] = [int(((der["Proposed units"] > 0) & (xgb.set_index("SKU").reindex(der["SKU"])["Proposed units"].to_numpy() > 0)).sum()), np.nan, np.nan]
    summary = summary.reset_index().rename(columns={"index": "Measure"})
    return {"sku": m, "model": model, "summary": summary}


# ----------------------------------------------------------------------------------------------------------------
# sale (mark-down) proposals - models with more stock than they can sell
# ----------------------------------------------------------------------------------------------------------------
def sale_proposals(state: pd.DataFrame, demand: np.ndarray, method: str) -> dict:
    """Models whose stock (+ pending POs) covers more than EXCESS_COVER_WEEKS weeks of demand -> put on sale.

    Returns {"model": model-level table, "sku": the SKUs of those models}.
    """
    H = demand.shape[1]
    d = state[["SKU", "Modelo", "Producto", "Color", "Talla", "stock", "pending_units", "unit_cost"]].copy()
    d["weekly"] = demand.mean(axis=1)
    d["stock_value"] = d["stock"] * d["unit_cost"]
    g = d.groupby("Modelo").agg(Producto=("Producto", "first"), Color=("Color", "first"), SKUs=("SKU", "count"),
                                Stock=("stock", "sum"), Pending=("pending_units", "sum"), weekly=("weekly", "sum"),
                                value=("stock_value", "sum")).reset_index()
    supply = g["Stock"] + g["Pending"]
    g["Weekly demand"] = g["weekly"].round(2)
    g["Weeks of cover"] = np.where(g["weekly"] > 0.005, np.minimum(supply / np.where(g["weekly"] > 0.005, g["weekly"], 1), 999), np.where(supply > 0, 999, 0)).round(1)
    g["Excess units"] = np.maximum(0, supply - g["weekly"] * S.EXCESS_COVER_WEEKS).round(0)
    g["Stock value at cost (€)"] = g["value"].round(2)
    flag = (g["Weeks of cover"] > S.EXCESS_COVER_WEEKS) & (g["Stock"] > 0)
    g["Put on sale"] = flag
    g["Suggested discount %"] = np.where(flag, S.SALE_DISCOUNT_PCT * 100, np.nan)
    g["Method"] = METHODS[method]
    sizes = []
    for m in g["Modelo"]:
        s = d[d["Modelo"] == m]
        sizes.append(_sizes_text(s, "stock"))
    g["Stock by size"] = sizes
    model = g[flag].drop(columns=["weekly", "value"]).sort_values("Excess units", ascending=False).reset_index(drop=True)
    skus = d[d["Modelo"].isin(model["Modelo"]) & (d["stock"] > 0)][["SKU", "Modelo", "Talla", "stock", "weekly", "unit_cost"]].rename(
        columns={"stock": "Stock", "weekly": "Weekly demand", "unit_cost": "Unit cost (€)"})
    return {"model": model, "sku": skus.reset_index(drop=True), "all_models": g.drop(columns=["weekly", "value"])}


def compare_sale_proposals(der: dict, xgb: dict) -> pd.DataFrame:
    a = der["model"][["Modelo", "Weeks of cover", "Excess units"]].rename(columns={"Weeks of cover": "Cover (deriv) wk", "Excess units": "Excess (deriv)"})
    b = xgb["model"][["Modelo", "Weeks of cover", "Excess units"]].rename(columns={"Weeks of cover": "Cover (XGB) wk", "Excess units": "Excess (XGB)"})
    m = a.merge(b, on="Modelo", how="outer")
    m["Verdict"] = np.select([m["Excess (deriv)"].notna() & m["Excess (XGB)"].notna(), m["Excess (XGB)"].notna()],
                             ["Both say sale", "Only XGBoost says sale"], default="Only derivatives say sale")
    return m.sort_values("Excess (XGB)", ascending=False).reset_index(drop=True)
