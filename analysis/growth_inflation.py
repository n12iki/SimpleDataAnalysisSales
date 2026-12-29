"""Growth-adjusted and inflation-adjusted views of the weekly comparison.

Growth adjustment (what the user asked for)
    growth factor = sales of this period / sales of the same period last year, for the MONTH (month-to-date) or the
    YEAR (year-to-date).  "Last year, same week" x growth factor = what last year's week would be if it had grown
    with the company, so that this week can be compared like with like.  One factor per metric (units, revenue, margin).

Inflation adjustment
    Euro amounts are restated into constant euros of a base month with the euro-area HICP:
        real = nominal x HICP(base month) / HICP(month of the sale)
    The base month is the month of the target week.
"""
from __future__ import annotations

import logging

import numpy as np
import pandas as pd

import settings as S

log = logging.getLogger("inflation")
METRICS = ["Unidades", "net_revenue", "margin"]
REAL = {"net_revenue": "net_revenue_real", "margin": "margin_real"}


# ----------------------------------------------------------------------------------------------------------------
# HICP
# ----------------------------------------------------------------------------------------------------------------
def load_hicp(path: str | None = None) -> pd.Series:
    """Monthly HICP index indexed by month start."""
    df = pd.read_csv(path or S.HICP_FILE)
    idx = pd.to_datetime(df.iloc[:, 0].astype(str) + "-01")
    return pd.Series(df.iloc[:, 1].astype(float).to_numpy(), index=idx).sort_index()


def hicp_for_dates(dates: pd.Series, hicp: pd.Series | None = None) -> pd.Series:
    """HICP value for each date (the month's value; months outside the table use the nearest known month)."""
    hicp = load_hicp() if hicp is None else hicp
    months = pd.to_datetime(dates).dt.to_period("M").dt.to_timestamp()
    out = months.map(hicp)
    if out.isna().any():
        out = out.fillna(pd.Series(np.where(months < hicp.index.min(), hicp.iloc[0], hicp.iloc[-1]), index=months.index))
        log.warning("Some sale dates are outside the HICP table; the nearest month was used.")
    return out


def add_real_values(df: pd.DataFrame, base_date, hicp: pd.Series | None = None) -> pd.DataFrame:
    """Adds net_revenue_real / margin_real in constant euros of the month of base_date, plus the factor used."""
    hicp = load_hicp() if hicp is None else hicp
    out = df.copy()
    base = float(hicp_for_dates(pd.Series([pd.Timestamp(base_date)]), hicp).iloc[0])
    out["inflation_factor"] = base / hicp_for_dates(out["Fecha"], hicp).to_numpy()
    out["net_revenue_real"] = out["net_revenue"] * out["inflation_factor"]
    out["margin_real"] = out["margin"] * out["inflation_factor"]
    return out


# ----------------------------------------------------------------------------------------------------------------
# periods
# ----------------------------------------------------------------------------------------------------------------
def _between(df, start, end):
    return df[(df["Fecha"] >= start) & (df["Fecha"] <= end + pd.Timedelta(hours=23, minutes=59, seconds=59))]


def _sum(df):
    cols = [c for c in METRICS + list(REAL.values()) if c in df.columns]
    s = df[cols].sum() if len(df) else pd.Series(0.0, index=cols)
    return {c: float(s.get(c, 0.0)) for c in cols}


def growth_windows(weeks: dict, first_data_date: pd.Timestamp) -> dict:
    """(this-year window, last-year window) for the month-to-date and the year-to-date growth.

    Windows end with the target week and are compared with the same dates 52 weeks (364 days) earlier, so the
    weekdays line up exactly like the 'same week last year' column.
    The year window starts on 1 January, or - if the data starts later - on the first day that also has a
    last-year counterpart (otherwise early-year days with no last-year data would inflate the growth).
    """
    end = weeks["current_end"].normalize()
    shift = pd.Timedelta(weeks=52)
    out = {}
    m_start = pd.Timestamp(end.year, end.month, 1)
    # a week that starts at the very end of a month would give a 1-2 day window: use the target week start instead
    m_start = min(m_start, weeks["current_start"].normalize())
    y_start = max(pd.Timestamp(end.year, 1, 1), first_data_date.normalize() + shift)
    for basis, start in (("month", m_start), ("year", y_start)):
        out[basis] = {"cur": (start, end), "ly": (start - shift, end - shift)}
    return out


