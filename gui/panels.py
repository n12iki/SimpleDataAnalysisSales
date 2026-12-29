"""Dashboard panels. Every panel can report its current selection (get_selection) so the export button writes exactly what is on screen."""
from __future__ import annotations

import json
import os
import tkinter as tk
from tkinter import ttk

import numpy as np
import pandas as pd
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

import settings as S
from analysis import takeaways as TK
from analysis.stock_views import MARKET_TOTAL
from gui.widgets import DataFrameTable, ProductMultiSelectDropdown
from reporting import bundles as B
from reporting import charts as CH

BOLD = ("Segoe UI", 9, "bold")


# ======================================================================================================================
# building blocks
# ======================================================================================================================
class ChartCanvas(ttk.Frame):
    """A matplotlib Figure inside Tk. draw(fn) calls fn(fig) - the same functions the export uses."""

    def __init__(self, parent, figsize=(10, 4.8)):
        super().__init__(parent)
        self.fig = Figure(figsize=figsize, dpi=100)
        self.canvas = FigureCanvasTkAgg(self.fig, master=self)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

    def draw(self, fn):
        try:
            fn(self.fig)
        except Exception as exc:                     # a chart problem must never freeze the dashboard
            self.fig.clear()
            self.fig.text(0.5, 0.5, f"Could not draw this chart:\n{type(exc).__name__}: {exc}", ha="center", va="center", color="#a00000")
        self.canvas.draw_idle()


class TakeawayBox(ttk.LabelFrame):
    """'What to decide' box shown at the top of a tab (B10)."""

    def __init__(self, parent):
        super().__init__(parent, text=" What to decide ", padding=(8, 4))
        self.var = tk.StringVar()
        ttk.Label(self, textvariable=self.var, justify="left", wraplength=1180, foreground="#1f3a5f").pack(anchor="w")

    def set_lines(self, lines):
        self.var.set("\n".join("• " + l for l in lines if l))


class TabFrame(ttk.Frame):
    """Base of every tab: takeaway box on top, an export bar, then the content."""
    tab_name = ""

    def __init__(self, parent, dash):
        super().__init__(parent)
        self.dash = dash
        self.results = dash.results
        top = ttk.Frame(self, padding=(8, 6, 8, 0))
        top.pack(fill="x")
        self.takeaway = TakeawayBox(top)
        self.takeaway.pack(side="left", fill="x", expand=True)
        bar = ttk.Frame(top, padding=(10, 0, 0, 0))
        bar.pack(side="right", anchor="n")
        self.export_btn = ttk.Button(bar, text="Export this tab", command=self.export)
        self.export_btn.pack(anchor="e")
        ttk.Label(bar, text="selected view + every other\noption, tables + PNG charts", foreground="#666666", justify="right",
                  font=("Segoe UI", 8)).pack(anchor="e")
        self.body = ttk.Frame(self)
        self.body.pack(fill="both", expand=True)

    def get_selection(self):
        return None

    def update_takeaway(self):
        pass

    def export(self):
        self.dash.export_tab(self.tab_name, self.get_selection())


class TableChartView(ttk.Frame):
    """Table (top) + chart (bottom). tables: {name: DataFrame}; charts: {name: fn(fig)}. Both can have a selector."""

    def __init__(self, parent, tables: dict | None = None, charts: dict | None = None, table_rows: int = 7, figsize=(10, 4.6),
                 detail: bool = False):
        super().__init__(parent)
        self.detail = None
        self.tables, self.charts = tables or {}, charts or {}
        bar = ttk.Frame(self, padding=(6, 4))
        bar.pack(fill="x")
        self.t_var, self.c_var = tk.StringVar(), tk.StringVar()
        if len(self.tables) > 1:
            ttk.Label(bar, text="Table:", font=BOLD).pack(side="left", padx=(0, 4))
            cb = ttk.Combobox(bar, textvariable=self.t_var, values=list(self.tables), state="readonly", width=34)
            cb.pack(side="left")
            cb.bind("<<ComboboxSelected>>", lambda e: self._show_table())
        if self.tables:
            self.t_var.set(next(iter(self.tables)))
        if len(self.charts) > 1:
            ttk.Label(bar, text="   Chart:", font=BOLD).pack(side="left", padx=(12, 4))
            cc = ttk.Combobox(bar, textvariable=self.c_var, values=list(self.charts), state="readonly", width=34)
            cc.pack(side="left")
            cc.bind("<<ComboboxSelected>>", lambda e: self._show_chart())
        if self.charts:
            self.c_var.set(next(iter(self.charts)))
        pw = ttk.PanedWindow(self, orient="vertical")
        pw.pack(fill="both", expand=True)
        self.table = DataFrameTable(pw)
        self.table.tree.configure(height=table_rows)
        pw.add(self.table, weight=1)
        if detail:
            self.detail = tk.Text(pw, height=7, wrap="word", background="#fbfbf2", relief="solid", borderwidth=1, font=("Segoe UI", 9))
            self.detail.insert("1.0", "Click a row to read its full text here.")
            self.detail.configure(state="disabled")
            pw.add(self.detail, weight=1)
            self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._show_detail())
        if self.charts:
            self.chart = ChartCanvas(pw, figsize)
            pw.add(self.chart, weight=3)
        self._show_table()
        self._show_chart()

    def _show_detail(self):
        row = self.table.selected_row()
        if row is None or self.detail is None:
            return
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        for k, v in row.items():
            if str(v) not in ("", "nan", "None"):
                self.detail.insert("end", f"{k}: ", ("k",))
                self.detail.insert("end", f"{v}\n")
        self.detail.tag_configure("k", font=("Segoe UI", 9, "bold"))
        self.detail.configure(state="disabled")

    def _show_table(self):
        if self.tables:
            self.table.load_dataframe(self.tables.get(self.t_var.get()), max_rows=1500)

    def _show_chart(self):
        if self.charts:
            self.chart.draw(self.charts[self.c_var.get()])


