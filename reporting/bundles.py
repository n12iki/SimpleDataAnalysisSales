"""What every tab exports. A Section = one folder entry: some tables + some charts.

Tab folders and option sub-folders mirror the dashboard:  <week>/<tab>/<option>/<file>.xlsx + <chart>.png
The per-tab export button writes the user's CURRENT selection ('Selected - ...') and, automatically, every other option of that tab;
'Export everything' writes all options of all tabs."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np
import pandas as pd

import settings as S
from analysis.basket import compute_basket_clusters
from analysis.stock_views import MARKET_TOTAL, StockViews
from reporting import charts as CH

TAB_QUALITY = "00 Data Quality"
TAB_WEEKLY = "01 Weekly Summary"
TAB_DIST = "02 Distribution"
TAB_BEST = "03 Best Selling Models"
TAB_WORST = "04 Worst Selling Models"
TAB_LOW = "05 Running Low"
TAB_EXCESS = "06 Excess"
TAB_PROPOSALS = "07 Proposals"
TAB_SCENARIO = "08 What-if Scenarios"
TAB_BASKET = "09 Co-sold Products"
TAB_XGB = "10 XGBoost Forecast"
TAB_SHAP = "11 SHAP Values"
TAB_CMP = "12 XGBoost vs Derivatives"
ALL_TABS = [TAB_QUALITY, TAB_WEEKLY, TAB_DIST, TAB_BEST, TAB_WORST, TAB_LOW, TAB_EXCESS, TAB_PROPOSALS, TAB_SCENARIO,
            TAB_BASKET, TAB_XGB, TAB_SHAP, TAB_CMP]

MODE_LABEL = {"with_incoming": "with reorder plan", "without_incoming": "without reorder plan"}


@dataclass
class Figure_:
    draw: Callable            # draw(fig) -> fig
    size: tuple = (10, 5.2)


@dataclass
class Section:
    tab: str
    option: str
    name: str
    tables: dict = field(default_factory=dict)       # sheet name -> DataFrame
    figures: dict = field(default_factory=dict)      # chart name -> Figure_
    note: str = ""


def views_of(results: dict) -> StockViews:
    if "_views" not in results:
        results["_views"] = StockViews(results)
    return results["_views"]


def _sec(tab, option, name, tables=None, figures=None, note="") -> Section:
    return Section(tab, option, name, {k: v for k, v in (tables or {}).items() if v is not None},
                   figures or {}, note)


# ======================================================================================================================
# 00 Data quality
# ======================================================================================================================
def sections_quality(results) -> list[Section]:
    rep = results["report"]
    tables = {"Summary": rep.to_frame()}
    rows = rep.meta.get("rows", {})
    if rows:
        tables["Row counts"] = pd.DataFrame([(k, a, b) for k, (a, b) in rows.items()], columns=["Sheet", "Rows in", "Rows used"])
    for code, df in rep.details.items():
        tables[f"{code} rows"] = df
    return [_sec(TAB_QUALITY, "All fixes", "data_quality_report", tables,
                 note="Every issue found in the workbook, how many rows it touched and what the app did. The original workbook is never modified.")]


# ======================================================================================================================
# 01 Weekly summary
# ======================================================================================================================
def sections_weekly(results) -> list[Section]:
    out = []
    wc = results["week_comparison"]
    for key, label in (("with_special_sales", "With special sales"), ("without_special_sales", "Without special sales (full price only)")):
        d = wc[key]
        out.append(_sec(
            TAB_WEEKLY, label, "weekly_summary",
            {"Periods": d["table"], "Growth factors": d["growth"], "Weekly series": d["series"]},
            {"periods_nominal": Figure_(lambda f, d=d, l=label: CH.fig_periods(f, d["table"], f"{l}: current week vs other periods (euros of the day)"), (12, 4.8)),
             "periods_real_euros": Figure_(lambda f, d=d, l=label: CH.fig_periods(f, d["table"], f"{l}: same periods in constant euros of {d['base_month']:%b %Y}", real=True), (12, 4.8)),
             "growth_factors": Figure_(lambda f, d=d: CH.fig_growth_factors(f, d["growth"]), (10, 4.8)),
             "real_vs_nominal_weekly": Figure_(lambda f, d=d: CH.fig_real_vs_nominal(f, d["series"], d["base_month"]), (11, 6.5))},
            note=("Last Year x Growth = last year's same week multiplied by (this year / last year) for the month-to-date or year-to-date; "
                  f"'real' columns are in constant euros of {d['base_month']:%B %Y} (euro-area HICP).")))
    sv = results["sales_vs_non"]
    out.append(_sec(
        TAB_WEEKLY, "Sales vs Non-sales", "sales_vs_non_sales",
        {"Current week": sv["current"], "Previous week": sv["previous"], "Last year same week": sv["last_year"],
         "Whole period": sv["period_total"], "By market (current week)": sv["by_market"],
         "By category (current week)": sv["by_category"], "Weekly": sv["weekly"]},
        {"current_week": Figure_(lambda f: CH.fig_sales_vs_non(f, sv["current"], "Current week: non-sales vs sales (influencers excluded)"), (12, 6)),
         "whole_period": Figure_(lambda f: CH.fig_sales_vs_non(f, sv["period_total"], "Whole period: non-sales vs sales (influencers excluded)"), (12, 6)),
         "weekly_trend": Figure_(lambda f: CH.fig_sales_vs_non_weekly(f, sv["weekly"]), (11, 6.5)),
         "by_market": Figure_(lambda f: CH.fig_sales_vs_non_by(f, sv["by_market"], "Mercado", "Units by market: non-sales vs sales"), (10, 5)),
         "by_category": Figure_(lambda f: CH.fig_sales_vs_non_by(f, sv["by_category"], "Categoría", "Units by category: non-sales vs sales"), (10, 5))},
        note="Sales = special-price lines + WELCOME10 lines; Non-sales = full-price lines. Influencer gifts are excluded from both."))
    return out


# ======================================================================================================================
# 02 Distribution
# ======================================================================================================================
def sections_distribution(results) -> list[Section]:
    d = results["distribution"]
    return [_sec(TAB_DIST, "Current week", "distribution",
                 {"By price bucket": d["by_price_bucket"], "By market": d["by_market"], "By section": d["by_section"],
                  "By category": d["by_category"]},
                 {"price_buckets": Figure_(lambda f: CH.fig_price_buckets(f, d["by_price_bucket"]), (12, 4.5)),
                  "by_market": Figure_(lambda f: CH.fig_dist_bars(f, d["by_market"], "Mercado", "Current week by market")),
                  "by_section": Figure_(lambda f: CH.fig_dist_bars(f, d["by_section"], "Sección", "Current week by section")),
                  "by_category": Figure_(lambda f: CH.fig_dist_bars(f, d["by_category"], "Categoría", "Current week by category"))},
                 note="Price buckets: full price / special price / WELCOME10 code (influencer gifts excluded).")]


# ======================================================================================================================
# 03-06 Stock tabs
# ======================================================================================================================
def _opt_label(market, mode, horizon=None):
    s = f"{market} - {MODE_LABEL[mode]}"
    return s + (f" - {horizon} weeks" if horizon else "")


def stock_section(results, tab, kind, market, mode, horizon=None, items=None, selected=False, rank_worst_by="weeks_of_cover") -> Section:
    """One option of a stock tab. items = models (Modelo) to plot; None = the first rows of the table."""
    v = views_of(results)
    tables, figs, note = {}, {}, ""
    if kind in ("best", "worst"):
        perf = v.model_perf(market, rank_worst_by=rank_worst_by)
        df = perf["top_10_best" if kind == "best" else "top_10_worst"]
        tables = {"Top 10": df, "All models": perf["all_models"]}
        title = f"Top 10 {'best' if kind == 'best' else 'worst'} selling models - {market}"
        figs["top_models"] = Figure_(lambda f, df=df, t=title: CH.fig_top_models(f, df, kind, t), (12, 5.4))
        note = ("Model = product + colour. Weekly sell-through = sold in the week / (sold + stock left); cumulative = sold since launch / received from suppliers. "
                + ("Worst = most weeks of cover (includes models with stock that sold nothing)." if kind == "worst" else ""))
    else:
        df = v.excess(market, mode)
        tables = {f"Excess (> {S.EXCESS_COVER_WEEKS} weeks)": df}
        note = f"Models with more than {S.EXCESS_COVER_WEEKS} weeks of cover at the 4-week average sales rate ({MODE_LABEL[mode]})."
    match_col = "Modelo"
    chosen = [str(i) for i in items] if items else (df[match_col].astype(str).head(S.EXPORT_MAX_SERIES_PER_CHART).tolist() if match_col in df else [])
    share, fb = v.market_share_by_sku(market) if market != MARKET_TOTAL else (None, 0)
    factor = None
    if market != MARKET_TOTAL:
        factor = v.pred(mode)["SKU"].map(share).fillna(fb)
        factor.index = v.pred(mode)["SKU"]
        factor = factor[~factor.index.duplicated()]
    hist, cur = v.weekly_units(market), results["weeks"]["current_end"]
    pred = v.pred(mode)
    ttl = {"best": "Best selling", "worst": "Worst selling", "excess": "Excess"}[kind]
    figs["stock_trajectory"] = Figure_(lambda f, chosen=chosen: CH.fig_stock_trajectory(
        f, pred, chosen, match_col, hist, cur,
        f"{ttl} models - stock trajectory | {market} | {MODE_LABEL[mode]}", factor=factor), (12, 5.6))
    opt = _opt_label(market, mode, horizon)
    if selected:
        opt = f"Selected - {opt} ({len(chosen)} models)"
    return _sec(tab, opt, kind, tables, figs, note)


BASIS_LABEL = {"xgboost": "XGBoost demand", "derivative": "4-week average demand"}


def lowstock_section(results, market, basis, horizon, selected=False) -> Section | None:
    """Running Low: SKUs / models that WILL RUN OUT (no order inside the window) and the ones to KEEP WATCH (an order is landing)."""
    v = views_of(results)
    o = v.stockout(market, basis, horizon)
    if not o:
        return None
    sm = o["summary"]
    run, watch, outn = o["run_sku"], o["watch_sku"], o["out_sku"]
    rev_c = lambda d: [c for c in d.columns if c.startswith("Revenue at risk")][0]
    summary = pd.DataFrame([
        ("Window", f"next {horizon} weeks from {results['weeks']['current_end']:%d-%m-%Y}"),
        ("Demand used", BASIS_LABEL[o["basis"]]),
        ("WILL RUN OUT (has stock today, no order inside the window)", f"{len(run)} SKUs / {len(o['run_model'])} models"),
        ("   revenue at risk until a new order could land", f"{run[rev_c(run)].sum():,.0f} €" if len(run) else "0 €"),
        ("ALREADY OUT OF STOCK (stock 0 today, no order inside the window)", f"{len(outn)} SKUs / {len(o['out_model'])} models"),
        ("   revenue at risk until a new order could land", f"{outn[rev_c(outn)].sum():,.0f} €" if len(outn) else "0 €"),
        ("KEEP WATCH (an order lands inside the window)", f"{len(watch)} SKUs / {len(o['watch_model'])} models"),
        ("   of which run out BEFORE the order lands", sm["watch_gap_skus"]),
        ("Why a new order does not help", f"lead time is {S.LEAD_TIME_WEEKS} weeks: an order placed today lands in week {S.LEAD_TIME_WEEKS + 1}, after the window"),
    ], columns=["Measure", "Value"])
    names = dict(zip(results["clean"]["prod"]["SKU"], results["clean"]["prod"]["Modelo"]))
    lab = {k: f"{k}  {names.get(k, '')}" for k in list(run["SKU"]) + list(watch["SKU"]) + list(outn["SKU"])}
    tw, tn = o["traj_with_orders"], o["traj_without_orders"]
    cur = results["weeks"]["current_end"]
    ttl = f"{market} | {BASIS_LABEL[o['basis']]}"
    figs = {"already_out_of_stock": Figure_(lambda f: CH.fig_out_now(f, outn, f"ALREADY OUT of stock, no order in the next {horizon} weeks | {ttl}"), (12, 7)),
            "will_run_out_timeline": Figure_(lambda f: CH.fig_stockout_timeline(f, run, horizon, f"WILL RUN OUT within {horizon} weeks, most urgent first | {ttl}"), (12, 7)),
            "will_run_out_stock_projection": Figure_(lambda f: CH.fig_stockout_trajectory(
                f, tw, tn, run["SKU"].tolist(), cur, horizon, f"Will run out - projected stock | {ttl}", lab), (12, 5.6)),
            "keep_watch_stock_projection": Figure_(lambda f: CH.fig_stockout_trajectory(
                f, tw, tn, watch["SKU"].tolist(), cur, horizon, f"Keep watch (order incoming) - projected stock | {ttl}", lab), (12, 5.6))}
    opt = f"{market} - {BASIS_LABEL[o['basis']]} - {horizon} weeks"
    if selected:
        opt = "Selected - " + opt
    return _sec(TAB_LOW, opt, "running_low",
                {"Summary": summary, "Will run out - models": o["run_model"], "Will run out - SKUs": run,
                 "Already out - models": o["out_model"], "Already out - SKUs": outn, "Keep watch - models": o["watch_model"], "Keep watch - SKUs": watch}, figs,
                note=("Priority = how soon the stock is gone, then revenue at risk. KEEP WATCH SKUs are projected to run out without their purchase order "
                      "but an order lands inside the window; 'Runs out BEFORE the order lands' are the risky ones."))


def sections_stock(results, kind, selection: dict | None = None, all_options=True) -> list[Section]:
    if kind == "low":
        v = views_of(results)
        out, bases = [], v.stockout_bases()
        if selection and selection.get("basis") in bases:
            sec = lowstock_section(results, selection["market"], selection["basis"], selection.get("horizon", S.STOCKOUT_WEEKS_SHORT), selected=True)
            if sec:
                out.append(sec)
        if all_options:
            for market in v.markets:
                for basis in bases:
                    for h in (S.STOCKOUT_WEEKS_SHORT, S.STOCKOUT_WEEKS_LONG):
                        sec = lowstock_section(results, market, basis, h)
                        if sec:
                            out.append(sec)
        return out
    tab = {"best": TAB_BEST, "worst": TAB_WORST, "low": TAB_LOW, "excess": TAB_EXCESS}[kind]
    v = views_of(results)
    horizons = (S.STOCKOUT_WEEKS_SHORT, S.STOCKOUT_WEEKS_LONG) if kind == "low" else (None,)
    out, done = [], set()
    if selection:
        sel = dict(selection)
        out.append(stock_section(results, tab, kind, sel["market"], sel["mode"], sel.get("horizon") if kind == "low" else None,
                                 items=sel.get("items"), selected=True, rank_worst_by=sel.get("rank_worst_by", "weeks_of_cover")))
    if all_options:
        for market in v.markets:
            for mode in ("with_incoming", "without_incoming"):
                if kind in ("best", "worst") and mode == "without_incoming" and False:
                    continue
                for h in horizons:
                    out.append(stock_section(results, tab, kind, market, mode, h))
    return out


# ======================================================================================================================
# 07 Proposals
# ======================================================================================================================
def apply_edits(sku_df: pd.DataFrame, edits: pd.DataFrame | None, method: str) -> pd.DataFrame:
    """Puts the user's adjusted units / approval / comment into an order-proposal table."""
    df = sku_df.copy()
    if edits is None or edits.empty:
        return df
    e = edits[edits["Method"] == method].drop_duplicates("SKU", keep="last").set_index("SKU")
    for col in ("Adjusted units", "Approved", "Comment"):
        if col in e.columns:
            m = df["SKU"].map(e[col])
            df[col] = m.where(m.notna(), df[col])
    df["Approved"] = df["Approved"].astype(bool)
    df["Adjusted units"] = pd.to_numeric(df["Adjusted units"], errors="coerce").fillna(df["Proposed units"]).astype(int)
    df["Adjusted cost (€)"] = (df["Adjusted units"] * df["Unit cost (€)"]).round(2)
    return df