def growth_factors(full: pd.DataFrame, weeks: dict) -> pd.DataFrame:
    """One row per basis with the growth factor of each metric (this period / same period last year)."""
    wins = growth_windows(weeks, full["Fecha"].min())
    rows = []
    for basis, w in wins.items():
        cur, ly = _sum(_between(full, *w["cur"])), _sum(_between(full, *w["ly"]))
        row = {"Basis": {"month": "Month to date", "year": "Year to date"}[basis],
               "This year window": f"{w['cur'][0]:%d-%m-%Y} to {w['cur'][1]:%d-%m-%Y}",
               "Last year window": f"{w['ly'][0]:%d-%m-%Y} to {w['ly'][1]:%d-%m-%Y}", "_basis": basis}
        for m in METRICS + list(REAL.values()):
            row[m] = cur[m] / ly[m] if ly.get(m, 0) not in (0, 0.0) else np.nan
        rows.append(row)
    return pd.DataFrame(rows)


def comparison_table(full: pd.DataFrame, weeks: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Weekly comparison with growth-adjusted and inflation-adjusted columns.

    full must contain real values (see add_real_values). Returns (table, growth_factors).
    Rows: Current Week, Previous Week, LY same week (actual), LY x month growth, LY x year growth.
    Columns: nominal units / revenue / margin, and the same revenue / margin in constant euros of the target month.
    """
    cur = _sum(_between(full, weeks["current_start"], weeks["current_end"]))
    prv = _sum(_between(full, weeks["prev_start"], weeks["prev_end"]))
    ly = _sum(_between(full, weeks["ly_start"], weeks["ly_end"]))
    gf = growth_factors(full, weeks)
    rows = [("Current Week", cur), ("Previous Week", prv), ("Last Year Same Week (Actual)", ly)]
    for _, g in gf.iterrows():
        adj = {m: ly[m] * (g[m] if pd.notna(g[m]) else np.nan) for m in METRICS + list(REAL.values())}
        rows.append((f"Last Year x Growth ({g['Basis']})", adj))
    table = pd.DataFrame([{"Period": name, "Units Sold": d["Unidades"], "Net Revenue (€)": d["net_revenue"],
                           "Margin (€)": d["margin"], "Net Revenue real (€)": d["net_revenue_real"],
                           "Margin real (€)": d["margin_real"]} for name, d in rows])
    cur_row = table.iloc[0]
    for col in ("Units Sold", "Net Revenue (€)", "Margin (€)"):
        table[f"{col.split(' (')[0]} vs current %"] = np.where(table[col] != 0, (cur_row[col] / table[col] - 1) * 100, np.nan)
    table.loc[0, [c for c in table.columns if c.endswith("vs current %")]] = np.nan
    return table, gf.drop(columns="_basis")


def weekly_series(full: pd.DataFrame) -> pd.DataFrame:
    """Every week: units, nominal and real revenue / margin (for the inflation chart)."""
    d = full.copy()
    d["week_start"] = d["Fecha"].dt.normalize() - pd.to_timedelta(d["Fecha"].dt.dayofweek, unit="D")
    cols = [c for c in ["Unidades", "net_revenue", "net_revenue_real", "margin", "margin_real"] if c in d.columns]
    out = d.groupby("week_start")[cols].sum().reset_index()
    out["inflation_factor"] = np.where(out["net_revenue"] != 0, out["net_revenue_real"] / out["net_revenue"], np.nan)
    return out
