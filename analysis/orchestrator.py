"""Runs the whole analysis once. Used by the GUI, by run_weekly.py (scheduled, no GUI) and by the tests."""
from __future__ import annotations

import logging
import traceback

import numpy as np
import pandas as pd

import settings as S
from analysis import proposals as PR
from analysis import scenarios as SC
from analysis import stockout as SO
from analysis.basket import compute_basket_clusters
from analysis.sales_analysis import (
    compute_inventory_predictions_for_both, compute_market_distributions, compute_model_sell_through,
    compute_week_comparison, compute_weekly_aggregations_with_derivatives, get_week_boundaries, prepare_all_sales,
)
from analysis.sales_vs_nonsales import compute_sales_vs_nonsales

log = logging.getLogger("analysis")


def _avg4_frame(weekly_sku: pd.DataFrame, forecast_start: pd.Timestamp) -> pd.DataFrame:
    """SKU -> average units per week over the last DEMAND_LOOKBACK_WEEKS weeks (zero-sales weeks count as 0)."""
    w = weekly_sku.copy()
    w["week_start"] = pd.to_datetime(w["week_start"])
    lo = pd.Timestamp(forecast_start) - pd.Timedelta(weeks=S.DEMAND_LOOKBACK_WEEKS)
    rec = w[(w["week_start"] > lo) & (w["week_start"] <= forecast_start)]
    return (rec.groupby("SKU")["units"].sum() / S.DEMAND_LOOKBACK_WEEKS).rename("avg_units_4w").reset_index()


def build_replenishment(clean: dict, weekly_tables: dict, forecast_start, xgb: dict | None, lines: pd.DataFrame,
                        scenario_key: str = "with_special_sales") -> dict:
    """Order and sale proposals (derivatives vs XGBoost), their comparison and the what-if scenarios."""
    prod, stocks, purchases = clean["prod"], clean["stocks"], clean["purchases"]
    H = S.LEAD_TIME_WEEKS + S.COVERAGE_WEEKS
    state = PR.sku_state(prod, stocks, purchases, forecast_start, H)

    avg4 = _avg4_frame(weekly_tables[scenario_key]["SKU"], forecast_start)
    base = state[["SKU"]].merge(avg4, on="SKU", how="left")
    if xgb is not None:
        f = xgb["forecast_sku"].drop_duplicates("SKU")
        base = f.copy()
        base["avg_units_4w"] = f["avg_units_4w"]
    out = {"state": state, "horizon": H}
    D_der = PR.demand_matrix(base, state["SKU"], "derivative", H)
    out["order"] = {"derivative": PR.order_proposals(state, D_der, "derivative")}
    out["sale"] = {"derivative": PR.sale_proposals(state, D_der, "derivative")}
    if xgb is not None:
        horizons = xgb["meta"]["horizons"]
        D_x = PR.demand_matrix(base, state["SKU"], "xgboost", H, horizons)
        out["order"]["xgboost"] = PR.order_proposals(state, D_x, "xgboost")
        out["sale"]["xgboost"] = PR.sale_proposals(state, D_x, "xgboost")
        out["order_compare"] = PR.compare_order_proposals(out["order"]["derivative"], out["order"]["xgboost"])
        out["sale_compare"] = PR.compare_sale_proposals(out["sale"]["derivative"], out["sale"]["xgboost"])
        price = SC.realised_net_price(lines, state["SKU"], forecast_start, prod)
        order_units = out["order"]["xgboost"].set_index("SKU")["Proposed units"].reindex(state["SKU"]).fillna(0).to_numpy(float)
        out["scenario"] = SC.simulate(state, D_x, price, order_units, set(out["sale"]["xgboost"]["model"]["Modelo"]))
        out["demand_xgb"] = D_x
    out["demand_derivative"] = D_der

    # stock-outs inside the next 4 (and 8) weeks, split into "will run out" and "keep watch" (an order is landing)
    price_all = SC.realised_net_price(lines, state["SKU"], forecast_start, prod)
    out["stockout"] = {}
    for basis, D in (("xgboost", out.get("demand_xgb")), ("derivative", D_der)):
        if D is None:
            continue
        prop = out["order"].get(basis, out["order"]["derivative"]).set_index("SKU")["Proposed units"]
        out["stockout"][basis] = {h: SO.analyse(state, D, price_all, forecast_start, h, prop)
                                  for h in (S.STOCKOUT_WEEKS_SHORT, S.STOCKOUT_WEEKS_LONG)}
    return out