# ======================================================================================================================
# 00 data quality, 01 weekly, 02 distribution
# ======================================================================================================================
class QualityTab(TabFrame):
    tab_name = B.TAB_QUALITY

    def __init__(self, parent, dash):
        super().__init__(parent, dash)
        rep = self.results["report"]
        tables = {"Summary of fixes": rep.to_frame()}
        rows = rep.meta.get("rows", {})
        if rows:
            tables["Row counts"] = pd.DataFrame([(k, a, b) for k, (a, b) in rows.items()], columns=["Sheet", "Rows in", "Rows used"])
        for code, df in rep.details.items():
            tables[f"{code}: affected rows"] = df
        TableChartView(self.body, tables=tables, table_rows=12, detail=True).pack(fill="both", expand=True)
        ttk.Label(self.body, text="The original workbook is never modified: the fixes are applied in memory on every run and listed here. "
                                  "'Export this tab' saves this report (and every affected-row sheet) to Excel.",
                  foreground="#555555", padding=(10, 2)).pack(anchor="w")
        self.takeaway.set_lines(TK.quality(self.results))


class WeeklyTab(TabFrame):
    tab_name = B.TAB_WEEKLY

    def __init__(self, parent, dash):
        super().__init__(parent, dash)
        nb = ttk.Notebook(self.body)
        nb.pack(fill="both", expand=True, padx=8, pady=6)
        wc = self.results["week_comparison"]
        for key, label in (("with_special_sales", "With special sales"), ("without_special_sales", "Without special sales")):
            d = wc[key]
            f = ttk.Frame(nb)
            nb.add(f, text=label)
            tables = {"Periods: current vs previous vs last year (growth + inflation adjusted)": d["table"],
                      "Growth factors used": d["growth"], "Weekly series (nominal and real)": d["series"]}
            charts = {"Periods (euros of the day)": lambda fig, d=d, l=label: CH.fig_periods(fig, d["table"], f"{l}: current week vs other periods"),
                      f"Periods (constant euros of {d['base_month']:%b %Y})": lambda fig, d=d, l=label: CH.fig_periods(
                          fig, d["table"], f"{l}: same periods in constant euros", real=True),
                      "Growth factors": lambda fig, d=d: CH.fig_growth_factors(fig, d["growth"]),
                      "Weekly revenue: nominal vs inflation-adjusted": lambda fig, d=d: CH.fig_real_vs_nominal(fig, d["series"], d["base_month"])}
            TableChartView(f, tables, charts, table_rows=6).pack(fill="both", expand=True)
        sv = self.results["sales_vs_non"]
        f = ttk.Frame(nb)
        nb.add(f, text="Sales vs Non-sales")
        tables = {"Current week": sv["current"], "Previous week": sv["previous"], "Last year same week": sv["last_year"],
                  "Whole period": sv["period_total"], "By market (current week)": sv["by_market"],
                  "By category (current week)": sv["by_category"]}
        charts = {"Current week": lambda fig: CH.fig_sales_vs_non(fig, sv["current"], "Current week: non-sales vs sales (influencers excluded)"),
                  "Whole period": lambda fig: CH.fig_sales_vs_non(fig, sv["period_total"], "Whole period: non-sales vs sales"),
                  "Weekly trend": lambda fig: CH.fig_sales_vs_non_weekly(fig, sv["weekly"]),
                  "By market": lambda fig: CH.fig_sales_vs_non_by(fig, sv["by_market"], "Mercado", "Units by market"),
                  "By category": lambda fig: CH.fig_sales_vs_non_by(fig, sv["by_category"], "Categoría", "Units by category")}
        TableChartView(f, tables, charts, table_rows=10).pack(fill="both", expand=True)
        ttk.Label(self.body, text="Last Year x Growth = last year's same week x (this period / same period last year) | 'real' = constant euros of the "
                                  "target month (euro-area HICP) | Sales = special price + WELCOME10, influencers excluded everywhere.",
                  foreground="#555555", padding=(10, 0)).pack(anchor="w")
        self.takeaway.set_lines(TK.weekly(self.results) + TK.sales_vs_non(self.results))


