"""SHAP values from XGBoost itself (pred_contribs = exact TreeSHAP), so the `shap` package is not needed.

For every row: prediction = base_value + sum(SHAP value of each feature). With the default squared-error
objective the values are in units sold.
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd

from . import config as C
from .backend import get_xgboost


def shap_values(model, X: pd.DataFrame, features: list):
    """Returns (shap: n x n_features array, base_value: length-n array) for the rows of X."""
    xgb = get_xgboost()
    Xf = X[features]
    dm = xgb.DMatrix(Xf, feature_names=list(features))
    contribs = np.asarray(model.get_booster().predict(dm, pred_contribs=True), dtype=float)
    shap, base = contribs[:, :-1], contribs[:, -1]

    raw = np.asarray(model.predict(Xf), dtype=float)
    if str(model.get_params().get("objective", "")).startswith("reg:squarederror"):
        worst = float(np.max(np.abs(shap.sum(axis=1) + base - raw))) if len(raw) else 0.0
        if worst > 1e-2:
            warnings.warn(f"SHAP values do not add up to the prediction (max gap {worst:.4f}).")
    return shap, base


def global_importance(shap: np.ndarray, X: pd.DataFrame, features: list) -> pd.DataFrame:
    """Mean |SHAP| per feature, its share of the total, and whether higher values push the forecast up or down."""
    mean_abs = np.abs(shap).mean(axis=0)
    total = mean_abs.sum()
    direction = []
    for j, col in enumerate(features):
        x = X[col].to_numpy(dtype=float)
        ok = np.isfinite(x)
        if ok.sum() > 2 and np.std(x[ok]) > 0 and np.std(shap[ok, j]) > 0:
            direction.append(float(np.corrcoef(x[ok], shap[ok, j])[0, 1]))
        else:
            direction.append(np.nan)
    out = pd.DataFrame({
        "feature": list(features),
        "mean_abs_shap": mean_abs,
        "share_of_total_%": mean_abs / total * 100 if total > 0 else 0.0,
        "mean_shap": shap.mean(axis=0),
        "value_vs_shap_corr": direction,
    })
    out["effect"] = np.where(out["value_vs_shap_corr"] > 0.1, "higher value -> higher forecast",
                    np.where(out["value_vs_shap_corr"] < -0.1, "higher value -> lower forecast", "mixed / weak"))
    return out.sort_values("mean_abs_shap", ascending=False).reset_index(drop=True)


def sample_rows(df: pd.DataFrame, n: int = C.SHAP_SAMPLE_ROWS, last_weeks: int = C.SHAP_HISTORY_WEEKS,
                seed: int = 0) -> pd.DataFrame:
    """Recent labelled rows (a sample of at most n) used for the global SHAP summary."""
    cutoff = df["week_start"].max() - pd.Timedelta(weeks=last_weeks)
    recent = df[df["week_start"] > cutoff]
    return recent if len(recent) <= n else recent.sample(n=n, random_state=seed)
