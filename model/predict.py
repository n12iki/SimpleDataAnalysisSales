"""Live forecast: next week and in 8 weeks, per SKU and per Producto, with the derivative forecast alongside."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as C
from .compare import derivative_baseline
from .features import season_code, season_name
from .train import predict_units

META_COLS = ["Producto", "Modelo", "Color", "Talla", "Categoría", "Subcategoría", "Sección", "Drop"]


def origin_rows_for_horizon(panel: pd.DataFrame, origin_week: pd.Timestamp, h: int) -> pd.DataFrame:
    """The forecast week's feature rows for horizon h (season = season of the week being predicted)."""
    rows = panel[panel["week_start"] == origin_week].copy()
    target_week = origin_week + pd.Timedelta(weeks=h)
    rows["target_week"] = target_week
    rows["season"] = int(season_code(pd.Series([target_week])).iloc[0])
    rows["season_name"] = season_name(pd.Series([target_week])).iloc[0]
    return rows


def build_forecasts(panel: pd.DataFrame, prod_df: pd.DataFrame, trained: dict, origin_week: pd.Timestamp):
    """Returns (forecast_sku, forecast_product, origin_rows_by_horizon)."""
    origin_week = pd.Timestamp(origin_week).normalize()
    meta_cols = [c for c in META_COLS if c in prod_df.columns]
    base = prod_df[["SKU"] + meta_cols].drop_duplicates("SKU").reset_index(drop=True)

    any_h = next(iter(trained))
    rows0 = origin_rows_for_horizon(panel, origin_week, any_h)
    base = base.merge(rows0[["SKU", "units_current_week", "units_avg_4w"]].rename(
        columns={"units_current_week": "units_last_week", "units_avg_4w": "avg_units_4w"}), on="SKU", how="left")
    base["has_sales_history"] = base["units_last_week"].notna()
    base[["units_last_week", "avg_units_4w"]] = base[["units_last_week", "avg_units_4w"]].fillna(0.0)
    base["forecast_week"] = origin_week

    origin_rows = {}
    next_week_pred = None
    for h in sorted(trained):                       # 1-week model first: its forecast feeds the longer horizons
        t = trained[h]
        key = C.horizon_key(h)
        rows = origin_rows_for_horizon(panel, origin_week, h)
        if C.STACK_FEATURE in t.features:
            rows[C.STACK_FEATURE] = rows["SKU"].map(next_week_pred).to_numpy()
        origin_rows[h] = rows
        xgb_pred = pd.Series(predict_units(t.model, rows, t.features), index=rows["SKU"].to_numpy())
        if h == 1:
            next_week_pred = xgb_pred
        der_pred = pd.Series(derivative_baseline(rows, h), index=rows["SKU"].to_numpy())
        base[f"xgb_units_{key}"] = base["SKU"].map(xgb_pred).fillna(0.0)
        base[f"derivative_units_{key}"] = base["SKU"].map(der_pred).fillna(0.0)
        base[f"target_week_{key}"] = origin_week + pd.Timedelta(weeks=h)
        base[f"season_{key}"] = rows["season_name"].iloc[0] if len(rows) else ""

    pred_cols = [c for c in base.columns if c.startswith(("xgb_units_", "derivative_units_"))]
    base[pred_cols] = base[pred_cols].round(2)
    forecast_sku = base

    sums = {k: (k, "sum") for k in ["units_last_week", "avg_units_4w", *pred_cols]}
    firsts = {c: (c, "first") for c in ("Categoría", "Subcategoría") if c in base.columns}
    prod_tbl = base.groupby("Producto", as_index=False).agg(skus=("SKU", "count"), **firsts, **sums)
    prod_tbl[pred_cols] = prod_tbl[pred_cols].round(2)
    return forecast_sku, prod_tbl, origin_rows
