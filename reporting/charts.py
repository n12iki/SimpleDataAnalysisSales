"""Every chart of the app as a pure function: fig_xxx(fig, data...) draws on a matplotlib Figure and returns it.

The GUI passes the Figure that lives inside a Tk canvas; the export passes a fresh Figure and saves it as PNG, so what you
see on screen is exactly what is exported."""
from __future__ import annotations

import numpy as np
import pandas as pd
import matplotlib.dates as mdates
import matplotlib.lines as mlines
from matplotlib.figure import Figure

import settings as _S
S_LEAD = _S.LEAD_TIME_WEEKS
BLUE, ORANGE, GREEN, GREY, RED, PURPLE, DARK = "#2b5c8f", "#e08e45", "#3c8d5a", "#8a94a3", "#c0504d", "#7a5aa6", "#222222"
PALETTE = [BLUE, ORANGE, GREEN, PURPLE, RED, "#17a2b8", "#b8860b", "#6c757d", "#e377c2", "#8c564b", "#bcbd22", "#1f77b4"]


def new_fig(w=10, h=5.2) -> Figure:
    return Figure(figsize=(w, h), dpi=100)


def _eur(x, _=None):
    return f"{x:,.0f}"


def _empty(fig, msg="No data for this selection."):
    fig.clear()
    ax = fig.add_subplot(111)
    ax.text(0.5, 0.5, msg, ha="center", va="center", fontsize=11, color="gray")
    ax.axis("off")
    return fig


def _bar_labels(ax, bars, fmt="{:,.0f}", fontsize=7):
    for b in bars:
        h = b.get_height()
        if np.isfinite(h):
            ax.annotate(fmt.format(h), (b.get_x() + b.get_width() / 2, h), xytext=(0, 2), textcoords="offset points",
                        ha="center", va="bottom" if h >= 0 else "top", fontsize=fontsize)


def _style(ax, ylabel=None, title=None):
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    ax.spines[["top", "right"]].set_visible(False)
    if ylabel:
        ax.set_ylabel(ylabel)
    if title:
        ax.set_title(title, fontsize=10, fontweight="bold")


# ======================================================================================================================
# Weekly summary
# ======================================================================================================================
PERIOD_SHORT = {"Current Week": "Current", "Previous Week": "Previous", "Last Year Same Week (Actual)": "LY actual",
                "Last Year x Growth (Month to date)": "LY x month\ngrowth", "Last Year x Growth (Year to date)": "LY x year\ngrowth"}
PERIOD_COLOR = {"Current Week": DARK, "Previous Week": BLUE, "Last Year Same Week (Actual)": GREY,
                "Last Year x Growth (Month to date)": ORANGE, "Last Year x Growth (Year to date)": "#c9742b"}


def fig_periods(fig, table: pd.DataFrame, title: str, real: bool = False):
    """Units, net revenue and margin of the current week against the other periods (growth-adjusted LY included)."""
    fig.clear()
    if table is None or table.empty:
        return _empty(fig)
    cols = [("Units Sold", "Units"),
            ("Net Revenue real (€)" if real else "Net Revenue (€)", "Net revenue (constant €)" if real else "Net revenue (€)"),
            ("Margin real (€)" if real else "Margin (€)", "Margin (constant €)" if real else "Margin (€)")]
    names = table["Period"].tolist()
    colors = [PERIOD_COLOR.get(n, GREY) for n in names]
    labels = [PERIOD_SHORT.get(n, n) for n in names]
    for i, (col, lab) in enumerate(cols):
        ax = fig.add_subplot(1, 3, i + 1)
        bars = ax.bar(range(len(names)), table[col], color=colors)
        _bar_labels(ax, bars)
        ax.set_xticks(range(len(names)))
        ax.set_xticklabels(labels, fontsize=7)
        _style(ax, title=lab)
        if i:
            ax.yaxis.set_major_formatter(_eur)
    fig.suptitle(title, fontsize=11, fontweight="bold")
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    return fig


def fig_growth_factors(fig, growth: pd.DataFrame, title="Growth factors used (this year / same period last year)"):
    fig.clear()
    if growth is None or growth.empty:
        return _empty(fig)
    metrics = [("Unidades", "Units"), ("net_revenue", "Net revenue"), ("margin", "Margin"),
               ("net_revenue_real", "Net revenue (constant €)")]
    ax = fig.add_subplot(111)
    w = 0.8 / len(growth)
    for i, (_, g) in enumerate(growth.iterrows()):
        vals = [g[m] for m, _ in metrics]
        bars = ax.bar(np.arange(len(metrics)) + i * w, vals, w, label=f"{g['Basis']}  ({g['This year window']} vs {g['Last year window']})",
                      color=[ORANGE, "#c9742b"][i % 2])
        _bar_labels(ax, bars, "{:.2f}x", 8)
    ax.axhline(1, color=GREY, linestyle="--", linewidth=1)
    ax.set_xticks(np.arange(len(metrics)) + w * (len(growth) - 1) / 2)
    ax.set_xticklabels([n for _, n in metrics])
    ax.legend(fontsize=8)
    _style(ax, "growth factor", title)
    fig.tight_layout()
    return fig