class DistributionTab(TabFrame):
    tab_name = B.TAB_DIST

    def __init__(self, parent, dash):
        super().__init__(parent, dash)
        d = self.results["distribution"]
        tables = {"By price bucket": d["by_price_bucket"], "By market": d["by_market"], "By section": d["by_section"], "By category": d["by_category"]}
        charts = {"Price buckets": lambda fig: CH.fig_price_buckets(fig, d["by_price_bucket"]),
                  "By market": lambda fig: CH.fig_dist_bars(fig, d["by_market"], "Mercado", "Current week by market"),
                  "By section": lambda fig: CH.fig_dist_bars(fig, d["by_section"], "Sección", "Current week by section"),
                  "By category": lambda fig: CH.fig_dist_bars(fig, d["by_category"], "Categoría", "Current week by category")}
        TableChartView(self.body, tables, charts, table_rows=8).pack(fill="both", expand=True, padx=8, pady=6)
        self.takeaway.set_lines(TK.distribution(self.results))


# ======================================================================================================================
# 03-06 stock tabs
# ======================================================================================================================
class StockTab(TabFrame):
    """Best / worst models and excess. Controls: view, prediction mode, market, horizon, products."""

    def __init__(self, parent, dash, kind: str):
        self.kind = kind
        self.tab_name = {"best": B.TAB_BEST, "worst": B.TAB_WORST, "excess": B.TAB_EXCESS}[kind]
        super().__init__(parent, dash)
        self.v = B.views_of(self.results)
        self.view = tk.StringVar(value="table")
        self.mode = tk.StringVar(value="with_incoming")
        self.market = tk.StringVar(value=MARKET_TOTAL)
        self.rank = tk.StringVar(value="weeks_of_cover")
        self.match_col = "Modelo"

        c = ttk.Frame(self.body, padding=(8, 4))
        c.pack(fill="x")
        ttk.Label(c, text="View:", font=BOLD).pack(side="left", padx=(0, 4))
        for t, val in (("Table", "table"), ("Line plot", "plot")):
            ttk.Radiobutton(c, text=t, variable=self.view, value=val, command=self._switch).pack(side="left", padx=2)
        ttk.Separator(c, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Label(c, text="Prediction:", font=BOLD).pack(side="left", padx=(0, 4))
        for t, val in (("With reorder plan", "with_incoming"), ("Without", "without_incoming")):
            ttk.Radiobutton(c, text=t, variable=self.mode, value=val, command=self._on_control).pack(side="left", padx=2)
        ttk.Separator(c, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Label(c, text="Market:", font=BOLD).pack(side="left", padx=(0, 4))
        cb = ttk.Combobox(c, textvariable=self.market, values=self.v.markets, width=7, state="readonly")
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda e: self._on_control())
        if kind == "worst":
            ttk.Separator(c, orient="vertical").pack(side="left", fill="y", padx=8)
            ttk.Label(c, text="Rank worst by:", font=BOLD).pack(side="left", padx=(0, 4))
            for t, val in (("Weeks of cover", "weeks_of_cover"), ("Weekly sell-through", "sell_through")):
                ttk.Radiobutton(c, text=t, variable=self.rank, value=val, command=self._on_control).pack(side="left", padx=2)
        ttk.Separator(c, orient="vertical").pack(side="left", fill="y", padx=8)
        self.dropdown = ProductMultiSelectDropdown(c, [], self._refresh)
        self.dropdown.pack(side="left")
        self.dropdown.menubutton.config(text="Items")

        self.content = ttk.Frame(self.body)
        self.content.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.table = DataFrameTable(self.content)
        self.chart = ChartCanvas(self.content, (9.5, 4.8))
        self._on_control()

    # ---- data -----------------------------------------------------------------------------------------------
    def _table(self) -> pd.DataFrame:
        m, mode = self.market.get(), self.mode.get()
        if self.kind in ("best", "worst"):
            p = self.v.model_perf(m, rank_worst_by=self.rank.get())
            return p["top_10_best" if self.kind == "best" else "top_10_worst"]
        return self.v.excess(m, mode)

    def _items_all(self, df) -> list[str]:
        return df[self.match_col].astype(str).tolist() if self.match_col in df else []

    def _on_control(self):
        df = self._table()
        self.dropdown.set_products(self._items_all(df))
        self._refresh()

    def _switch(self):
        self.table.pack_forget()
        self.chart.pack_forget()
        (self.table if self.view.get() == "table" else self.chart).pack(fill="both", expand=True)
        self._refresh()

    def _selected_items(self):
        return self.dropdown.get_selected()

    def _refresh(self):
        df = self._table()
        sel = set(self._selected_items())
        shown = df[df[self.match_col].astype(str).isin(sel)] if self.match_col in df else df
        if self.view.get() == "table":
            self.table.pack(fill="both", expand=True)
            self.table.load_dataframe(shown, max_rows=1500)
        else:
            m, mode = self.market.get(), self.mode.get()
            sec = B.stock_section(self.results, self.tab_name, self.kind, m, mode, None,
                                  items=sorted(sel) if sel else ["__none__"], rank_worst_by=self.rank.get())
            self.chart.pack(fill="both", expand=True)
            self.chart.draw(sec.figures["stock_trajectory"].draw)
        self.update_takeaway()

    def update_takeaway(self):
        m, mode = self.market.get(), self.mode.get()
        fn = {"best": lambda: TK.best_worst(self.results, m)[:1], "worst": lambda: TK.best_worst(self.results, m)[1:],
              "excess": lambda: TK.excess(self.results, m, mode)}[self.kind]
        self.takeaway.set_lines(fn())

    def get_selection(self):
        df = self._table()
        sel = self._selected_items()
        items = None if len(sel) == len(self._items_all(df)) else sel
        return {"market": self.market.get(), "mode": self.mode.get(), "items": items,
                "rank_worst_by": self.rank.get()}


class RunningLowTab(TabFrame):
    """Stock-outs inside the next 4 (or 8) weeks: will run out / already out of stock / keep watch (order incoming)."""
    tab_name = B.TAB_LOW

    def __init__(self, parent, dash):
        super().__init__(parent, dash)
        self.v = B.views_of(self.results)
        self.bases = self.v.stockout_bases()
        self.market = tk.StringVar(value=MARKET_TOTAL)
        self.basis = tk.StringVar(value=self.bases[0] if self.bases else "")
        self.horizon = tk.IntVar(value=S.STOCKOUT_WEEKS_SHORT)
        if not self.bases:
            ttk.Label(self.body, text="The stock-out analysis needs the replenishment data: " + "; ".join(self.results["errors"]),
                      foreground="#a00000", padding=20).pack()
            return
        c = ttk.Frame(self.body, padding=(8, 4))
        c.pack(fill="x")
        ttk.Label(c, text="Window:", font=BOLD).pack(side="left", padx=(0, 4))
        for w in (S.STOCKOUT_WEEKS_SHORT, S.STOCKOUT_WEEKS_LONG):
            ttk.Radiobutton(c, text=f"next {w} weeks", variable=self.horizon, value=w, command=self._render).pack(side="left", padx=2)
        ttk.Separator(c, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Label(c, text="Demand:", font=BOLD).pack(side="left", padx=(0, 4))
        for b in self.bases:
            ttk.Radiobutton(c, text=B.BASIS_LABEL[b], variable=self.basis, value=b, command=self._render).pack(side="left", padx=2)
        ttk.Separator(c, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Label(c, text="Market:", font=BOLD).pack(side="left", padx=(0, 4))
        cb = ttk.Combobox(c, textvariable=self.market, values=self.v.markets, width=7, state="readonly")
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda e: self._render())
        self.holder = ttk.Frame(self.body)
        self.holder.pack(fill="both", expand=True, padx=8, pady=(0, 6))
        self._render()

    def _render(self):
        for w in self.holder.winfo_children():
            w.destroy()
        h, m = self.horizon.get(), self.market.get()
        o = self.v.stockout(m, self.basis.get(), h)
        if not o:
            return
        run, outn, watch = o["run_sku"], o["out_sku"], o["watch_sku"]
        names = dict(zip(self.results["clean"]["prod"]["SKU"], self.results["clean"]["prod"]["Modelo"]))
        lab = {k: f"{k}  {names.get(k, '')}" for k in list(run["SKU"]) + list(watch["SKU"])}
        tw, tn, cur = o["traj_with_orders"], o["traj_without_orders"], self.results["weeks"]["current_end"]
        ttl = f"{m} | {B.BASIS_LABEL[o['basis']]}"
        nb = ttk.Notebook(self.holder)
        nb.pack(fill="both", expand=True)
        pages = [
            (f"Will run out ({len(run)})", {"Models (most urgent first)": o["run_model"], "SKUs (most urgent first)": run},
             {"Timeline: days until stock-out": lambda fig: CH.fig_stockout_timeline(fig, run, h, f"WILL RUN OUT within {h} weeks | {ttl}"),
              "Projected stock": lambda fig: CH.fig_stockout_trajectory(fig, tw, tn, run["SKU"].tolist(), cur, h, f"Will run out - projected stock | {ttl}", lab)}),
            (f"Already out of stock ({len(outn)})", {"Models (most revenue at risk first)": o["out_model"], "SKUs (most revenue at risk first)": outn},
             {"Revenue at risk": lambda fig: CH.fig_out_now(fig, outn, f"ALREADY OUT, no order in the next {h} weeks | {ttl}")}),
            (f"Keep watch - order incoming ({len(watch)})", {"Models": o["watch_model"], "SKUs": watch},
             {"Projected stock (solid = with orders, dotted = without)": lambda fig: CH.fig_stockout_trajectory(
                 fig, tw, tn, watch["SKU"].tolist(), cur, h, f"Keep watch - projected stock | {ttl}", lab)}),
        ]
        for title, tables, charts in pages:
            f = ttk.Frame(nb)
            nb.add(f, text=title)
            TableChartView(f, tables, charts, table_rows=8, figsize=(10, 4.4)).pack(fill="both", expand=True)
        ttk.Label(self.holder, foreground="#555555", wraplength=1250, justify="left",
                  text="WILL RUN OUT = has stock now, runs out inside the window and no order lands in it (ordered by date). ALREADY OUT = stock is 0 now and nothing lands "
                       "in the window. KEEP WATCH = projected to run out but an order lands inside the window; 'Runs out BEFORE the order lands' is the risky case. "
                       f"A new order takes {S.LEAD_TIME_WEEKS} weeks, so it cannot fix a stock-out inside {h} weeks.").pack(anchor="w", pady=(4, 0))
        self.update_takeaway()

    def update_takeaway(self):
        self.takeaway.set_lines(TK.running_low(self.results, self.market.get(), self.basis.get(), self.horizon.get()))

    def get_selection(self):
        return {"market": self.market.get(), "basis": self.basis.get(), "horizon": self.horizon.get()}


# ======================================================================================================================
# 07 proposals (editable)
# ======================================================================================================================
class EditableOrderTable(ttk.Frame):
    """Orders grouped by model with sizes. Double-click Adjusted / Approved / Comment of a SKU to edit (a model row approves all its sizes)."""
    COLS = ["Stock", "Pending (PO)", "Weekly demand", "Proposed units", "Adjusted units", "Approved", "Comment", "Order cost (€)"]
    EDIT = {"Adjusted units", "Approved", "Comment"}

    def __init__(self, parent, sku_df: pd.DataFrame, method: str, on_edit):
        super().__init__(parent)
        self.method, self.on_edit = method, on_edit
        self.df = sku_df.copy()
        self.state: dict[str, dict] = {r["SKU"]: {"Adjusted units": int(r["Proposed units"]), "Approved": False, "Comment": ""}
                                       for _, r in self.df.iterrows()}
        bar = ttk.Frame(self, padding=(6, 4))
        bar.pack(fill="x")
        self.only_orders = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text="Only SKUs with a proposal", variable=self.only_orders, command=self.rebuild).pack(side="left")
        ttk.Button(bar, text="Approve all", command=lambda: self.approve_all(True)).pack(side="left", padx=8)
        ttk.Button(bar, text="Clear approvals", command=lambda: self.approve_all(False)).pack(side="left")
        ttk.Button(bar, text="Reset adjustments", command=self.reset).pack(side="left", padx=8)
        self.total_var = tk.StringVar()
        ttk.Label(bar, textvariable=self.total_var, foreground="#1f3a5f", font=BOLD).pack(side="right")
        self.tree = ttk.Treeview(self, columns=self.COLS, show="tree headings", selectmode="browse")
        vsb = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.tree.heading("#0", text="Model (sizes) / SKU")
        self.tree.column("#0", width=400)
        for c in self.COLS:
            self.tree.heading(c, text=c + (" ✎" if c in self.EDIT else ""))
            self.tree.column(c, width=230 if c == "Comment" else 105, anchor="center" if c != "Comment" else "w")
        self.tree.tag_configure("model", background="#eef3f9", font=("Segoe UI", 9, "bold"))
        self.tree.tag_configure("approved", foreground="#2a7a3b")
        self.tree.bind("<Double-1>", self._on_double)
        self.rebuild()

    # ---- build ----------------------------------------------------------------------------------------------
    def _fmt(self, sku_row, st):
        return [f"{sku_row['Stock']:.0f}", f"{sku_row['Pending (PO)']:.0f}", f"{sku_row['Weekly demand']:.2f}", f"{sku_row['Proposed units']:.0f}",
                f"{st['Adjusted units']:.0f}", "✔" if st["Approved"] else "", st["Comment"], f"{st['Adjusted units'] * sku_row['Unit cost (€)']:,.2f}"]

    def rebuild(self):
        self.tree.delete(*self.tree.get_children())
        d = self.df[self.df["Proposed units"] > 0] if self.only_orders.get() else self.df
        order = d.groupby("Modelo")["Proposed units"].sum().sort_values(ascending=False).index
        for model in order:
            g = d[d["Modelo"] == model]
            parent = self.tree.insert("", "end", iid=f"M::{model}", text=model, open=False, tags=("model",))
            for _, r in g.iterrows():
                self.tree.insert(parent, "end", iid=f"S::{r['SKU']}", text=f"   {r['SKU']}  (size {r['Talla']})",
                                 values=self._fmt(r, self.state[r["SKU"]]))
            self._refresh_model(model)
        self._totals()

    def _refresh_model(self, model):
        iid = f"M::{model}"
        if not self.tree.exists(iid):
            return
        rows = self.df[(self.df["Modelo"] == model) & self.df["SKU"].map(lambda s: self.tree.exists(f"S::{s}"))]
        sizes = "  ".join(f"{r['Talla']}:{self.state[r['SKU']]['Adjusted units']}" for _, r in rows.iterrows() if self.state[r["SKU"]]["Adjusted units"])
        appr = sum(self.state[s]["Approved"] for s in rows["SKU"])
        self.tree.item(iid, text=f"{model}   [{sizes}]",
                       values=[f"{rows['Stock'].sum():.0f}", f"{rows['Pending (PO)'].sum():.0f}", f"{rows['Weekly demand'].sum():.2f}",
                               f"{rows['Proposed units'].sum():.0f}", f"{sum(self.state[s]['Adjusted units'] for s in rows['SKU']):.0f}",
                               f"{appr}/{len(rows)}" if appr else "", "",
                               f"{sum(self.state[r['SKU']]['Adjusted units'] * r['Unit cost (€)'] for _, r in rows.iterrows()):,.2f}"])

    def _totals(self):
        u = sum(s["Adjusted units"] for s in self.state.values())
        a = sum(s["Adjusted units"] for s in self.state.values() if s["Approved"])
        cost = float((self.df["SKU"].map(lambda k: self.state[k]["Adjusted units"]) * self.df["Unit cost (€)"]).sum())
        self.total_var.set(f"Adjusted: {u:,.0f} units / {cost:,.0f} €    |    Approved: {a:,.0f} units")

    # ---- editing --------------------------------------------------------------------------------------------
    def _on_double(self, event):
        iid = self.tree.identify_row(event.y)
        col = self.tree.identify_column(event.x)
        if not iid or col == "#0":
            return
        name = self.COLS[int(col[1:]) - 1]
        if name not in self.EDIT:
            return
        if iid.startswith("M::"):
            if name == "Approved":
                model = iid[3:]
                skus = [s for s in self.df[self.df["Modelo"] == model]["SKU"] if self.tree.exists(f"S::{s}")]
                new = not all(self.state[s]["Approved"] for s in skus)
                for s in skus:
                    self.state[s]["Approved"] = new
                    self._update_sku(s)
                self._after_edit(model)
            return
        sku = iid[3:]
        if name == "Approved":
            self.state[sku]["Approved"] = not self.state[sku]["Approved"]
            self._update_sku(sku)
            self._after_edit(self._model_of(sku))
            return
        x, y, w, h = self.tree.bbox(iid, col)
        entry = ttk.Entry(self.tree)
        entry.place(x=x, y=y, width=max(w, 80), height=h)
        entry.insert(0, str(self.state[sku][name]))
        entry.focus_set()
        entry.select_range(0, "end")

        def commit(_=None):
            val = entry.get().strip()
            entry.destroy()
            if name == "Adjusted units":
                try:
                    self.state[sku][name] = max(0, int(float(val)))
                except ValueError:
                    return
            else:
                self.state[sku][name] = val
            self._update_sku(sku)
            self._after_edit(self._model_of(sku))
        entry.bind("<Return>", commit)
        entry.bind("<FocusOut>", commit)
        entry.bind("<Escape>", lambda e: entry.destroy())

    def _model_of(self, sku):
        return self.df.loc[self.df["SKU"] == sku, "Modelo"].iloc[0]

    def _update_sku(self, sku):
        r = self.df[self.df["SKU"] == sku].iloc[0]
        if self.tree.exists(f"S::{sku}"):
            self.tree.item(f"S::{sku}", values=self._fmt(r, self.state[sku]), tags=("approved",) if self.state[sku]["Approved"] else ())

    def _after_edit(self, model):
        self._refresh_model(model)
        self._totals()
        self.on_edit()

    def approve_all(self, flag: bool):
        for s in self.df.loc[self.df["Proposed units"] > 0, "SKU"]:
            self.state[s]["Approved"] = flag
        self.rebuild()
        self.on_edit()

    def reset(self):
        for _, r in self.df.iterrows():
            self.state[r["SKU"]] = {"Adjusted units": int(r["Proposed units"]), "Approved": False, "Comment": ""}
        self.rebuild()
        self.on_edit()

    # ---- export / persistence ---------------------------------------------------------------------------------
    def edits(self) -> pd.DataFrame:
        rows = []
        for _, r in self.df.iterrows():
            s = self.state[r["SKU"]]
            if s["Adjusted units"] != int(r["Proposed units"]) or s["Approved"] or s["Comment"]:
                rows.append({"Method": self.method, "SKU": r["SKU"], "Adjusted units": s["Adjusted units"], "Approved": s["Approved"], "Comment": s["Comment"]})
        return pd.DataFrame(rows, columns=["Method", "SKU", "Adjusted units", "Approved", "Comment"])

    def load_edits(self, edits: pd.DataFrame):
        for _, e in edits[edits["Method"] == self.method].iterrows():
            if e["SKU"] in self.state:
                self.state[e["SKU"]] = {"Adjusted units": int(e["Adjusted units"]), "Approved": bool(e["Approved"]), "Comment": str(e["Comment"] or "")}
        self.rebuild()


class ProposalsTab(TabFrame):
    tab_name = B.TAB_PROPOSALS

    def __init__(self, parent, dash):
        super().__init__(parent, dash)
        rep = self.results.get("replenishment")
        self.editors: dict[str, EditableOrderTable] = {}
        if not rep:
            ttk.Label(self.body, text="Proposals could not be built: " + "; ".join(self.results["errors"]), foreground="#a00000", padding=20).pack()
            return
        nb = ttk.Notebook(self.body)
        nb.pack(fill="both", expand=True, padx=8, pady=6)
        for method, label in (("xgboost", "Order - XGBoost"), ("derivative", "Order - Derivatives")):
            if method in rep["order"]:
                f = ttk.Frame(nb)
                nb.add(f, text=label)
                ed = EditableOrderTable(f, rep["order"][method], method, self._save_edits)
                ed.pack(fill="both", expand=True)
                self.editors[method] = ed
        if "order_compare" in rep:
            c = rep["order_compare"]
            f = ttk.Frame(nb)
            nb.add(f, text="Order - comparison")
            TableChartView(f, {"Summary": c["summary"], "By model": c["model"], "By SKU": c["sku"]},
                           {"Units per model": lambda fig: CH.fig_order_compare(fig, c["model"])}, table_rows=9).pack(fill="both", expand=True)
        for method, label in (("xgboost", "Sale - XGBoost"), ("derivative", "Sale - Derivatives")):
            if method in rep["sale"]:
                s = rep["sale"][method]
                f = ttk.Frame(nb)
                nb.add(f, text=label)
                TableChartView(f, {"Models to put on sale": s["model"], "SKUs of those models": s["sku"]},
                               {"Excess units": lambda fig, m=s["model"], l=label: CH.fig_proposal_bars(fig, m, f"Excess units by model - {l}", "Excess units", color=CH.ORANGE)},
                               table_rows=10).pack(fill="both", expand=True)
        if "sale_compare" in rep:
            f = ttk.Frame(nb)
            nb.add(f, text="Sale - comparison")
            TableChartView(f, {"Comparison": rep["sale_compare"]}, table_rows=20).pack(fill="both", expand=True)
        self._autosave_path = os.path.join(S.EXPORT_DIR, "_autosave", f"proposal_edits_{self.results['weeks']['current_start']:%Y-%m-%d}.json")
        self._load_saved()
        self.takeaway.set_lines(TK.proposals(self.results))

    def edits(self) -> pd.DataFrame:
        parts = [e.edits() for e in self.editors.values()]
        return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()

    def _save_edits(self):
        try:
            os.makedirs(os.path.dirname(self._autosave_path), exist_ok=True)
            self.edits().to_json(self._autosave_path, orient="records", force_ascii=False)
        except OSError:
            pass

    def _load_saved(self):
        try:
            if os.path.exists(self._autosave_path):
                df = pd.read_json(self._autosave_path, orient="records")
                if len(df):
                    for ed in self.editors.values():
                        ed.load_edits(df)
        except Exception:
            pass

    def get_selection(self):
        return {"edits": self.edits()}


# ======================================================================================================================
# 08 scenarios, 09 co-sold, xgboost wrappers
# ======================================================================================================================
class ScenarioTab(TabFrame):
    tab_name = B.TAB_SCENARIO

    def __init__(self, parent, dash):
        super().__init__(parent, dash)
        rep = self.results.get("replenishment")
        if not rep or "scenario" not in rep:
            ttk.Label(self.body, text="The what-if needs the XGBoost forecast: " + str(self.results.get("xgb_error") or ""), padding=20).pack()
            return
        s = rep["scenario"]
        TableChartView(self.body, {"Summary (no action vs accepting proposals)": s["summary"], "Cumulative by week": s["weekly"],
                                   "By model": s["detail"], "Assumptions": s["assumptions"]},
                       {"Revenue, margin, stock, lost sales": lambda fig: CH.fig_scenarios(fig, s["summary"]),
                        "Cumulative revenue and margin": lambda fig: CH.fig_scenario_cumulative(fig, s["weekly"])},
                       table_rows=7, figsize=(10, 5.2)).pack(fill="both", expand=True, padx=8, pady=6)
        self.takeaway.set_lines(TK.scenarios(self.results))


class BasketTab(TabFrame):
    tab_name = B.TAB_BASKET

    def __init__(self, parent, dash):
        super().__init__(parent, dash)
        self.k_var = tk.StringVar(value=str(S.BASKET_DEFAULT_K or "auto"))
        self.basket = self.results.get("basket")
        c = ttk.Frame(self.body, padding=(8, 4))
        c.pack(fill="x")
        ttk.Label(c, text="Number of clusters:", font=BOLD).pack(side="left", padx=(0, 4))
        ttk.Combobox(c, textvariable=self.k_var, values=["auto"] + [str(i) for i in range(2, 9)], width=6, state="readonly").pack(side="left")
        ttk.Button(c, text="Recompute", command=self._recompute).pack(side="left", padx=8)
        self.holder = ttk.Frame(self.body)
        self.holder.pack(fill="both", expand=True, padx=8, pady=4)
        self._render()

    def _recompute(self):
        from analysis.basket import compute_basket_clusters
        k = None if self.k_var.get() == "auto" else int(self.k_var.get())
        self.basket = compute_basket_clusters(self.results["lines"], self.results["clean"]["prod"], k=k)
        self.results["basket"] = self.basket
        self._render()

    def _render(self):
        for w in self.holder.winfo_children():
            w.destroy()
        b = self.basket
        if not b:
            ttk.Label(self.holder, text="Not enough data for the co-sold products analysis.", padding=20).pack()
            return
        TableChartView(self.holder, {"Clusters": b["clusters"], "Members": b["info"], "Pairs (sold on the same days)": b["pairs"],
                                     "Cluster-count scores": b["k_scores"]},
                       {"Similarity heatmap": lambda fig: CH.fig_basket_heatmap(fig, b), "Clusters": lambda fig: CH.fig_basket_clusters(fig, b),
                        "Dendrogram": lambda fig: CH.fig_dendrogram(fig, b)}, table_rows=8, figsize=(10, 6.2)).pack(fill="both", expand=True)
        self.takeaway.set_lines(TK.basket(self.results))

    def get_selection(self):
        return {"k": None if self.k_var.get() == "auto" else int(self.k_var.get())}


class XGBTab(TabFrame):
    """Wraps one of the existing XGBoost panels (forecast / SHAP / comparison) and adds the takeaway + export bar."""

    def __init__(self, parent, dash, tab_name, panel_cls):
        self.tab_name = tab_name
        super().__init__(parent, dash)
        self.panel = None
        x = self.results.get("xgb")
        from gui.widgets import XGBoostUnavailablePanel
        if x is None:
            XGBoostUnavailablePanel(self.body, self.results.get("xgb_error") or "The XGBoost model did not run.").pack(fill="both", expand=True)
        else:
            try:
                self.panel = panel_cls(self.body, x)
                self.panel.pack(fill="both", expand=True)
            except Exception as exc:
                XGBoostUnavailablePanel(self.body, f"Could not build this tab: {type(exc).__name__}: {exc}").pack(fill="both", expand=True)
        self.takeaway.set_lines(TK.xgb(self.results))

    def get_selection(self):
        p = self.panel
        if p is not None and hasattr(p, "level") and hasattr(p, "picker"):
            return {"level": p.level.get(), "items": p.picker.get_selected()}
        return None
