"""One short 'what to decide' box per tab, written from the numbers (B10). Each function returns a list of lines."""
from __future__ import annotations

import numpy as np
import pandas as pd

import settings as S


def _pct(a, b):
    return (a / b - 1) * 100 if b else np.nan


def _f(x, d=0):
    return f"{x:,.{d}f}" if pd.notna(x) else "n/a"


def weekly(results, key="with_special_sales") -> list[str]:
    t = results["week_comparison"][key]["table"].set_index("Period")
    cur, prev = t.loc["Current Week"], t.loc["Previous Week"]
    m = t.loc["Last Year x Growth (Month to date)"]
    ly = t.loc["Last Year Same Week (Actual)"]
    lines = [f"Revenue {_f(cur['Net Revenue (€)'])} € ({_pct(cur['Net Revenue (€)'], prev['Net Revenue (€)']):+.1f}% vs previous week, "
             f"{_pct(cur['Net Revenue (€)'], ly['Net Revenue (€)']):+.0f}% vs last year's raw week)."]
    g = _pct(cur["Net Revenue (€)"], m["Net Revenue (€)"])
    verdict = "in line with" if abs(g) < 3 else ("ahead of" if g > 0 else "behind")
    lines.append(f"Once last year is scaled by the company's growth, this week is {verdict} it ({g:+.1f}%): the raw +"
                 f"{_pct(cur['Net Revenue (€)'], ly['Net Revenue (€)']):.0f}% is mostly growth, not an unusual week.")
    real = results["week_comparison"][key]["table"]
    lines.append("Inflation moves euro figures by only ~" + f"{abs(_pct(ly['Net Revenue real (€)'], ly['Net Revenue (€)'])):.1f}% for last year's week, so volume and price, not the euro, drive the change.")
    return lines


def sales_vs_non(results) -> list[str]:
    t = results["sales_vs_non"]["current"].set_index("Metric")
    s, n = "Sales (special + welcome)", "Non-sales (full price)"
    share = t.loc["Share of units %", s]
    return [f"{share:.0f}% of this week's units sold with a promo/special price, {t.loc['Share of net revenue %', s]:.0f}% of revenue.",
            f"A promo unit earns {_f(t.loc['Avg margin / unit (€)', s], 1)} € margin vs {_f(t.loc['Avg margin / unit (€)', n], 1)} € at full price "
            f"(margin {t.loc['Margin %', s]:.0f}% vs {t.loc['Margin %', n]:.0f}%).",
            "Decide: keep the promo calendar as is if promo volume is small; if it grows, check it is not just moving full-price demand."]


def distribution(results) -> list[str]:
    d = results["distribution"]
    b = d["by_price_bucket"].set_index("Price bucket")
    top = d["by_market"].sort_values("Unidades", ascending=False).head(1)
    return [f"Full price {b.loc['Full price', 'Unit share %']:.0f}%, special price {b.loc['Special', 'Unit share %']:.1f}%, WELCOME10 code "
            f"{b.loc['Welcome code', 'Unit share %']:.1f}% of units.",
            (f"Largest market: {top['Mercado'].iloc[0]} with {top['Unidades'].iloc[0]:.0f} units." if len(top) else "")]


def best_worst(results, market="Total") -> list[str]:
    from reporting.bundles import views_of
    p = views_of(results).model_perf(market)
    best, worst = p["top_10_best"], p["top_10_worst"]
    allm = p["all_models"]
    dead = allm[(allm["Stock disponible (uds)"] > 0) & (allm["avg_weekly_units_4w"] == 0)]
    return [f"Best: {best['Modelo'].iloc[0]} ({best['total_units'].iloc[0]:.0f} units). Worst by cover: {worst['Modelo'].iloc[0] if len(worst) else 'n/a'} "
            f"({'no sales in 4 weeks' if len(worst) and worst['weeks_of_cover'].iloc[0] >= 999 else _f(worst['weeks_of_cover'].iloc[0]) + ' weeks' if len(worst) else ''}).",
            f"{len(dead)} model{'s' if len(dead) != 1 else ''} hold{'' if len(dead) != 1 else 's'} stock ({_f(dead['Stock disponible (uds)'].sum())} units) but sold nothing in the last 4 weeks.",
            "Decide: stop reordering and consider markdowns for the zero-sales models."]


def running_low(results, market="Total", basis="xgboost", horizon=None) -> list[str]:
    from reporting.bundles import views_of
    h = horizon or S.STOCKOUT_WEEKS_SHORT
    o = views_of(results).stockout(market, basis, h)
    if not o:
        return ["The stock-out analysis needs the replenishment data."]
    run, outn, watch, rm = o["run_sku"], o["out_sku"], o["watch_sku"], o["run_model"]
    rc = lambda d: [c for c in d.columns if c.startswith("Revenue at risk")][0]
    lines = []
    pl = lambda n, w: f"{n} {w}{'' if n == 1 else 's'}"
    if len(run):
        first = run.iloc[0]
        lines.append(f"WILL RUN OUT within {h} weeks (has stock today, no order coming): {pl(len(run), 'SKU')} in {pl(len(rm), 'model')}. "
                     f"First: {first['SKU']} ({first['Modelo']}) in ~{first['Days until stock-out']:.0f} days. Revenue at risk until a new order could land: {run[rc(run)].sum():,.0f} €.")
    else:
        lines.append(f"No SKU with stock today runs out within {h} weeks without an order coming.")
    lines.append(f"ALREADY OUT OF STOCK with nothing landing in the next {h} weeks: {pl(len(outn), 'SKU')} in {pl(len(o['out_model']), 'model')} - "
                 f"{outn[rc(outn)].sum():,.0f} € of sales at risk until a new order could land." if len(outn) else "No SKU is already out of stock without an order coming.")
    lines.append(f"KEEP WATCH: {pl(len(watch), 'SKU')} would run out but have an order landing inside the window - "
                 f"{o['summary']['watch_gap_skus']} of them are out BEFORE it lands.")
    lines.append(f"With a {S.LEAD_TIME_WEEKS}-week lead time a new order cannot land inside {h} weeks: decide between expediting open orders, "
                 "moving stock between markets or accepting the lost sales; the order proposal covers the weeks after that.")
    return lines