def run_full_analysis(clean: dict, target_date: str = "09-11-2025", find_latest_monday: bool = True, progress=None,
                      run_xgboost: bool = True, scenario_key: str = "with_special_sales") -> dict:
    say = progress or (lambda m: None)
    c = clean
    weeks = get_week_boundaries(target_date, find_latest_monday)
    r = {"clean": c, "target_date": target_date, "find_latest_monday": find_latest_monday, "weeks": weeks,
         "report": c["report"], "errors": []}

    say("Preparing sales lines (net of VAT, per-line discounts)...")
    _n, _s, lines = prepare_all_sales(c["sales_non"], c["sales_sale"], c["prod"])
    r["lines"] = lines

    say("Weekly comparison, growth and inflation...")
    r["week_comparison"] = compute_week_comparison(c["sales_non"], c["sales_sale"], c["prod"], target_date, find_latest_monday)
    r["sales_vs_non"] = compute_sales_vs_nonsales(c["sales_non"], c["sales_sale"], c["prod"], target_date, find_latest_monday)
    r["distribution"] = compute_market_distributions(c["sales_non"], c["sales_sale"], c["prod"], target_date, find_latest_monday)
    r["model_perf"] = compute_model_sell_through(c["sales_non"], c["sales_sale"], c["prod"], c["stocks"], target_date,
                                                 find_latest_monday, purchases_df=c["purchases"])

    say("Weekly tables and derivatives...")
    r["weekly_tables"] = compute_weekly_aggregations_with_derivatives(c["sales_non"], c["sales_sale"], c["prod"])
    say("Stock projections...")
    r["pred_with_orders"] = compute_inventory_predictions_for_both(
        r["weekly_tables"], c["stocks"], c["purchases"], c["prod"], target_date, find_latest_monday)
    r["pred_no_orders"] = compute_inventory_predictions_for_both(
        r["weekly_tables"], c["stocks"], None, c["prod"], target_date, find_latest_monday)

    say("Co-sold products (same-day clusters)...")
    try:
        r["basket"] = compute_basket_clusters(lines, c["prod"])
    except Exception as exc:                      # never let one view stop the report
        r["basket"] = None
        r["errors"].append(f"Co-sold products: {exc}")
        log.exception("basket failed")

    r["xgb"], r["xgb_error"] = None, None
    if run_xgboost:
        try:
            from model.pipeline import run_xgboost_pipeline
            r["xgb"] = run_xgboost_pipeline(
                r["weekly_tables"], c["influencers"], c["prod"], target_date, find_latest_monday, scenario=scenario_key,
                last_sales_date=c["sales"]["Fecha"].max(), progress=say,
                sales_lines=lines if S.BASKET_FEATURES_ENABLED else None)
        except Exception as exc:
            r["xgb_error"] = f"{type(exc).__name__}: {exc}"
            r["errors"].append(f"XGBoost: {r['xgb_error']}")
            log.error("XGBoost failed:\n%s", traceback.format_exc())

    say("Order and sale proposals, what-if scenarios...")
    try:
        r["replenishment"] = build_replenishment(c, r["weekly_tables"], weeks["current_end"], r["xgb"], lines, scenario_key)
    except Exception as exc:
        r["replenishment"] = None
        r["errors"].append(f"Proposals: {exc}")
        log.error("proposals failed:\n%s", traceback.format_exc())
    say("Done.")
    return r