def sections_proposals(results, edits: pd.DataFrame | None = None) -> list[Section]:
    rep = results.get("replenishment")
    if not rep:
        return []
    from analysis import proposals as PR
    out = []
    for method, label in (("xgboost", "XGBoost"), ("derivative", "Derivatives")):
        if method not in rep["order"]:
            continue
        sku = apply_edits(rep["order"][method], edits, method)
        model = PR.group_by_model(sku)
        out.append(_sec(TAB_PROPOSALS, f"Order proposals - {label}", f"order_{method}",
                        {"By model (sizes)": model, "By SKU": sku, "Summary": pd.DataFrame([PR.summarise(sku)])},
                        {"units_by_model": Figure_(lambda f, m=model, l=label: CH.fig_proposal_bars(f, m, f"Units to order by model - {l}"), (10, 6))},
                        note=f"order = max(0, weekly demand x ({S.LEAD_TIME_WEEKS} lead + {S.COVERAGE_WEEKS} coverage weeks) - stock - pending POs). "
                             "Adjusted units / Approved / Comment are your edits."))
    if "order_compare" in rep:
        c = rep["order_compare"]
        out.append(_sec(TAB_PROPOSALS, "Order proposals - comparison", "order_comparison",
                        {"Summary": c["summary"], "By model": c["model"], "By SKU": c["sku"]},
                        {"compare": Figure_(lambda f: CH.fig_order_compare(f, c["model"]), (10, 6.5))}))
    for method, label in (("xgboost", "XGBoost"), ("derivative", "Derivatives")):
        if method in rep["sale"]:
            s = rep["sale"][method]
            out.append(_sec(TAB_PROPOSALS, f"Sale proposals - {label}", f"sale_{method}",
                            {"Models to put on sale": s["model"], "SKUs of those models": s["sku"]},
                            {"excess_units": Figure_(lambda f, m=s["model"], l=label: CH.fig_proposal_bars(
                                f, m, f"Excess units by model - {l}", "Excess units", color=ORANGE_), (10, 6))},
                            note=f"Models whose stock + pending orders cover more than {S.EXCESS_COVER_WEEKS} weeks of demand; suggested discount {S.SALE_DISCOUNT_PCT:.0%}."))
    if "sale_compare" in rep:
        out.append(_sec(TAB_PROPOSALS, "Sale proposals - comparison", "sale_comparison", {"Comparison": rep["sale_compare"]}))
    return out