def fig_real_vs_nominal(fig, series: pd.DataFrame, base_month, title="Weekly net revenue: nominal vs constant euros"):
    """Two panels: weekly net revenue in the euros of the day vs in constant euros of the base month, and the euro factor."""
    fig.clear()
    if series is None or series.empty:
        return _empty(fig)
    s = series.sort_values("week_start")
    ax1 = fig.add_subplot(211)
    ax1.plot(s["week_start"], s["net_revenue"], color=BLUE, linewidth=1.8, label="Nominal (euros of the day)")
    ax1.plot(s["week_start"], s["net_revenue_real"], color=ORANGE, linewidth=1.8,
             label=f"Real (constant euros of {pd.Timestamp(base_month):%b %Y})")
    ax1.yaxis.set_major_formatter(_eur)
    ax1.legend(fontsize=8)
    _style(ax1, "Net revenue / week (€)", title)
    ax2 = fig.add_subplot(212, sharex=ax1)
    ax2.plot(s["week_start"], (s["inflation_factor"] - 1) * 100, color=RED, linewidth=1.6)
    ax2.axhline(0, color=GREY, linewidth=0.8)
    _style(ax2, "Inflation correction %")
    ax2.set_title("How much older euros are scaled up to reach the base month (HICP euro area)", fontsize=9)
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
    fig.tight_layout()
    return fig


# ======================================================================================================================
# Sales vs non-sales
# ======================================================================================================================
SALES_COL, NON_COL = "Sales (special + welcome)", "Non-sales (full price)"


def fig_sales_vs_non(fig, tbl: pd.DataFrame, title):
    fig.clear()
    if tbl is None or tbl.empty:
        return _empty(fig)
    t = tbl.set_index("Metric")
    panels = [("Units", "Units"), ("Net revenue (€)", "Net revenue (€)"), ("Margin %", "Margin %"),
              ("Avg net price / unit (€)", "Avg net price / unit (€)"), ("Avg margin / unit (€)", "Avg margin / unit (€)"),
              ("Avg discount % of list price", "Avg discount %")]
    for i, (m, lab) in enumerate(panels):
        ax = fig.add_subplot(2, 3, i + 1)
        vals = [t.loc[m, NON_COL], t.loc[m, SALES_COL]]
        bars = ax.bar(["Non-sales", "Sales"], vals, color=[BLUE, ORANGE])
        _bar_labels(ax, bars, "{:,.1f}" if "€" in m and "Net" not in m or "%" in m else "{:,.0f}", 8)
        _style(ax, title=lab)
    fig.suptitle(title, fontsize=11, fontweight="bold")
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    return fig


def fig_sales_vs_non_weekly(fig, weekly: pd.DataFrame, last_weeks=60):
    fig.clear()
    if weekly is None or weekly.empty:
        return _empty(fig)
    wk = weekly.pivot_table(index="week_start", columns="Group", values="Units", fill_value=0).sort_index().tail(last_weeks)
    ax = fig.add_subplot(211)
    for col, color in ((NON_COL, BLUE), (SALES_COL, ORANGE)):
        if col in wk:
            ax.plot(wk.index, wk[col], color=color, linewidth=1.8, label=col)
    ax.legend(fontsize=8)
    _style(ax, "Units / week", "Weekly units: non-sales vs sales")
    ax2 = fig.add_subplot(212, sharex=ax)
    share = wk.get(SALES_COL, 0) / wk.sum(axis=1).replace(0, np.nan) * 100
    ax2.fill_between(wk.index, share, color=ORANGE, alpha=0.35)
    ax2.plot(wk.index, share, color=ORANGE, linewidth=1.4)
    _style(ax2, "% of units on sale", "Share of units sold on sale / with a promo code")
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
    fig.tight_layout()
    return fig


