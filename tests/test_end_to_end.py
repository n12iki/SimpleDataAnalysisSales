import os

import numpy as np
import pandas as pd

from analysis.basket import compute_basket_clusters
from reporting import bundles as B
from reporting import writer as W


def test_results_are_consistent(results):
    assert not results["errors"], results["errors"]
    wc = results["week_comparison"]["with_special_sales"]["table"].set_index("Period")
    assert wc.loc["Current Week", "Units Sold"] == 509
    b = results["distribution"]["by_price_bucket"].set_index("Price bucket")
    assert b.loc["Special", "Unit share %"] == 0 and 8 < b.loc["Welcome code", "Unit share %"] < 9.5       # B3
    m = results["model_perf"]["with_special_sales"]
    assert len(m["all_models"]) == 119
    assert (m["top_10_worst"]["Stock disponible (uds)"] > 0).all()                                          # B4: stock but maybe zero sales
    assert {"sell_through", "sell_through_cumulative"} <= set(m["top_10_best"].columns)                     # B5
    low = B.views_of(results)
    assert (low.excess("Total", "with_incoming")["Weeks of cover"] > 26).all()                              # B7


def test_stockout_groups_follow_the_incoming_orders_rule(results):
    """Will run out / already out = NO order inside the window; keep watch = an order inside the window. Ordered by urgency."""
    v = B.views_of(results)
    st = results["replenishment"]["state"].set_index("SKU")
    for basis in v.stockout_bases():
        for h in (4, 8):
            o = v.stockout("Total", basis, h)
            incoming = st[[f"pend_w{k}" for k in range(1, h + 1)]].sum(axis=1)
            for key in ("run_sku", "out_sku"):
                assert (incoming.reindex(o[key]["SKU"]) <= 0).all(), f"{key}: SKU with an order landing inside {h} weeks listed as running out"
            assert (incoming.reindex(o["watch_sku"]["SKU"]) > 0).all()
            assert (st.loc[o["run_sku"]["SKU"], "stock"] > 0).all() and (st.loc[o["out_sku"]["SKU"], "stock"] <= 0).all()
            assert o["run_sku"]["Days until stock-out"].is_monotonic_increasing                                # most urgent first
            assert o["run_sku"]["Days until stock-out"].max() <= h * 7
            assert not (set(o["run_sku"]["SKU"]) | set(o["out_sku"]["SKU"])) & set(o["watch_sku"]["SKU"])
    assert len(v.stockout("Total", "derivative", 4)["run_sku"]) <= len(v.stockout("Total", "derivative", 8)["run_sku"]) + 40


def test_xgboost_has_4_and_14_week_forecasts(results):
    x = results["xgb"]
    assert x["meta"]["horizons"] == [1, 4, 8, 14] or tuple(x["meta"]["horizons"]) == (1, 4, 8, 14)
    f = x["forecast_sku"]
    assert {"xgb_units_next_week", "xgb_units_in_4_weeks", "xgb_units_in_8_weeks", "xgb_units_in_14_weeks"} <= set(f.columns)
    assert set(x["comparison_metrics"]["Horizon"]) == {"Next week", "In 4 weeks", "In 8 weeks", "In 14 weeks"}


def test_scenarios_and_proposals(results):
    rep = results["replenishment"]
    s = rep["scenario"]["summary"]
    assert list(s["Scenario"]) == ["No action", "Accept XGBoost order proposals", "Accept XGBoost sale proposals", "Accept both"]
    assert (s["New purchases (€)"].iloc[[0, 2]] == 0).all() and s["New purchases (€)"].iloc[1] > 0
    assert {"xgboost", "derivative"} <= set(rep["order"]) and {"sku", "model", "summary"} <= set(rep["order_compare"])
    assert {"Adjusted units", "Approved", "Comment"} <= set(rep["order"]["xgboost"].columns)


def test_basket_clustering_uses_only_data_before_cutoff(results):
    cutoff = pd.Timestamp("2025-01-31")
    b = compute_basket_clusters(results["lines"], results["clean"]["prod"], cutoff=cutoff)
    assert b["day_matrix"].index.max() <= cutoff
    assert b["pairs"]["Same cluster"].dtype == bool and b["k"] == len(set(b["labels"]))


def test_export_everything_writes_tables_charts_and_survives(results, tmp_path):
    sections = B.sections_quality(results) + B.sections_weekly(results) + B.sections_scenarios(results) + B.sections_basket(results)
    sel = {"market": "ES", "basis": "xgboost", "horizon": 4}
    sections += B.sections_stock(results, "low", sel, all_options=False)
    out = W.export_sections(results, sections, "test", root=str(tmp_path))
    files = out["files"]
    assert any(f.endswith(".xlsx") for f in files) and any(f.endswith(".png") for f in files)
    assert all(os.path.getsize(f) > 0 for f in files)
    base = out["folder"]
    assert os.path.isdir(os.path.join(base, B.TAB_WEEKLY, "With special sales"))
    assert any(d.startswith("Selected - ES") for d in os.listdir(os.path.join(base, B.TAB_LOW)))
    import openpyxl
    wb = openpyxl.load_workbook(os.path.join(base, B.TAB_SCENARIO, "No action vs XGBoost proposals", "scenarios.xlsx"))
    assert len(wb["Charts"]._images) == 2                                           # charts are embedded in the workbook
