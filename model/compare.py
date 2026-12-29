"""The existing derivative/velocity forecast as a baseline, and metrics to compare it with XGBoost."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as C


def derivative_baseline(df: pd.DataFrame, h: int) -> np.ndarray:
    """What the app predicts today, evaluated for every SKU and week.

    next week : units + first derivative (the "sales velocity" of predict_inventory_status_4_weeks_sku)
                = this week's units plus the change since last week, never below 0.
    later     : flat weekly velocity = average units/week over the last 4 weeks (what the dashboard's
                8-week stock projection uses for every projected week; LOOKBACK_WEEKS = 4).
    """
    if h == 1:
        return np.maximum(0.0, df["units_current_week"].to_numpy(float) + df["first_derivative"].to_numpy(float))
    return df["units_avg_4w"].to_numpy(float)


def error_metrics(actual, predicted) -> dict:
    a, p = np.asarray(actual, dtype=float), np.asarray(predicted, dtype=float)
    err = p - a
    total = a.sum()
    return {
        "MAE": float(np.mean(np.abs(err))),
        "RMSE": float(np.sqrt(np.mean(err ** 2))),
        "WAPE_%": float(np.abs(err).sum() / total * 100) if total > 0 else np.nan,
        "Bias": float(err.mean()),
    }


def _levels(bt: pd.DataFrame) -> dict:
    """Back-test rows at the three levels: SKU rows, Product x week, and total x week."""
    value_cols = [c for c in ("y", "xgb", "derivative") if c in bt.columns]
    return {
        "SKU": bt,
        "Product": bt.groupby(["Producto", "target_week"], as_index=False)[value_cols].sum(),
        "Total": bt.groupby(["target_week"], as_index=False)[value_cols].sum(),
    }


def compare_backtests(backtests: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """backtests: {horizon: frame with y, xgb, derivative}. Returns (metrics, weekly totals).

    metrics: one row per level x horizon with each method's MAE / RMSE / WAPE / Bias and XGBoost's improvement.
    weekly : total actual vs predicted per target week (for the chart).
    """
    rows, weekly = [], []
    for h, bt in backtests.items():
        if bt is None or bt.empty or "derivative" not in bt.columns:
            continue
        for level, frame in _levels(bt).items():
            mx = error_metrics(frame["y"], frame["xgb"])
            md = error_metrics(frame["y"], frame["derivative"])
            rows.append({
                "Level": level, "Horizon": C.horizon_label(h), "Rows": int(len(frame)),
                "Actual units": float(frame["y"].sum()),
                "MAE (XGBoost)": mx["MAE"], "MAE (Derivatives)": md["MAE"],
                "MAE improvement %": (1 - mx["MAE"] / md["MAE"]) * 100 if md["MAE"] > 0 else np.nan,
                "RMSE (XGBoost)": mx["RMSE"], "RMSE (Derivatives)": md["RMSE"],
                "WAPE % (XGBoost)": mx["WAPE_%"], "WAPE % (Derivatives)": md["WAPE_%"],
                "Bias (XGBoost)": mx["Bias"], "Bias (Derivatives)": md["Bias"],
            })
        tot = _levels(bt)["Total"].rename(columns={"y": "actual_units", "xgb": "xgboost_units",
                                                   "derivative": "derivative_units"})
        tot.insert(0, "Horizon", C.horizon_label(h))
        weekly.append(tot)
    metrics = pd.DataFrame(rows)
    order = {"SKU": 0, "Product": 1, "Total": 2}
    if not metrics.empty:
        metrics = metrics.sort_values(["Level", "Horizon"], key=lambda s: s.map(order) if s.name == "Level" else s,
                                      kind="stable").reset_index(drop=True)
    return metrics, (pd.concat(weekly, ignore_index=True) if weekly else pd.DataFrame())