def fig_sales_vs_non_by(fig, by: pd.DataFrame, dim: str, title):
    fig.clear()
    if by is None or by.empty:
        return _empty(fig)
    n, s = f"{NON_COL} - Units", f"{SALES_COL} - Units"
    d = by.sort_values(n, ascending=False)
    ax = fig.add_subplot(111)
    x = np.arange(len(d))
    ax.bar(x, d[n], color=BLUE, label="Non-sales")
    ax.bar(x, d[s], bottom=d[n], color=ORANGE, label="Sales")
    for i, (a, b) in enumerate(zip(d[n], d[s])):
        if a + b > 0:
            ax.annotate(f"{b / (a + b) * 100:.0f}% sale", (i, a + b), xytext=(0, 2), textcoords="offset points", ha="center", fontsize=7)
    ax.set_xticks(x)
    ax.set_xticklabels(d[dim], rotation=30 if len(d) > 7 else 0, ha="right" if len(d) > 7 else "center")
    ax.legend(fontsize=8)
    _style(ax, "Units (current week)", title)
    fig.tight_layout()
    return fig


# ======================================================================================================================
# Distribution
# ======================================================================================================================
def fig_price_buckets(fig, bucket: pd.DataFrame, title="Current week by price bucket"):
    fig.clear()
    if bucket is None or bucket.empty:
        return _empty(fig)
    cols = {"Full price": BLUE, "Special": ORANGE, "Welcome code": GREEN}
    for i, (col, lab) in enumerate((("Unidades", "Units"), ("net_revenue", "Net revenue (€)"), ("margin", "Margin (€)"))):
        ax = fig.add_subplot(1, 3, i + 1)
        bars = ax.bar(bucket["Price bucket"], bucket[col], color=[cols.get(b, GREY) for b in bucket["Price bucket"]])
        _bar_labels(ax, bars)
        ax.tick_params(axis="x", labelsize=8)
        _style(ax, title=lab)
    fig.suptitle(title, fontsize=11, fontweight="bold")
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    return fig


def fig_dist_bars(fig, df: pd.DataFrame, col: str, title: str):
    fig.clear()
    if df is None or df.empty:
        return _empty(fig)
    d = df.sort_values("Unidades", ascending=False)
    ax = fig.add_subplot(111)
    x = np.arange(len(d))
    bars = ax.bar(x - 0.2, d["Unidades"], 0.4, color=BLUE, label="Units")
    _bar_labels(ax, bars)
    ax2 = ax.twinx()
    bars2 = ax2.bar(x + 0.2, d["net_revenue"], 0.4, color=ORANGE, label="Net revenue (€)")
    ax2.yaxis.set_major_formatter(_eur)
    ax.set_xticks(x)
    ax.set_xticklabels(d[col], rotation=30 if len(d) > 7 else 0, ha="right" if len(d) > 7 else "center", fontsize=8)
    ax.legend(handles=[bars, bars2], labels=["Units", "Net revenue (€)"], fontsize=8, loc="upper right")
    _style(ax, "Units", title)
    fig.tight_layout()
    return fig


# ======================================================================================================================
# Best / worst models
# ======================================================================================================================
def fig_top_models(fig, df: pd.DataFrame, kind: str, title: str):
    fig.clear()
    if df is None or df.empty:
        return _empty(fig)
    d = df.head(10).iloc[::-1]
    ax = fig.add_subplot(121)
    if kind == "best":
        bars = ax.barh(d["Modelo"], d["total_units"], color=BLUE)
        ax.set_xlabel("Units sold in the week")
    else:
        bars = ax.barh(d["Modelo"], d["weeks_of_cover"], color=RED)
        ax.set_xlabel("Weeks of cover (999 = no sales in 4 weeks)")
    ax.tick_params(axis="y", labelsize=7)
    ax.grid(axis="x", linestyle="--", alpha=0.4)
    ax.set_title("Units sold" if kind == "best" else "Weeks of cover", fontsize=10, fontweight="bold")
    ax2 = fig.add_subplot(122, sharey=ax)
    h = 0.4
    y = np.arange(len(d))
    ax2.barh(y + h / 2, d["sell_through"] * 100, h, color=GREEN, label="Weekly sell-through")
    ax2.barh(y - h / 2, d["sell_through_cumulative"].fillna(0) * 100, h, color=PURPLE, label="Cumulative sell-through (sold / received)")
    ax2.set_yticks(y)
    ax2.set_yticklabels(d["Modelo"], fontsize=7)
    ax2.legend(fontsize=7, loc="lower right")
    ax2.set_xlabel("%")
    ax2.set_title("Sell-through", fontsize=10, fontweight="bold")
    ax2.grid(axis="x", linestyle="--", alpha=0.4)
    plt_labels = ax2.get_yticklabels()
    for l in plt_labels:
        l.set_visible(False)
    fig.suptitle(title, fontsize=11, fontweight="bold")
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    return fig