ORANGE_ = CH.ORANGE


# ======================================================================================================================
# 08 Scenarios
# ======================================================================================================================
def sections_scenarios(results) -> list[Section]:
    rep = results.get("replenishment")
    if not rep or "scenario" not in rep:
        return []
    s = rep["scenario"]
    return [_sec(TAB_SCENARIO, "No action vs XGBoost proposals", "scenarios",
                 {"Summary": s["summary"], "Cumulative by week": s["weekly"], "By model": s["detail"], "Assumptions": s["assumptions"]},
                 {"scenarios": Figure_(lambda f: CH.fig_scenarios(f, s["summary"]), (12, 7)),
                  "cumulative": Figure_(lambda f: CH.fig_scenario_cumulative(f, s["weekly"]), (12, 5))},
                 note="Revenue is net of VAT. Net margin = revenue - cost of units sold. Sale-scenario uplift and clearance rates are assumptions (see Assumptions sheet).")]


# ======================================================================================================================
# 09 Co-sold products
# ======================================================================================================================
def sections_basket(results, k: int | None = None) -> list[Section]:
    out = []
    ks = [k] if k else [None]
    for kk in ks:
        b = results.get("basket") if kk is None or (results.get("basket") and results["basket"]["k"] == kk) else \
            compute_basket_clusters(results["lines"], results["clean"]["prod"], k=kk)
        if not b:
            continue
        label = f"{b['k']} clusters" + (" (selected)" if kk else "")
        out.append(_sec(TAB_BASKET, label, "co_sold_products",
                        {"Clusters": b["clusters"], "Members": b["info"], "Pairs": b["pairs"], "Cluster count scores": b["k_scores"],
                         "Note": pd.DataFrame({"Note": [b["note"]]})},
                        {"heatmap": Figure_(lambda f, b=b: CH.fig_basket_heatmap(f, b), (11, 9)),
                         "clusters": Figure_(lambda f, b=b: CH.fig_basket_clusters(f, b), (11, 4.8)),
                         "dendrogram": Figure_(lambda f, b=b: CH.fig_dendrogram(f, b), (12, 6))},
                        note=b["note"]))
    return out


