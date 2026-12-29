"""Training: one XGBoost model per horizon, an honest back-test, and the final model used for forecasting."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import config as C
from .backend import get_xgboost


@dataclass
class TrainedHorizon:
    horizon: int
    model: object                      # fitted xgboost.XGBRegressor (final model, all labelled data)
    features: list                     # input columns of this model
    n_trees: int
    n_train_rows: int
    train_weeks: tuple                 # (first origin week, last origin week) used for the final model
    train_frame: pd.DataFrame = field(default_factory=pd.DataFrame)   # labelled rows the final model was fit on
    # back-test (model trained as it would have been before the test window, then scored on it)
    backtest: pd.DataFrame = field(default_factory=pd.DataFrame)
    backtest_info: dict = field(default_factory=dict)


def _model_params(params: dict, n_estimators: int | None = None, early_stopping: bool = False) -> dict:
    p = dict(params)
    if n_estimators is not None:
        p["n_estimators"] = int(n_estimators)
    if early_stopping:
        p["early_stopping_rounds"] = C.EARLY_STOPPING_ROUNDS
    return p


def fit_fixed(train: pd.DataFrame, features: list, n_trees: int, params: dict | None = None):
    """Fit with an exact number of trees (no early stopping)."""
    xgb = get_xgboost()
    params = dict(C.XGB_PARAMS if params is None else params)
    model = xgb.XGBRegressor(**_model_params(params, n_estimators=n_trees))
    model.fit(train[features], train["y"].to_numpy(dtype=float), verbose=False)
    return model


def fit_model(train: pd.DataFrame, h: int, features: list, params: dict | None = None,
              val_weeks: int = C.VAL_WEEKS):
    """Fit one horizon's model on labelled rows (`train` needs `features`, y, week_start, target_week).

    Step 1 picks the number of trees: fit on the older rows, validate on the newest `val_weeks` origin weeks
    (rows whose target week overlaps the validation window are dropped from fitting, so nothing leaks) and let
    early stopping choose. Step 2 refits on all rows with exactly that many trees, so predict() and the SHAP
    values always describe the same ensemble.
    """
    xgb = get_xgboost()
    params = dict(C.XGB_PARAMS if params is None else params)
    X, y = train[features], train["y"].to_numpy(dtype=float)

    origins = np.sort(train["week_start"].unique())
    n_trees = int(params.get("n_estimators", 300))
    if len(origins) >= val_weeks + h + 12:
        val_start = origins[-val_weeks]
        fit_mask = (train["target_week"] < val_start).to_numpy()
        val_mask = (train["week_start"] >= val_start).to_numpy()
        if fit_mask.sum() > 50 and val_mask.sum() > 20:
            probe = xgb.XGBRegressor(**_model_params(params, early_stopping=True))
            probe.fit(X[fit_mask], y[fit_mask], eval_set=[(X[val_mask], y[val_mask])], verbose=False)
            best = getattr(probe, "best_iteration", None)
            if best is not None:
                n_trees = max(C.MIN_TREES, int(best) + 1)

    return fit_fixed(train, features, n_trees, params), n_trees


def predict_units(model, X: pd.DataFrame, features: list) -> np.ndarray:
    """Predicted units, never below zero."""
    return np.clip(np.asarray(model.predict(X[features]), dtype=float), 0.0, None)


def train_horizon(
        dataset: pd.DataFrame,
        h: int,
        origin_week: pd.Timestamp,
        features: list,
        test_weeks: int = C.TEST_WEEKS,
        params: dict | None = None,
        derivative_baseline=None,
        stack_fn=None,
) -> TrainedHorizon:
    """Back-test, then fit the final model for horizon `h`.

    Back-test design (mimics being in the past):
      * test rows  = origin weeks whose target week is one of the last `test_weeks` weeks with real sales;
      * train rows = rows whose *target week is on or before the first test origin*, i.e. every label used
        for training was already known when the first test forecast was made.
    The final model is then refit on every labelled row (target week <= origin_week).

    `stack_fn(dataset, cutoff)` (optional) adds the 1-week model's forecast as a column, built only from
    labels known at `cutoff`. Rows without a value yet (the very first weeks) are not used for training.
    """
    origin_week = pd.Timestamp(origin_week).normalize()
    needs_stack = C.STACK_FEATURE in features

    def labelled_rows(ds):
        ok = ds["y"].notna()
        return ds[ok & ds[C.STACK_FEATURE].notna()] if needs_stack else ds[ok]

    last_origin = origin_week - pd.Timedelta(weeks=h)                 # newest origin with a known target
    first_test_origin = last_origin - pd.Timedelta(weeks=test_weeks - 1)

    backtest = pd.DataFrame()
    info = {"test_origin_weeks": (first_test_origin, last_origin),
            "test_target_weeks": (first_test_origin + pd.Timedelta(weeks=h), origin_week)}
    ds_bt = stack_fn(dataset, first_test_origin) if needs_stack else dataset
    lab_bt = labelled_rows(ds_bt)
    test = lab_bt[(lab_bt["week_start"] >= first_test_origin) & (lab_bt["week_start"] <= last_origin)]
    train_bt = lab_bt[lab_bt["target_week"] <= first_test_origin]
    info.update(n_test_rows=int(len(test)), n_train_rows=int(len(train_bt)))
    if len(test) and len(train_bt) > 200:
        bt_model, bt_trees = fit_model(train_bt, h, features, params)
        backtest = test[["SKU", "Producto", "week_start", "target_week", "y"]].copy()
        backtest["xgb"] = predict_units(bt_model, test, features)
        if derivative_baseline is not None:
            backtest["derivative"] = derivative_baseline(test, h)
        info["n_trees"] = bt_trees
    else:
        info["note"] = "Not enough history for a back-test at this horizon."

    ds_final = stack_fn(dataset, origin_week) if needs_stack else dataset
    labelled = labelled_rows(ds_final)
    model, n_trees = fit_model(labelled, h, features, params)
    return TrainedHorizon(
        horizon=h, model=model, features=list(features), n_trees=n_trees, n_train_rows=int(len(labelled)),
        train_weeks=(labelled["week_start"].min(), labelled["week_start"].max()),
        train_frame=labelled, backtest=backtest, backtest_info=info,
    )