# ======================================================================================================================
# Stock trajectory (running low / excess / best / worst)
# ======================================================================================================================
def fig_stock_trajectory(fig, pred: pd.DataFrame, items, match_col: str, weekly_hist: pd.DataFrame, current_end, title: str,
                         factor: pd.Series | None = None, max_items: int = 12):
    """Real stock of the last 4 weeks (solid, walked back from today's stock) and the 8-week projection (dotted)."""
    fig.clear()
    items = [str(i) for i in items]
    if not items or pred is None or pred.empty:
        return _empty(fig, "No products selected or no prediction data available.")
    sub = pred[pred[match_col].astype(str).isin(set(items))].copy()
    if sub.empty:
        return _empty(fig, "No matching stock forecast found.")
    note = ""
    if sub[match_col].nunique() > max_items:
        keep = sub.groupby(match_col)["current_stock"].sum().sort_values(ascending=False).head(max_items).index
        note = f"  (showing the {max_items} largest of {sub[match_col].nunique()} selected)"
        sub = sub[sub[match_col].isin(keep)]
    scols = [c for c in ["current_stock"] + [f"ending_stock_week_{k}" for k in range(1, 9)] if c in sub.columns]
    if factor is not None:
        sub[scols] = sub[scols].mul(sub["SKU"].map(factor).fillna(0).clip(0, 1), axis=0)
    agg = sub.groupby(match_col)[scols].sum().reset_index()
    cur = pd.Timestamp(current_end)
    hist_dates = [cur - pd.Timedelta(weeks=i) for i in range(3, -1, -1)]
    pred_dates = [cur + pd.Timedelta(weeks=i) for i in range(0, 9)]
    ax = fig.add_subplot(111)
    handles = []
    for idx, row in agg.iterrows():
        name, color = str(row[match_col]), PALETTE[idx % len(PALETTE)]
        w0 = float(row["current_stock"])
        hv = [w0]
        if weekly_hist is not None and len(weekly_hist):
            skus = sub[sub[match_col].astype(str) == name]["SKU"].unique()
            h = weekly_hist[weekly_hist["SKU"].isin(skus)]
            run = w0
            for k in range(3):
                hi = cur - pd.Timedelta(weeks=k)
                lo = hi - pd.Timedelta(weeks=1)
                run += float(h.loc[(h["week_start"] > lo) & (h["week_start"] <= hi), "units"].sum())
                hv.insert(0, run)
        while len(hv) < 4:
            hv.insert(0, hv[0])
        pv = [w0] + [float(row.get(f"ending_stock_week_{k}", 0)) for k in range(1, 9)]
        ax.plot(hist_dates[-len(hv):], hv, "-o", ms=4, lw=2, color=color)
        ax.plot(pred_dates, pv, ":o", ms=4, lw=2, color=color)
        handles.append(mlines.Line2D([], [], color=color, lw=2, marker="o", ms=4, label=name))
    ax.axvline(cur, color="#555555", linestyle="--", linewidth=1, alpha=0.7)
    ax.text(cur, ax.get_ylim()[1] * 0.93, "  Forecast start", fontsize=8, color="#444444")
    ax.set_title(title + note, fontsize=10, fontweight="bold")
    ax.set_xlabel("Calendar date (end of week)")
    ax.set_ylabel("Stock units")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d-%m-%Y"))
    ax.grid(True, linestyle="--", alpha=0.4)
    style = [mlines.Line2D([], [], color="#555555", linestyle="-", lw=2, label="Real (solid)"),
             mlines.Line2D([], [], color="#555555", linestyle=":", lw=2, label="Predicted (dotted)")]
    ax.legend(handles=handles + style, bbox_to_anchor=(1.02, 1), loc="upper left", fontsize=8, borderaxespad=0.)
    fig.autofmt_xdate(rotation=20)
    fig.tight_layout(rect=[0, 0, 0.82, 1])
    return fig


