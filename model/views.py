"""Pure-pandas helpers that turn pipeline results into the tables/series the dashboard tabs show."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as C

LEVELS = ("SKU", "Product")


def _hk(results):
    return [(h, C.horizon_key(h), C.horizon_label(h)) for h in results["meta"]["horizons"]]


def _forecast_frame(results, level):
    return results["forecast_sku"] if level == "SKU" else results["forecast_product"]


def id_column(level: str) -> str:
    return "SKU" if level == "SKU" else "Producto"


def item_list(results, level: str) -> list[str]:
    col = id_column(level)
    return sorted(_forecast_frame(results, level)[col].dropna().astype(str).unique().tolist())


def _filter(df, level, items):
    if not items:
        return df
    return df[df[id_column(level)].astype(str).isin({str(i) for i in items})]


def forecast_view(results, level: str, items=None) -> pd.DataFrame:
    """Forecast table for the dashboard: XGBoost and the derivative forecast (one row per SKU or per Producto)."""
    df = _filter(_forecast_frame(results, level), level, items)
    ids = ["SKU", "Producto", "Categoría", "Talla", "Color"] if level == "SKU" else \
        ["Producto", "Categoría", "Subcategoría", "skus"]
    out = df[[c for c in ids if c in df.columns]].copy()
    out = out.rename(columns={"skus": "SKUs"})
    out["Last week (actual)"] = df["units_last_week"].to_numpy()
    for h, key, label in _hk(results):
        out[f"{label} (XGBoost)"] = df[f"xgb_units_{key}"].to_numpy()
        out[f"{label} (Derivatives)"] = df[f"derivative_units_{key}"].to_numpy()
    sort_col = f"{C.horizon_label(results['meta']['horizons'][0])} (XGBoost)"
    return out.sort_values(sort_col, ascending=False).reset_index(drop=True)


def comparison_forecast_view(results, level: str, items=None) -> pd.DataFrame:
    """XGBoost and derivative forecasts side by side, with the difference."""
    df = _filter(_forecast_frame(results, level), level, items)
    ids = ["SKU", "Producto", "Categoría"] if level == "SKU" else ["Producto", "Categoría", "skus"]
    out = df[[c for c in ids if c in df.columns]].copy().rename(columns={"skus": "SKUs"})
    out["Last week (actual)"] = df["units_last_week"].to_numpy()
    for h, key, label in _hk(results):
        x, d = df[f"xgb_units_{key}"].to_numpy(), df[f"derivative_units_{key}"].to_numpy()
        out[f"{label} (XGBoost)"] = x
        out[f"{label} (Derivatives)"] = d
        out[f"{label} diff (XGB - Deriv)"] = np.round(x - d, 2)
    first = C.horizon_label(results["meta"]["horizons"][0])
    return out.sort_values(f"{first} (XGBoost)", ascending=False).reset_index(drop=True)


def history_series(results, level: str, items, weeks: int = 12) -> pd.DataFrame:
    """Weekly actual units for the selected items summed together, last `weeks` weeks (zeros included)."""
    hist = results["history_sku"]
    col = "SKU" if level == "SKU" else "Producto"
    sel = hist[hist[col].astype(str).isin({str(i) for i in items})]
    origin = results["meta"]["forecast_week_start"]
    idx = pd.date_range(origin - pd.Timedelta(weeks=weeks - 1), origin, freq="7D")
    s = sel.groupby("week_start")["units"].sum().reindex(idx, fill_value=0.0)
    return s.rename("units").rename_axis("week_start").reset_index()


def selected_forecast(results, level: str, items) -> dict:
    """Totals of the selected items: {horizon label: (xgboost, derivatives)} for the line plot."""
    df = _filter(_forecast_frame(results, level), level, items)
    return {label: (float(df[f"xgb_units_{key}"].sum()), float(df[f"derivative_units_{key}"].sum()))
            for _, key, label in _hk(results)}


def shap_local(results, h: int, level: str, item: str):
    """SHAP explanation of one forecast. Returns (table, base_value, prediction_before_clip).

    SHAP values are additive, so a Producto's explanation is the sum of its SKUs' values.
    Feature values are only shown at SKU level (they are not additive).
    """
    block = results["shap"][h]
    local, feats = block["local"], block["local_X"]
    if level == "SKU":
        sel = local["SKU"].astype(str) == str(item)
    else:
        sel = local["Producto"].astype(str) == str(item)
    rows = local[sel]
    if rows.empty:
        return pd.DataFrame(columns=["feature", "feature_value", "shap_value"]), np.nan, np.nan
    fts = results["meta"]["features"][h]
    vals = rows[fts].sum(axis=0)
    base = float(rows["base_value"].sum())
    if level == "SKU":
        fv = feats[feats["SKU"].astype(str) == str(item)][fts].iloc[0]
    else:
        fv = pd.Series(np.nan, index=fts)
    table = pd.DataFrame({"feature": fts, "feature_value": fv.to_numpy(),
                          "shap_value": vals.to_numpy()})
    table = table.reindex(table["shap_value"].abs().sort_values(ascending=False).index).reset_index(drop=True)
    return table, base, base + float(vals.sum())


def metrics_for_chart(results) -> pd.DataFrame:
    return results["comparison_metrics"]