def excess(results, market="Total", mode="with_incoming") -> list[str]:
    t = __import__("reporting.bundles", fromlist=["views_of"]).views_of(results).excess_totals(market, mode)
    return [f"{t['models']} models hold more than {S.EXCESS_COVER_WEEKS} weeks of cover: {_f(t['units'])} excess units, "
            f"{_f(t['value'])} € of stock value at cost ({market}).",
            "Decide: cancel pending purchase orders for these models and put the largest ones on sale (see Proposals > Sale)."]


def proposals(results) -> list[str]:
    rep = results.get("replenishment")
    if not rep:
        return ["Proposals could not be built."]
    d = rep["order"]["derivative"]
    ds = d[d["Proposed units"] > 0]
    lines = [f"Derivatives: order {_f(ds['Proposed units'].sum())} units / {_f(ds['Order cost (€)'].sum())} € across {len(ds)} SKUs "
             f"(demand x ({S.LEAD_TIME_WEEKS}+{S.COVERAGE_WEEKS}) weeks - stock - pending)."]
    if "xgboost" in rep["order"]:
        x = rep["order"]["xgboost"]
        xs = x[x["Proposed units"] > 0]
        cmpd = rep["order_compare"]["sku"]
        lines.append(f"XGBoost: {_f(xs['Proposed units'].sum())} units / {_f(xs['Order cost (€)'].sum())} € across {len(xs)} SKUs; "
                     f"{(cmpd['Verdict'] == 'Both order').sum()} SKUs are ordered by both, {(cmpd['Verdict'] == 'Only XGBoost orders').sum()} only by XGBoost.")
    lines.append(f"{len(rep['sale']['derivative' if 'xgboost' not in rep['sale'] else 'xgboost']['model'])} models qualify for a sale proposal.")
    lines.append("Decide: review the Adjusted units / Approved columns before sending the list to purchasing.")
    return lines


def scenarios(results) -> list[str]:
    rep = results.get("replenishment")
    if not rep or "scenario" not in rep:
        return ["Scenarios need the XGBoost forecast."]
    s = rep["scenario"]["summary"].set_index("Scenario")
    o, sl, b = s.loc["Accept XGBoost order proposals"], s.loc["Accept XGBoost sale proposals"], s.loc["Accept both"]
    return [f"Ordering: {o['Δ revenue vs no action (€)']:+,.0f} € revenue, {o['Δ net margin vs no action (€)']:+,.0f} € net margin "
            f"(buys {_f(o['New purchases (€)'])} € of stock, lost sales {_f(s.loc['No action', 'Unmet demand (units)'])} -> {_f(o['Unmet demand (units)'])} units).",
            f"Sale: {sl['Δ revenue vs no action (€)']:+,.0f} € revenue but {sl['Δ net margin vs no action (€)']:+,.0f} € net margin; frees "
            f"{_f(s.loc['No action', 'Closing stock at cost (€)'] - sl['Closing stock at cost (€)'])} € of stock at cost.",
            f"Both: {b['Δ revenue vs no action (€)']:+,.0f} € revenue, {b['Δ net margin vs no action (€)']:+,.0f} € margin.",
            "Sale uplift and clearance rate are assumptions (settings.py) - test other values before relying on the sale result."]


def basket(results) -> list[str]:
    b = results.get("basket")
    if not b:
        return ["Not enough data."]
    return [b["note"]]


def xgb(results) -> list[str]:
    x = results.get("xgb")
    if not x:
        return [results.get("xgb_error") or "XGBoost did not run."]
    m = x["comparison_metrics"]
    sku = m[m["Level"] == "SKU"].set_index("Horizon")
    return [f"Back-test (SKU level): XGBoost beats the derivative forecast by {sku.loc['Next week', 'MAE improvement %']:.0f}% MAE next week and "
            f"{sku.loc['In 4 weeks', 'MAE improvement %']:+.0f}% in 4 weeks, {sku.loc['In 8 weeks', 'MAE improvement %']:+.0f}% in 8 weeks and "
            f"{sku.loc[f'In {S.LEAD_TIME_WEEKS + S.COVERAGE_WEEKS} weeks', 'MAE improvement %']:+.0f}% in {S.LEAD_TIME_WEEKS + S.COVERAGE_WEEKS} weeks.",
            "Co-sold product features are included but add no measurable accuracy (see the SHAP tab)."]


def quality(results) -> list[str]:
    rep = results["report"]
    asm = [i.code for i in rep.issues if i.assumption]
    return [rep.summary_line() + ".", "Assumptions to confirm: " + ", ".join(asm) + "." if asm else ""]