# ======================================================================================================================
# Running low: will run out / keep watch
# ======================================================================================================================
def fig_stockout_timeline(fig, run_sku: pd.DataFrame, horizon_weeks: int, title: str, n: int = 20):
    """Most urgent SKUs first: days until the stock is gone, the revenue at risk until a new order could land."""
    fig.clear()
    if run_sku is None or run_sku.empty:
        return _empty(fig, "No SKU is projected to run out without an incoming order.")
    d = run_sku.head(n).iloc[::-1]
    ax = fig.add_subplot(111)
    days = d["Days until stock-out"].fillna(horizon_weeks * 7).to_numpy()
    colors = [RED if x <= 0.01 else (ORANGE if x <= 14 else ("#d9b84a" if x <= 28 else BLUE)) for x in days]
    shown = np.maximum(days, 0.6)
    labels = [f"{r.SKU}   {r.Modelo}" for r in d.itertuples()]
    ax.barh(labels, shown, color=colors)
    rev_col = [c for c in d.columns if c.startswith("Revenue at risk")][0]
    for y, (x, rev, dd) in enumerate(zip(shown, d[rev_col], days)):
        ax.annotate(("OUT NOW" if dd <= 0.01 else f"{dd:.0f} d") + f"   {rev:,.0f} € at risk", (x, y), xytext=(4, 0), textcoords="offset points",
                    va="center", fontsize=7)
    for x, lab in ((horizon_weeks * 7, f"{horizon_weeks}-week window"), (S_LEAD * 7, f"a new order placed today lands ({S_LEAD} wk)")):
        ax.axvline(x, color=GREY, linestyle="--", linewidth=1)
        ax.text(x, 1.01, " " + lab, fontsize=7, color="#555555", va="bottom", transform=ax.get_xaxis_transform())
    ax.set_xlim(0, max(horizon_weeks * 7, S_LEAD * 7) + 18)
    ax.tick_params(axis="y", labelsize=7)
    ax.set_xlabel("Days until the stock is gone (no incoming order inside the window)")
    ax.grid(axis="x", linestyle="--", alpha=0.4)
    ax.set_title(title + (f"  (top {n} of {len(run_sku)})" if len(run_sku) > n else ""), fontsize=10, fontweight="bold", pad=22)
    fig.tight_layout()
    return fig


def fig_out_now(fig, out_sku: pd.DataFrame, title: str, n: int = 20):
    """Already out of stock, nothing landing in the window: revenue at risk until a new order could land."""
    fig.clear()
    if out_sku is None or out_sku.empty:
        return _empty(fig, "No SKU is out of stock without an order coming.")
    d = out_sku.head(n).iloc[::-1]
    rev = [c for c in d.columns if c.startswith("Revenue at risk")][0]
    ax = fig.add_subplot(111)
    bars = ax.barh([f"{r.SKU}   {r.Modelo}" for r in d.itertuples()], d[rev], color=RED)
    for b, (u, p_) in zip(bars, zip(d["Weekly demand (next %dw)" % int(d.columns[d.columns.str.startswith("Weekly demand")][0].split("next ")[1][:-2])], d["Proposed order (units)"])):
        ax.annotate(f"{u:.1f}/wk  | proposal {p_}", (b.get_width(), b.get_y() + b.get_height() / 2), xytext=(4, 0), textcoords="offset points", va="center", fontsize=7)
    ax.tick_params(axis="y", labelsize=7)
    ax.xaxis.set_major_formatter(_eur)
    ax.set_xlabel(f"Revenue at risk until a new order could land ({S_LEAD} weeks), €")
    ax.grid(axis="x", linestyle="--", alpha=0.4)
    ax.set_title(title + (f"  (top {n} of {len(out_sku)})" if len(out_sku) > n else ""), fontsize=10, fontweight="bold")
    fig.tight_layout()
    return fig


def fig_stockout_trajectory(fig, traj_with: pd.DataFrame, traj_without: pd.DataFrame, skus: list, snapshot, horizon_weeks: int,
                            title: str, label: dict | None = None, max_items: int = 12):
    """Projected stock for 8 weeks: solid = with the orders already placed, dotted = if no order arrived."""
    fig.clear()
    if not skus:
        return _empty(fig, "Nothing to plot.")
    skus = list(skus)[:max_items]
    a = traj_with.set_index("SKU").reindex(skus)
    b = traj_without.set_index("SKU").reindex(skus)
    cols = [c for c in a.columns if c.startswith("w")]
    x = [pd.Timestamp(snapshot) + pd.Timedelta(weeks=int(c[1:])) for c in cols]
    ax = fig.add_subplot(111)
    handles = []
    for i, sku in enumerate(skus):
        col = PALETTE[i % len(PALETTE)]
        ax.plot(x, a.loc[sku, cols].astype(float), "-o", ms=3.5, lw=2, color=col)
        if not np.allclose(a.loc[sku, cols].astype(float), b.loc[sku, cols].astype(float)):
            ax.plot(x, b.loc[sku, cols].astype(float), ":", lw=1.6, color=col)
        handles.append(mlines.Line2D([], [], color=col, lw=2, marker="o", ms=3.5, label=(label or {}).get(sku, sku)))
    ax.axvspan(pd.Timestamp(snapshot), pd.Timestamp(snapshot) + pd.Timedelta(weeks=horizon_weeks), color=ORANGE, alpha=0.08)
    ax.text(pd.Timestamp(snapshot) + pd.Timedelta(days=1), ax.get_ylim()[1] * 0.95, f" next {horizon_weeks} weeks", fontsize=8, color="#7a5a20")
    ax.axhline(0, color=RED, linewidth=1)
    style = [mlines.Line2D([], [], color="#555555", ls="-", lw=2, label="with orders already placed"),
             mlines.Line2D([], [], color="#555555", ls=":", lw=1.6, label="if no order arrived")]
    ax.legend(handles=handles + style, bbox_to_anchor=(1.02, 1), loc="upper left", fontsize=7.5, borderaxespad=0.)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d-%m"))
    ax.set_ylabel("Stock units (end of week)")
    ax.grid(True, linestyle="--", alpha=0.4)
    ax.set_title(title, fontsize=10, fontweight="bold")
    fig.tight_layout(rect=[0, 0, 0.78, 1])
    return fig