# ======================================================================================================================
# 10-12 XGBoost
# ======================================================================================================================
def sections_xgb(results, selection: dict | None = None) -> list[Section]:
    x = results.get("xgb")
    if not x:
        return []
    from model import config as MC
    from model import views as MV
    from model.export import _run_info
    out = []
    top_sku = MV.forecast_view(x, "SKU").head(8)["SKU"].astype(str).tolist()
    top_prod = MV.forecast_view(x, "Product").head(8)["Producto"].astype(str).tolist()
    figs = {"forecast_top_skus": Figure_(lambda f: CH.fig_forecast_lines(f, x, "SKU", top_sku), (12, 5.4)),
            "forecast_top_products": Figure_(lambda f: CH.fig_forecast_lines(f, x, "Product", top_prod), (12, 5.4))}
    tables = {"Forecast by SKU": MV.forecast_view(x, "SKU"), "Forecast by Producto": MV.forecast_view(x, "Product"),
              "Run info": _run_info(x)}
    if selection and selection.get("items"):
        lvl, items = selection["level"], selection["items"][:12]
        figs = {"selected_forecast": Figure_(lambda f: CH.fig_forecast_lines(f, x, lvl, items), (12, 5.4)), **figs}
        tables = {"Selected": MV.forecast_view(x, lvl, items), **tables}
    out.append(_sec(TAB_XGB, "Forecast" + (" (selected + all)" if selection else ""), "xgboost_forecast", tables, figs,
                    note="Units forecast per SKU / Producto for next week and in 8 weeks, XGBoost next to the derivative forecast."))
    for h in x["meta"]["horizons"]:
        imp = x["shap"][h]["importance"]
        out.append(_sec(TAB_SHAP, MC.horizon_label(h), "shap_importance", {"Global importance": imp, "Single-forecast SHAP": x["shap"][h]["local"]},
                        {"global_importance": Figure_(lambda f, imp=imp, h=h: CH.fig_shap_global(f, imp, f"Global SHAP importance - {MC.horizon_label(h)}"), (10, 6))},
                        note="Orange bars are the co-sold product features."))
    out.append(_sec(TAB_CMP, "Back-test", "xgboost_vs_derivatives",
                    {"Metrics": x["comparison_metrics"], "Weekly back-test": x["backtest_weekly"]},
                    {"backtest": Figure_(lambda f: CH.fig_backtest(f, x["comparison_metrics"], x["backtest_weekly"]), (12, 5))}))
    return out


