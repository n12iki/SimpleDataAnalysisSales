"""Which SKUs / models run out of stock in the next 4 (or 8) weeks, and in what order of importance.

Week-by-week projection per SKU:   available = stock + purchase orders landing that week;  sold = min(demand, available).
A SKU 'runs out' in the first week where available <= demand.  Demand = the XGBoost forecast (next week and in 4 / 8 / 14 weeks,
interpolated week by week) or the flat 4-week average.

    WILL RUN OUT   has stock today, projected to run out inside the window and NO purchase order arrives inside the window
    ALREADY OUT    stock is already 0 today, it sells, and NO purchase order arrives inside the window
    KEEP WATCH     projected to run out WITHOUT its purchase order, but an order lands inside the window. Flagged as
                   'runs out BEFORE the order lands' / 'order lands but is not enough' / 'covered by the incoming order'.
Priority = how soon the stock is gone (days), then the revenue at risk. With a 6-week lead time a NEW order cannot arrive in time
for a stock-out inside 4 weeks, so the lost sales until a new order could land are shown too.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import settings as S

SIZE_ORDER = ["XS", "S", "M", "L", "XL", "XXL", "U"]


def _sim(stock0, D, arr, weeks):
    n = len(stock0)
    avail = stock0.astype(float).copy()
    end = np.zeros((n, weeks + 1))
    end[:, 0] = stock0
    short = np.zeros((n, weeks))
    first_out = np.full(n, np.inf)
    for k in range(weeks):
        avail = avail + arr[:, k]
        sold = np.minimum(D[:, k], avail)
        short[:, k] = D[:, k] - sold
        out_now = (D[:, k] > 1e-9) & (avail - D[:, k] <= 1e-9)
        first_out = np.where(np.isinf(first_out) & out_now, k + 1, first_out)
        avail = avail - sold
        end[:, k + 1] = avail
    return end, short, first_out


def _days_until_stockout(stock0, D, horizon):
    """Continuous days until the stock is gone, with NO incoming orders (inf if it lasts beyond the horizon)."""
    cum = np.cumsum(D, axis=1)
    reached = cum >= stock0[:, None] - 1e-9
    reached &= D > 1e-9
    k = np.where(reached.any(axis=1), reached.argmax(axis=1), -1)
    days = np.full(len(stock0), np.inf)
    ok = k >= 0
    prev = np.where(k > 0, cum[np.arange(len(k)), np.maximum(k - 1, 0)], 0.0)
    wk_d = D[np.arange(len(k)), np.maximum(k, 0)]
    frac = np.divide(stock0 - prev, wk_d, out=np.zeros(len(k)), where=wk_d > 1e-9)
    days[ok] = 7 * k[ok] + 7 * np.clip(frac[ok], 0, 1)
    return days


def _sizes_text(g: pd.DataFrame, col: str) -> str:
    g = g.assign(_o=g["Talla"].map({s: i for i, s in enumerate(SIZE_ORDER)}).fillna(99)).sort_values("_o")
    return "  ".join(f"{t} {col_v}" for t, col_v in zip(g["Talla"], g[col]))


def analyse(state: pd.DataFrame, demand: np.ndarray, price: np.ndarray, snapshot: pd.Timestamp, horizon_weeks: int = 4,
            proposed_units: pd.Series | None = None) -> dict:
    """Returns run_sku, run_model, watch_sku, watch_model (priority-ordered) and the stock trajectories."""
    H = demand.shape[1]
    arr = np.column_stack([state[f"pend_w{k + 1}"].to_numpy(float) for k in range(H)])
    stock0 = state["stock"].to_numpy(float)
    h = horizon_weeks
    lead = S.LEAD_TIME_WEEKS

    end_po, short_po, first_po = _sim(stock0, demand, arr, H)
    end_no, short_no, first_no = _sim(stock0, demand, np.zeros_like(arr), H)
    days = _days_until_stockout(stock0, demand, h)
    snap = pd.Timestamp(snapshot)

    demand_h = demand[:, :h].sum(axis=1)
    incoming_h = arr[:, :h].sum(axis=1)
    out_no = (first_no <= h) & (demand_h >= S.STOCKOUT_MIN_DEMAND_UNITS)
    no_order = out_no & (incoming_h <= 1e-9)
    out_now = no_order & (stock0 <= 1e-9)            # already at zero today
    run = no_order & (stock0 > 1e-9)                  # still has stock, will run out inside the window
    watch = out_no & (incoming_h > 1e-9)

    first_arrival = np.where(arr[:, :h] > 0, np.arange(1, h + 1), 99).min(axis=1)
    later_arr = np.where(arr > 0, np.arange(1, H + 1), 99).min(axis=1)           # first PO anywhere in the 14-week window
    later_units = np.where(arr > 0, arr, 0).sum(axis=1)
    px = np.nan_to_num(price)

    base = state[["SKU", "Modelo", "Talla"]].copy()
    base["Stock"] = stock0
    base["Weekly demand (next %dw)" % h] = (demand_h / h).round(2)
    base["Days until stock-out"] = np.where(np.isinf(days), np.nan, days).round(1)
    base["Est. stock-out date"] = pd.to_datetime([(snap + pd.Timedelta(days=float(d))).normalize() if np.isfinite(d) else pd.NaT for d in days])
    base["Stock-out in week #"] = np.where(np.isinf(first_no), np.nan, first_no)
    base[f"Units short within {h} wk"] = short_po[:, :h].sum(axis=1).round(1)
    base[f"Units short wk 1-{lead} (until a new order could land)"] = short_po[:, :lead].sum(axis=1).round(1)
    base["Revenue at risk wk 1-%d (€)" % lead] = (short_po[:, :lead].sum(axis=1) * px).round(0)
    prop = proposed_units.reindex(state["SKU"]).fillna(0).to_numpy() if proposed_units is not None else np.zeros(len(state))
    base["Proposed order (units)"] = prop.astype(int)

    def _note(i):
        la = later_arr[i]
        if la < 99:
            return f"next PO lands in week {la} ({int(later_units[i])} units), after the {h}-week window"
        return "no purchase order in the next 14 weeks"

    # ---- will run out (still has stock) ------------------------------------------------------------------------
    rs = base[run].copy()
    rs["Note"] = [_note(i) for i in np.where(run)[0]]
    rs = rs.sort_values(["Days until stock-out", "Revenue at risk wk 1-%d (€)" % lead], ascending=[True, False])
    rs.insert(0, "Priority", np.arange(1, len(rs) + 1))
    run_sku = rs.reset_index(drop=True)

    # ---- already out of stock, nothing coming inside the window ------------------------------------------------------
    os_ = base[out_now].drop(columns=["Days until stock-out", "Est. stock-out date", "Stock-out in week #", "Stock"]).copy()
    os_["Note"] = [_note(i) for i in np.where(out_now)[0]]
    os_ = os_.sort_values(["Revenue at risk wk 1-%d (€)" % lead], ascending=False)
    os_.insert(0, "Priority", np.arange(1, len(os_) + 1))
    out_sku = os_.reset_index(drop=True)

    # ---- keep watch ---------------------------------------------------------------------------------------------
    ws = base[watch].copy()
    idx = np.where(watch)[0]
    risk, gap, rank = [], [], []
    for i in idx:
        if first_no[i] < first_arrival[i]:
            risk.append("Runs out BEFORE the order lands")
            gap.append(first_arrival[i] - first_no[i])
            rank.append(0)
        elif first_po[i] <= h:
            risk.append("Order lands but is not enough")
            gap.append(0)
            rank.append(1)
        else:
            risk.append("Covered by the incoming order")
            gap.append(0)
            rank.append(2)
    ws.insert(3, "Incoming units (window)", incoming_h[idx])
    ws.insert(4, "First order lands in week #", first_arrival[idx].astype(int))
    ws.insert(5, "Order lands by", [snap + pd.Timedelta(days=7 * int(k)) for k in first_arrival[idx]])
    ws["Weeks without stock before it lands"] = gap
    ws[f"Stock at end of week {h} (with orders)"] = end_po[idx, h].round(1)
    ws["Watch status"] = risk
    ws["_rank"] = rank
    ws = ws.sort_values(["_rank", "Days until stock-out"]).drop(columns="_rank")
    ws.insert(0, "Order", np.arange(1, len(ws) + 1))
    watch_sku = ws.drop(columns=[c for c in ws.columns if c.startswith("Proposed order")]).reset_index(drop=True)

    def models(df, extra):
        if df.empty:
            return pd.DataFrame()
        rows = []
        for m, g in df.groupby("Modelo", sort=False):
            r = {"Modelo": m, "Sizes at risk": "  ".join(f"{t} (wk {int(w)})" for t, w in zip(g["Talla"], g["Stock-out in week #"])),
                 "SKUs": len(g), "Stock (sizes at risk)": g["Stock"].sum(),
                 "Earliest stock-out": g["Est. stock-out date"].min(), "Days until first stock-out": g["Days until stock-out"].min()}
            r.update(extra(g))
            rows.append(r)
        return pd.DataFrame(rows)

    def out_models(df):
        if df.empty:
            return pd.DataFrame()
        rows = [{"Modelo": m, "Sizes out of stock": "  ".join(g["Talla"]), "SKUs": len(g),
                 f"Units short within {h} wk": g[f"Units short within {h} wk"].sum().round(1),
                 "Revenue at risk wk 1-%d (€)" % lead: g["Revenue at risk wk 1-%d (€)" % lead].sum(),
                 "Proposed order (units)": int(g["Proposed order (units)"].sum())} for m, g in df.groupby("Modelo", sort=False)]
        o = pd.DataFrame(rows).sort_values("Revenue at risk wk 1-%d (€)" % lead, ascending=False).reset_index(drop=True)
        o.insert(0, "Priority", np.arange(1, len(o) + 1))
        return o

    run_model = models(run_sku, lambda g: {f"Units short within {h} wk": g[f"Units short within {h} wk"].sum().round(1),
                                           "Revenue at risk wk 1-%d (€)" % lead: g["Revenue at risk wk 1-%d (€)" % lead].sum(),
                                           "Proposed order (units)": int(g["Proposed order (units)"].sum())})
    if len(run_model):
        run_model = run_model.sort_values(["Days until first stock-out", "Revenue at risk wk 1-%d (€)" % lead], ascending=[True, False])
        run_model.insert(0, "Priority", np.arange(1, len(run_model) + 1))
        run_model = run_model.reset_index(drop=True)
    watch_model = models(watch_sku, lambda g: {"Incoming units (window)": g["Incoming units (window)"].sum(),
                                               "Worst status": g["Watch status"].iloc[0],
                                               "Sizes that run out BEFORE the order": int((g["Watch status"] == "Runs out BEFORE the order lands").sum())})
    if len(watch_model):
        order = {"Runs out BEFORE the order lands": 0, "Order lands but is not enough": 1, "Covered by the incoming order": 2}
        watch_model["_r"] = watch_model["Worst status"].map(order)
        watch_model = watch_model.sort_values(["_r", "Days until first stock-out"]).drop(columns="_r").reset_index(drop=True)
        watch_model.insert(0, "Order", np.arange(1, len(watch_model) + 1))

    out_model = out_models(out_sku)
    cols = [f"w{k}" for k in range(9)]
    traj_po = pd.DataFrame(end_po[:, :9], columns=cols).assign(SKU=state["SKU"].to_numpy())
    traj_no = pd.DataFrame(end_no[:, :9], columns=cols).assign(SKU=state["SKU"].to_numpy())
    summary = {"horizon_weeks": h, "run_skus": len(run_sku), "run_models": len(run_model), "out_skus": len(out_sku), "out_models": len(out_model),
               "out_revenue_at_risk": float(out_sku["Revenue at risk wk 1-%d (€)" % lead].sum()) if len(out_sku) else 0.0, "watch_skus": len(watch_sku),
               "watch_models": len(watch_model), "watch_gap_skus": int((watch_sku["Watch status"] == "Runs out BEFORE the order lands").sum()) if len(watch_sku) else 0,
               "revenue_at_risk": float(run_sku["Revenue at risk wk 1-%d (€)" % lead].sum()) if len(run_sku) else 0.0,
               "first_date": run_sku["Est. stock-out date"].min() if len(run_sku) else pd.NaT}
    return {"run_sku": run_sku, "run_model": run_model, "out_sku": out_sku, "out_model": out_model, "watch_sku": watch_sku, "watch_model": watch_model,
            "traj_with_orders": traj_po, "traj_without_orders": traj_no, "summary": summary}