# ======================================================================================================================
# Proposals / scenarios
# ======================================================================================================================
def fig_proposal_bars(fig, model_df: pd.DataFrame, title: str, value_col="Proposed units", n=15, color=BLUE):
    fig.clear()
    if model_df is None or model_df.empty:
        return _empty(fig, "No proposals.")
    d = model_df.sort_values(value_col, ascending=False).head(n).iloc[::-1]
    ax = fig.add_subplot(111)
    bars = ax.barh(d["Modelo"], d[value_col], color=color)
    for b in bars:
        ax.annotate(f"{b.get_width():,.0f}", (b.get_width(), b.get_y() + b.get_height() / 2), xytext=(3, 0),
                    textcoords="offset points", va="center", fontsize=7)
    ax.tick_params(axis="y", labelsize=7)
    ax.grid(axis="x", linestyle="--", alpha=0.4)
    ax.set_title(title, fontsize=10, fontweight="bold")
    ax.set_xlabel(value_col)
    fig.tight_layout()
    return fig


def fig_order_compare(fig, model_cmp: pd.DataFrame, n=15):
    fig.clear()
    if model_cmp is None or model_cmp.empty:
        return _empty(fig, "No proposals to compare.")
    d = model_cmp.assign(_t=lambda x: x[["Derivatives units", "XGBoost units"]].max(axis=1)).sort_values("_t", ascending=False).head(n).iloc[::-1]
    ax = fig.add_subplot(111)
    y = np.arange(len(d))
    ax.barh(y + 0.2, d["Derivatives units"], 0.4, color=ORANGE, label="Derivatives (4-week avg)")
    ax.barh(y - 0.2, d["XGBoost units"], 0.4, color=BLUE, label="XGBoost")
    ax.set_yticks(y)
    ax.set_yticklabels(d["Modelo"], fontsize=7)
    ax.legend(fontsize=8)
    ax.grid(axis="x", linestyle="--", alpha=0.4)
    ax.set_title("Units to order per model: derivatives vs XGBoost", fontsize=10, fontweight="bold")
    ax.set_xlabel("Units")
    fig.tight_layout()
    return fig


SCEN_COLORS = [GREY, BLUE, ORANGE, GREEN]


def fig_scenarios(fig, summary: pd.DataFrame):
    fig.clear()
    if summary is None or summary.empty:
        return _empty(fig)
    names = [s.replace("Accept XGBoost ", "XGBoost ").replace(" proposals", "\nproposals") for s in summary["Scenario"]]
    panels = [("Total net revenue (€)", "Total net revenue (€)"), ("Net margin (€)", "Net margin (€)"),
              ("Closing stock at cost (€)", "Closing stock at cost (€)"), ("Unmet demand (units)", "Lost sales (units)")]
    for i, (col, lab) in enumerate(panels):
        ax = fig.add_subplot(2, 2, i + 1)
        bars = ax.bar(range(len(names)), summary[col], color=SCEN_COLORS)
        _bar_labels(ax, bars)
        ax.set_xticks(range(len(names)))
        ax.set_xticklabels(names, fontsize=7)
        ax.yaxis.set_major_formatter(_eur)
        _style(ax, title=lab)
    fig.suptitle("What-if over the next weeks: no action vs accepting XGBoost proposals", fontsize=11, fontweight="bold")
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    return fig


