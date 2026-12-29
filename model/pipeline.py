"""End-to-end: features -> back-test -> final models -> forecasts, SHAP and the comparison with derivatives."""
from __future__ import annotations

import numpy as np
import pandas as pd

from analysis.sales_analysis import compute_influencer_metrics, get_week_boundaries

from . import config as C
from .backend import get_xgboost, xgboost_version
from .compare import compare_backtests, derivative_baseline
from .explain import global_importance, sample_rows, shap_values
from .features import build_panel, make_horizon_dataset
from .stack import add_next_week_feature
from .predict import build_forecasts
from .train import train_horizon

SHAP_PLOT_ROWS = 1500   # rows kept for the SHAP summary (beeswarm) plot


def _origin_week(target_date, find_latest_monday, last_sales_date, notes) -> pd.Timestamp:
    """Monday of the forecast week; steps back one week if that week is not fully covered by the data."""
    start = get_week_boundaries(target_date, find_latest_monday)["current_start"]
    origin = pd.Timestamp(start).normalize()
    origin = origin - pd.Timedelta(days=origin.dayofweek)
    if last_sales_date is not None and pd.Timestamp(last_sales_date).normalize() < origin + pd.Timedelta(days=6):
        origin -= pd.Timedelta(weeks=1)
        notes.append(f"Sales data ends on {pd.Timestamp(last_sales_date):%d-%m-%Y}, before the end of the target week; "
                     f"the forecast starts from the last complete week ({origin:%d-%m-%Y}).")
    return origin


def run_xgboost_pipeline(
        weekly_tables: dict,
        influencers: pd.DataFrame,
        prod_df: pd.DataFrame,
        target_date: str = "09-11-2025",
        find_latest_monday: bool = True,
        scenario: str = "with_special_sales",
        horizons=C.HORIZONS,
        last_sales_date=None,
        params: dict | None = None,
        test_weeks: int = C.TEST_WEEKS,
        progress=None,
        sales_lines: pd.DataFrame | None = None,
        basket_k: int | None = None,
) -> dict:
    """Run everything and return a dict of DataFrames (see the keys at the bottom)."""
    get_xgboost()                      # fail early, with a clear message, if xgboost is missing
    say = progress or (lambda msg: None)
    notes: list[str] = []

    weekly_sku = weekly_tables[scenario]["SKU"]
    origin = _origin_week(target_date, find_latest_monday, last_sales_date, notes)
    first_week = pd.to_datetime(weekly_sku["week_start"]).min().normalize()

    say("XGBoost: building features...")
    inf = compute_influencer_metrics(influencers, target_date, find_latest_monday, week_range=(first_week, origin))
    inf_weekly = inf["specific_weekly"] if inf else None
    # co-sold product clusters: fitted ONLY on days before the back-test window (+ longest horizon), so the
    # back-test cannot see the future through the clusters
    basket = None
    if sales_lines is not None:
        from analysis.basket import compute_basket_clusters
        cutoff = origin - pd.Timedelta(weeks=test_weeks + max(horizons))
        basket = compute_basket_clusters(sales_lines, prod_df, cutoff=cutoff, k=basket_k)
        if basket is None:
            notes.append("Co-sold product features are zero: not enough sales history before the back-test window.")
        else:
            notes.append(f"Co-sold products: {basket['k']} clusters fitted on sales up to {cutoff:%d-%m-%Y}.")
    panel = build_panel(weekly_sku, prod_df, inf_weekly, origin, basket=basket)
    datasets = {h: make_horizon_dataset(panel, h, origin) for h in horizons}

    horizons = sorted(horizons)
    stacked = C.STACK_ENABLED and 1 in horizons
    feats = {h: C.features_for(h, stacked) for h in horizons}

    trained = {}
    for h in horizons:            # 1-week first: the longer horizons use its forecast as a feature
        say(f"XGBoost: back-test and training, horizon = {C.horizon_label(h).lower()}...")
        stack_fn = None
        if C.STACK_FEATURE in feats[h]:
            t1 = trained[1]
            stack_fn = (lambda ds, cutoff, t1=t1: add_next_week_feature(
                ds, datasets[1], cutoff, t1.features, params,
                final_model=t1.model, final_cutoff=origin))
        trained[h] = train_horizon(datasets[h], h, origin, feats[h], test_weeks, params, derivative_baseline, stack_fn)

    say("XGBoost: forecasting...")
    forecast_sku, forecast_product, origin_rows = build_forecasts(panel, prod_df, trained, origin)

    say("XGBoost: SHAP values...")
    shap_out = {}
    for h in horizons:
        t = trained[h]
        fts = t.features
        sample = sample_rows(t.train_frame)
        s_vals, _ = shap_values(t.model, sample, fts)
        importance = global_importance(s_vals, sample, fts)

        plot_idx = np.random.default_rng(0).permutation(len(sample))[:SHAP_PLOT_ROWS]
        rows = origin_rows[h]
        l_vals, l_base = shap_values(t.model, rows, fts)
        local = pd.DataFrame(l_vals, columns=fts)
        local.insert(0, "SKU", rows["SKU"].to_numpy())
        local.insert(1, "Producto", rows["Producto"].to_numpy())
        local.insert(2, "base_value", l_base)
        local.insert(3, "prediction_before_clip", l_base + l_vals.sum(axis=1))
        shap_out[h] = {
            "importance": importance,
            "sample_X": sample[fts].iloc[plot_idx].reset_index(drop=True),
            "sample_S": s_vals[plot_idx],
            "local": local,
            "local_X": rows[["SKU"] + fts].reset_index(drop=True),
        }

    say("XGBoost: comparing with the derivative forecast...")
    metrics, backtest_weekly = compare_backtests({h: t.backtest for h, t in trained.items()})

    hist_start = origin - pd.Timedelta(weeks=C.HISTORY_WEEKS_KEPT - 1)
    history = panel.loc[panel["week_start"] >= hist_start, ["SKU", "Producto", "week_start", "units_current_week"]]
    history = history.rename(columns={"units_current_week": "units"}).reset_index(drop=True)

    meta = {
        "scenario": scenario,
        "forecast_week_start": origin,
        "forecast_week_end": origin + pd.Timedelta(days=6),
        "horizons": list(horizons),
        "target_weeks": {h: origin + pd.Timedelta(weeks=h) for h in horizons},
        "features": {h: list(feats[h]) for h in horizons},
        "stacked": stacked,
        "params": dict(C.XGB_PARAMS if params is None else params),
        "xgboost_version": xgboost_version(),
        "trees": {h: trained[h].n_trees for h in horizons},
        "train_rows": {h: trained[h].n_train_rows for h in horizons},
        "backtest": {h: trained[h].backtest_info for h in horizons},
        "season_codes": dict(enumerate(C.SEASON_NAMES)),
        "notes": notes,
    }
    return {
        "meta": meta,
        "forecast_sku": forecast_sku,
        "forecast_product": forecast_product,
        "history_sku": history,
        "shap": shap_out,
        "comparison_metrics": metrics,
        "backtest_weekly": backtest_weekly,
        "influencer_weekly": inf_weekly,
        "basket_features": basket,
        "models": {h: trained[h].model for h in horizons},
    }