# ======================================================================================================================
# entry points
# ======================================================================================================================
def build_everything(results, edits=None) -> list[Section]:
    s = []
    s += sections_quality(results) + sections_weekly(results) + sections_distribution(results)
    for kind in ("best", "worst", "low", "excess"):
        s += sections_stock(results, kind)
    s += sections_proposals(results, edits) + sections_scenarios(results) + sections_basket(results) + sections_xgb(results)
    return s


def build_tab(results, tab: str, selection: dict | None = None, edits=None) -> list[Section]:
    """Sections of ONE tab: the user's selection first, then every other option automatically."""
    if tab == TAB_QUALITY:
        return sections_quality(results)
    if tab == TAB_WEEKLY:
        return sections_weekly(results)
    if tab == TAB_DIST:
        return sections_distribution(results)
    if tab in (TAB_BEST, TAB_WORST, TAB_LOW, TAB_EXCESS):
        kind = {TAB_BEST: "best", TAB_WORST: "worst", TAB_LOW: "low", TAB_EXCESS: "excess"}[tab]
        return sections_stock(results, kind, selection)
    if tab == TAB_PROPOSALS:
        return sections_proposals(results, edits)
    if tab == TAB_SCENARIO:
        return sections_scenarios(results)
    if tab == TAB_BASKET:
        return sections_basket(results) + (sections_basket(results, selection["k"]) if selection and selection.get("k") else [])
    if tab in (TAB_XGB, TAB_SHAP, TAB_CMP):
        return [s for s in sections_xgb(results, selection) if s.tab == tab]
    return []