def fig_scenario_cumulative(fig, weekly: pd.DataFrame):
    fig.clear()
    if weekly is None or weekly.empty:
        return _empty(fig)
    for i, col in enumerate(["Cumulative net revenue (€)", "Cumulative net margin (€)"]):
        ax = fig.add_subplot(1, 2, i + 1)
        for j, (name, g) in enumerate(weekly.groupby("Scenario", sort=False)):
            ax.plot(g["Week"], g[col], color=SCEN_COLORS[j % 4], linewidth=2, label=name)
        ax.yaxis.set_major_formatter(_eur)
        ax.set_xlabel("Week")
        _style(ax, title=col)
        if i == 0:
            ax.legend(fontsize=7)
    fig.tight_layout()
    return fig


# ======================================================================================================================
# Co-sold products
# ======================================================================================================================
def fig_basket_heatmap(fig, b: dict):
    fig.clear()
    if not b:
        return _empty(fig, "Not enough data for the co-sold products analysis.")
    order = list(b["order"])
    sim = b["similarity"].iloc[order, order]
    labels = np.asarray(b["labels"])[order]
    ax = fig.add_subplot(111)
    im = ax.imshow(sim.values, cmap="YlOrRd", vmin=0, vmax=1, aspect="auto")
    names = list(sim.index)
    step = 1 if len(names) <= 60 else 2
    ax.set_xticks(range(0, len(names), step))
    ax.set_xticklabels(names[::step], rotation=90, fontsize=6)
    ax.set_yticks(range(0, len(names), step))
    ax.set_yticklabels(names[::step], fontsize=6)
    # cluster boundaries
    edges = [i for i in range(1, len(labels)) if labels[i] != labels[i - 1]]
    for e in edges:
        ax.axhline(e - 0.5, color="black", linewidth=1)
        ax.axvline(e - 0.5, color="black", linewidth=1)
    fig.colorbar(im, ax=ax, fraction=0.03, pad=0.01, label="Similarity (days sold together / sqrt(days A x days B))")
    ax.set_title(f"Products sold on the same days - {b['k']} clusters (black lines)", fontsize=10, fontweight="bold")
    fig.tight_layout()
    return fig


def fig_basket_clusters(fig, b: dict):
    fig.clear()
    if not b:
        return _empty(fig, "Not enough data for the co-sold products analysis.")
    info = b["info"]
    ax = fig.add_subplot(121)
    cl = b["clusters"]
    bars = ax.bar(cl["Cluster"].astype(str), cl["Units"], color=PALETTE[:len(cl)])
    _bar_labels(ax, bars)
    for r, bar in zip(cl.itertuples(), bars):
        ax.annotate(f"{r.Products} products", (bar.get_x() + bar.get_width() / 2, 0), xytext=(0, 4), textcoords="offset points",
                    ha="center", fontsize=7, color="white")
    _style(ax, "Units sold", "Units per cluster")
    ax.set_xlabel("Cluster")
    ax2 = fig.add_subplot(122)
    drops = info.assign(year=info["Drop"].astype(str).str.extract(r"(\d{4})")[0]).groupby(["cluster", "year"]).size().unstack(fill_value=0)
    bottom = np.zeros(len(drops))
    for j, col in enumerate(drops.columns):
        ax2.bar(drops.index.astype(str), drops[col], bottom=bottom, color=PALETTE[j], label=str(col))
        bottom += drops[col].to_numpy()
    ax2.legend(title="Drop year", fontsize=8)
    _style(ax2, "Products", "Which collection is in each cluster")
    ax2.set_xlabel("Cluster")
    fig.tight_layout()
    return fig


def fig_dendrogram(fig, b: dict):
    from scipy.cluster.hierarchy import dendrogram
    fig.clear()
    if not b:
        return _empty(fig, "Not enough data for the co-sold products analysis.")
    ax = fig.add_subplot(111)
    dendrogram(b["linkage"], labels=b["items"], leaf_rotation=90, leaf_font_size=6, ax=ax, color_threshold=0, above_threshold_color=BLUE)
    ax.set_title("Hierarchical clustering of products sold on the same days (Ward)", fontsize=10, fontweight="bold")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    return fig


# ======================================================================================================================
# XGBoost (export only - the dashboard has its own interactive panels)
# ======================================================================================================================
def fig_shap_global(fig, importance: pd.DataFrame, title: str, top=15):
    fig.clear()
    if importance is None or importance.empty:
        return _empty(fig)
    t = importance.head(top).iloc[::-1]
    ax = fig.add_subplot(111)
    colors = [ORANGE if any(k in f for k in ("cluster", "cosale", "partner")) else BLUE for f in t["feature"]]
    ax.barh(t["feature"], t["mean_abs_shap"], color=colors)
    ax.tick_params(axis="y", labelsize=8)
    ax.grid(axis="x", linestyle="--", alpha=0.4)
    ax.set_xlabel("Mean |SHAP| (units)  -  orange = co-sold product features")
    ax.set_title(title, fontsize=10, fontweight="bold")
    fig.tight_layout()
    return fig


