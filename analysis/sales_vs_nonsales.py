"""Direct comparison between 'sales' (special + welcome-code lines) and 'non-sales' (full-price lines), influencers excluded."""
from __future__ import annotations

import numpy as np
import pandas as pd

import settings as S
from .sales_analysis import get_week_boundaries, prepare_all_sales


def _metrics(df: pd.DataFrame) -> dict:
    units = float(df["Unidades"].sum())
    rev, mar = float(df["net_revenue"].sum()), float(df["margin"].sum())
    gross_list = float((df["Unidades"] * df["PVP unitario (€)"]).sum())
    lines = len(df)
    return {
        "Order lines": float(lines),
        "Units": units,
        "Net revenue (€)": rev,
        "Margin (€)": mar,
        "Margin %": mar / rev * 100 if rev else np.nan,
        "Avg net price / unit (€)": rev / units if units else np.nan,
        "Avg margin / unit (€)": mar / units if units else np.nan,
        "Avg units / line": units / lines if lines else np.nan,
        "Avg discount % of list price": (1 - df["gross_amount"].sum() / gross_list) * 100 if gross_list else np.nan,
    }


def split_groups(combined: pd.DataFrame) -> dict:
    """Groups used in the comparison. 'Sales' follows settings.WELCOME_COUNTS_AS_SALE."""
    sale_buckets = ["Special", "Welcome code"] if S.WELCOME_COUNTS_AS_SALE else ["Special"]
    non_buckets = ["Full price"] if S.WELCOME_COUNTS_AS_SALE else ["Full price", "Welcome code"]
    return {
        "Non-sales (full price)": combined[combined["price_bucket"].isin(non_buckets)],
        "Sales (special + welcome)": combined[combined["price_bucket"].isin(sale_buckets)],
        "  of which Special price": combined[combined["price_bucket"] == "Special"],
        "  of which Welcome code": combined[combined["price_bucket"] == "Welcome code"],
    }


def compute_sales_vs_nonsales(normal_sales_df, special_sales_df, prod_df, target_date="09-11-2025", find_latest_monday=True,
                              market: str | None = None) -> dict:
    """Returns:
      current / previous / last_year   one table each: rows = metrics, columns = Non-sales | Sales | of which ... | Sales - Non-sales
      by_market                        units, share of sales and margin % of each group per market (current week)
      by_category                      same by category
      weekly                           weekly units / revenue / margin per group over the whole history
      period_total                     whole history, rows = metrics
    """
    _n, _s, combined = prepare_all_sales(normal_sales_df, special_sales_df, prod_df)
    if market:
        combined = combined[combined["Mercado"] == market]
    weeks = get_week_boundaries(target_date, find_latest_monday)

    def window(start, end):
        return combined[(combined["Fecha"] >= start) & (combined["Fecha"] <= end + pd.Timedelta(hours=23, minutes=59))]

    def table(df):
        groups = split_groups(df)
        t = pd.DataFrame({name: pd.Series(_metrics(g)) for name, g in groups.items()})
        nonsale, sale = t.iloc[:, 0], t.iloc[:, 1]
        t["Sales - Non-sales"] = sale - nonsale
        t["Sales / Non-sales"] = np.where(nonsale.abs() > 1e-9, sale / nonsale, np.nan)
        # metrics that are shares of a total: show the share of sales in the total instead of a ratio
        tot_units = df["Unidades"].sum()
        t.loc["Share of units %", :] = [g["Unidades"].sum() / tot_units * 100 if tot_units else np.nan for g in groups.values()] + [np.nan, np.nan]
        tot_rev = df["net_revenue"].sum()
        t.loc["Share of net revenue %", :] = [g["net_revenue"].sum() / tot_rev * 100 if tot_rev else np.nan for g in groups.values()] + [np.nan, np.nan]
        return t.reset_index().rename(columns={"index": "Metric"})

    cur = window(weeks["current_start"], weeks["current_end"])
    prv = window(weeks["prev_start"], weeks["prev_end"])
    ly = window(weeks["ly_start"], weeks["ly_end"])

    def by(dim, df):
        rows = []
        for gname, g in list(split_groups(df).items())[:2]:
            a = g.groupby(dim).agg(Units=("Unidades", "sum"), net=("net_revenue", "sum"), margin=("margin", "sum")).reset_index()
            a["Group"] = gname
            rows.append(a)
        if not rows:
            return pd.DataFrame()
        out = pd.concat(rows)
        piv = out.pivot_table(index=dim, columns="Group", values=["Units", "net", "margin"], fill_value=0.0)
        piv.columns = [f"{b} - {'Units' if a == 'Units' else 'Net revenue (€)' if a == 'net' else 'Margin (€)'}" for a, b in piv.columns]
        res = piv.reset_index()
        s_col, n_col = "Sales (special + welcome) - Units", "Non-sales (full price) - Units"
        if s_col in res and n_col in res:
            res["Sales share of units %"] = np.where(res[s_col] + res[n_col] != 0, res[s_col] / (res[s_col] + res[n_col]) * 100, np.nan)
        return res

    wk = combined.copy()
    wk["week_start"] = wk["Fecha"].dt.normalize() - pd.to_timedelta(wk["Fecha"].dt.dayofweek, unit="D")
    series = []
    for gname, g in list(split_groups(wk).items())[:2]:
        a = g.groupby("week_start").agg(Units=("Unidades", "sum"), net_revenue=("net_revenue", "sum"), margin=("margin", "sum"))
        a["Group"] = gname
        series.append(a.reset_index())
    weekly = pd.concat(series, ignore_index=True)

    return {"current": table(cur), "previous": table(prv), "last_year": table(ly), "period_total": table(combined),
            "by_market": by("Mercado", cur), "by_category": by("Categoría", cur), "weekly": weekly, "weeks": weeks}