def fig_backtest(fig, metrics: pd.DataFrame, weekly: pd.DataFrame):
    fig.clear()
    if metrics is None or metrics.empty:
        return _empty(fig, "Not enough history for a back-test.")
    ax1 = fig.add_subplot(121)
    labels = [f"{r.Level}\n{r.Horizon}" for r in metrics.itertuples()]
    x = np.arange(len(labels))
    b1 = ax1.bar(x - 0.19, metrics["WAPE % (XGBoost)"], 0.38, color=BLUE, label="XGBoost")
    b2 = ax1.bar(x + 0.19, metrics["WAPE % (Derivatives)"], 0.38, color=ORANGE, label="Derivatives")
    _bar_labels(ax1, b1)
    _bar_labels(ax1, b2)
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontsize=7)
    ax1.legend(fontsize=8)
    _style(ax1, "WAPE % (lower is better)", "Error by level and horizon")
    ax2 = fig.add_subplot(122)
    if weekly is not None and len(weekly):
        sub = weekly[weekly["Horizon"] == weekly["Horizon"].iloc[0]].sort_values("target_week")
        ax2.plot(sub["target_week"], sub["actual_units"], "-o", color=DARK, label="Actual")
        ax2.plot(sub["target_week"], sub["xgboost_units"], ":o", color=BLUE, label="XGBoost")
        ax2.plot(sub["target_week"], sub["derivative_units"], ":o", color=ORANGE, label="Derivatives")
        ax2.legend(fontsize=8)
        ax2.set_title(f"Total units per week, predicted {sub['Horizon'].iloc[0].lower()}", fontsize=10, fontweight="bold")
        ax2.xaxis.set_major_formatter(mdates.DateFormatter("%d-%m"))
        ax2.grid(True, linestyle="--", alpha=0.4)
    fig.tight_layout()
    return fig


def fig_forecast_lines(fig, results: dict, level: str, items: list, history_weeks=12):
    """XGBoost vs derivative forecast of the selected SKUs/Productos (same look as the XGBoost Forecast tab)."""
    from model import config as MC
    from model import views as MV
    fig.clear()
    if not items:
        return _empty(fig)
    meta = results["meta"]
    hz, origin = meta["horizons"], meta["forecast_week_start"]
    ax = fig.add_subplot(111)
    handles = []
    for i, item in enumerate(items):
        color = PALETTE[i % len(PALETTE)]
        hist = MV.history_series(results, level, [item], weeks=history_weeks)
        fc = MV.selected_forecast(results, level, [item])
        dates = [origin] + [meta["target_weeks"][h] for h in hz]
        xgb_vals = [float(hist["units"].iloc[-1])] + [fc[MC.horizon_label(h)][0] for h in hz]
        der_vals = [fc[MC.horizon_label(h)][1] for h in hz]
        ax.plot(hist["week_start"], hist["units"], "-o", ms=4, lw=2, color=color)
        ax.plot(dates, xgb_vals, ":o", ms=5, lw=2, color=color)
        ax.plot(dates[1:], der_vals, linestyle="none", marker="x", ms=8, mew=2, color=color)
        handles.append(mlines.Line2D([], [], color=color, lw=2, marker="o", ms=4, label=str(item)))
    ax.axvline(origin, color="#555555", linestyle="--", linewidth=1, alpha=0.7)
    ax.set_title("XGBoost vs derivative forecast: units sold per week", fontsize=10, fontweight="bold")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d-%m-%Y"))
    ax.grid(True, linestyle="--", alpha=0.4)
    style = [mlines.Line2D([], [], color="#555555", ls="-", lw=2, label="Actual (solid)"),
             mlines.Line2D([], [], color="#555555", ls=":", lw=2, marker="o", ms=5, label="XGBoost (dotted)"),
             mlines.Line2D([], [], color="#555555", ls="none", marker="x", ms=8, mew=2, label="Derivatives (x)")]
    ax.legend(handles=handles + style, bbox_to_anchor=(1.02, 1), loc="upper left", fontsize=8, borderaxespad=0.)
    fig.autofmt_xdate(rotation=20)
    fig.tight_layout(rect=[0, 0, 0.82, 1])
    return fig
