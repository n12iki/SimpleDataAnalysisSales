"""Reusable Tk widgets and the three XGBoost panels (unchanged behaviour)."""
import tkinter as tk
from tkinter import ttk

import numpy as np
import pandas as pd

import matplotlib

import matplotlib.dates as mdates
import matplotlib.lines as mlines
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
import matplotlib.pyplot as plt

from model import config as MC
from model import views as MV



# ==============================================================================
# HELPER: DataFrame to ttk.Treeview Renderer
# ==============================================================================
class DataFrameTable(ttk.Frame):
    """Scrollable Treeview widget to display any pandas DataFrame cleanly."""

    def __init__(self, parent, df: pd.DataFrame = None, max_rows: int = 500):
        super().__init__(parent)
        self.df_shown = pd.DataFrame()
        self.tree = ttk.Treeview(self, show="headings")
        vsb = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)

        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")

        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        if df is not None:
            self.load_dataframe(df, max_rows=max_rows)

    def load_dataframe(self, df: pd.DataFrame, max_rows: int = 500):
        self.tree.delete(*self.tree.get_children())
        self.df_shown = pd.DataFrame()
        if df is None or df.empty:
            self.tree["columns"] = ("Info",)
            self.tree.heading("Info", text="Notice")
            self.tree.column("Info", width=300, anchor="center")
            self.tree.insert("", "end", values=("No data available for this selection.",))
            return

        display_df = df.head(max_rows).copy().reset_index(drop=True)
        self.df_shown = display_df
        cols = list(display_df.columns)
        self.tree["columns"] = cols

        def fmt(val):
            if val is None or (not isinstance(val, (list, tuple, np.ndarray)) and pd.isna(val)):
                return ""
            if isinstance(val, (pd.Timestamp, np.datetime64)):
                return pd.Timestamp(val).strftime("%d-%m-%Y")
            if isinstance(val, (bool, np.bool_)):
                return "yes" if val else ""
            if isinstance(val, (float, np.floating)):
                return f"{val:,.2f}"
            if isinstance(val, (int, np.integer)):
                return f"{val:,}" if abs(val) >= 10000 else str(val)
            return str(val)

        rows = [[fmt(v) for v in row] for row in display_df.itertuples(index=False, name=None)]
        sample = rows[:200]
        for i, col in enumerate(cols):
            longest = max([len(str(col))] + [len(r[i]) for r in sample])
            numeric = pd.api.types.is_numeric_dtype(display_df[col])
            self.tree.heading(col, text=str(col))
            self.tree.column(col, width=int(min(460, max(70, longest * 8.4 + 22))), anchor="e" if numeric else "w", stretch=False)
        for r in rows:
            self.tree.insert("", "end", values=r)

    def selected_row(self):
        sel = self.tree.selection()
        if not sel or self.df_shown.empty:
            return None
        idx = self.tree.index(sel[0])
        return self.df_shown.iloc[idx] if idx < len(self.df_shown) else None


# ==============================================================================
# HELPER: Multi-Select Dropdown Checklist Menu
# ==============================================================================
class ProductMultiSelectDropdown(ttk.Frame):
    """Menubutton with checkbuttons allowing users to select/deselect products."""

    def __init__(self, parent, products: list[str], on_change_callback):
        super().__init__(parent)
        self.products = sorted(list(set(str(p) for p in products if pd.notna(p))))
        self.on_change_callback = on_change_callback
        self.vars: dict[str, tk.BooleanVar] = {}

        self.menubutton = ttk.Menubutton(
            self, text=f"Items ({len(self.products)} selected)", direction="below"
        )
        self.menu = tk.Menu(self.menubutton, tearoff=False)
        self.menubutton["menu"] = self.menu
        self.menubutton.pack(side="left", padx=4)

        btn_all = ttk.Button(self, text="Select All", width=9, command=self.select_all)
        btn_all.pack(side="left", padx=2)

        btn_none = ttk.Button(self, text="Clear All", width=9, command=self.deselect_all)
        btn_none.pack(side="left", padx=2)

        self._build_menu()

    def _build_menu(self):
        self.menu.delete(0, "end")
        self.vars.clear()
        for prod in self.products:
            var = tk.BooleanVar(value=True)
            self.vars[prod] = var
            self.menu.add_checkbutton(
                label=prod,
                variable=var,
                onvalue=True,
                offvalue=False,
                command=self._handle_toggle,
            )
        self._update_label()

    def set_products(self, products: list[str]):
        self.products = sorted(list(set(str(p) for p in products if pd.notna(p))))
        self._build_menu()

    def _handle_toggle(self):
        self._update_label()
        if self.on_change_callback:
            self.on_change_callback()

    def _update_label(self):
        selected = self.get_selected()
        self.menubutton.config(text=f"Items ({len(selected)}/{len(self.products)} selected)")

    def select_all(self):
        for var in self.vars.values():
            var.set(True)
        self._handle_toggle()

    def deselect_all(self):
        for var in self.vars.values():
            var.set(False)
        self._handle_toggle()

    def get_selected(self) -> list[str]:
        return [prod for prod, var in self.vars.items() if var.get()]


# ==============================================================================
# HELPER: Switchable Table / Stock Prediction Line Plot View (Market-Aware)


class ItemPicker(ttk.Frame):
    """Search box + scrollable list used to pick SKUs / Productos (hundreds of items)."""

    def __init__(self, parent, on_change, selectmode: str = "extended", height: int = 14, width: int = 30):
        super().__init__(parent)
        self.on_change = on_change
        self._all: list[str] = []
        self._shown: list[str] = []
        self._selected: list[str] = []
        self._loading = False

        self.title_var = tk.StringVar(value="Select items")
        ttk.Label(self, textvariable=self.title_var, font=("Segoe UI", 9, "bold")).pack(anchor="w")
        self.search_var = tk.StringVar()
        entry = ttk.Entry(self, textvariable=self.search_var)
        entry.pack(fill="x", pady=(2, 4))
        self.search_var.trace_add("write", lambda *_: self._apply_filter())

        box = ttk.Frame(self)
        box.pack(fill="both", expand=True)
        self.listbox = tk.Listbox(box, selectmode=selectmode, exportselection=False, height=height, width=width)
        sb = ttk.Scrollbar(box, orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=sb.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.listbox.bind("<<ListboxSelect>>", lambda e: self._on_select())

        self.count_var = tk.StringVar(value="")
        row = ttk.Frame(self)
        row.pack(fill="x", pady=(4, 0))
        ttk.Button(row, text="Clear selection", command=self.clear).pack(side="left")
        ttk.Label(row, textvariable=self.count_var, foreground="#555555").pack(side="left", padx=8)

    def set_items(self, items: list[str], keep_selection: bool = False):
        self._all = [str(i) for i in items]
        self._selected = [s for s in self._selected if s in set(self._all)] if keep_selection else []
        self.search_var.set("")
        self._apply_filter()

    def _apply_filter(self):
        text = self.search_var.get().strip().lower()
        self._shown = [i for i in self._all if text in i.lower()] if text else list(self._all)
        self._loading = True
        self.listbox.delete(0, "end")
        for item in self._shown:
            self.listbox.insert("end", item)
        chosen = set(self._selected)
        for idx, item in enumerate(self._shown):
            if item in chosen:
                self.listbox.selection_set(idx)
        self._loading = False
        self._update_count()

    def _on_select(self):
        if self._loading:
            return
        visible_selected = {self._shown[i] for i in self.listbox.curselection()}
        visible = set(self._shown)
        hidden_selected = [s for s in self._selected if s not in visible]
        self._selected = hidden_selected + [i for i in self._shown if i in visible_selected]
        self._update_count()
        if self.on_change:
            self.on_change()

    def _update_count(self):
        self.count_var.set(f"{len(self._selected)} selected / {len(self._all)}")

    def select(self, item: str):
        item = str(item)
        self._selected = [item]
        self.search_var.set("")
        self._apply_filter()
        if item in self._shown:
            self.listbox.see(self._shown.index(item))

    def clear(self):
        self._selected = []
        self._apply_filter()
        if self.on_change:
            self.on_change()

    def get_selected(self) -> list[str]:
        return list(self._selected)


class _ModelTabBase(ttk.Frame):
    """Shared bits of the three XGBoost tabs: header line, matplotlib figure helper, level switch."""

    def __init__(self, parent, results: dict):
        super().__init__(parent)
        self.results = results
        meta = results["meta"]
        hz = meta["horizons"]
        parts = [f"XGBoost {meta['xgboost_version']}",
                 f"forecast week {meta['forecast_week_start']:%d-%m-%Y} to {meta['forecast_week_end']:%d-%m-%Y}"]
        parts += [f"{MC.horizon_label(h).lower()} = week of {meta['target_weeks'][h]:%d-%m-%Y}" for h in hz]
        if meta.get("stacked"):
            parts.append("the longer-horizon model also uses the 1-week forecast as an input")
        parts.append("season is a training feature; no dates are used")
        ttk.Label(self, text="  |  ".join(parts), foreground="#444444", padding=(8, 6)).pack(anchor="w")
        for note in meta.get("notes", []):
            ttk.Label(self, text=f"Note: {note}", foreground="#a05a00", padding=(8, 0)).pack(anchor="w")

    @staticmethod
    def make_canvas(parent, figsize=(9, 4.6)):
        fig = Figure(figsize=figsize, dpi=100)
        canvas = FigureCanvasTkAgg(fig, master=parent)
        canvas.get_tk_widget().pack(fill="both", expand=True)
        return fig, canvas


class XGBoostUnavailablePanel(ttk.Frame):
    """Shown in place of the XGBoost tabs when the model could not run (e.g. xgboost is not installed)."""

    def __init__(self, parent, message: str):
        super().__init__(parent, padding=24)
        ttk.Label(self, text="XGBoost model not available", font=("Segoe UI", 13, "bold")).pack(anchor="w")
        ttk.Label(self, text=message, wraplength=900, justify="left", padding=(0, 10)).pack(anchor="w")
        ttk.Label(
            self,
            text="The other dashboard tabs are not affected. After fixing the problem, start the analysis again.",
            foreground="#555555",
        ).pack(anchor="w")


# ==============================================================================
# XGBOOST TAB 1: forecast (next week + in 8 weeks), by SKU or by Producto
# ==============================================================================
class XGBoostForecastPanel(_ModelTabBase):
    MAX_PLOT_ITEMS = 8

    def __init__(self, parent, results: dict):
        super().__init__(parent, results)
        self.level = tk.StringVar(value="SKU")
        self.view_mode = tk.StringVar(value="table")

        ctrl = ttk.Frame(self, padding=(8, 2))
        ctrl.pack(fill="x")
        ttk.Label(ctrl, text="Predict by:", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 4))
        for text, val in (("SKU", "SKU"), ("Product (Producto)", "Product")):
            ttk.Radiobutton(ctrl, text=text, variable=self.level, value=val,
                            command=self._on_level_changed).pack(side="left", padx=2)
        ttk.Separator(ctrl, orient="vertical").pack(side="left", fill="y", padx=10)
        ttk.Label(ctrl, text="View:", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 4))
        ttk.Radiobutton(ctrl, text="Table", variable=self.view_mode, value="table",
                        command=self._switch_view).pack(side="left", padx=2)
        ttk.Radiobutton(ctrl, text="Line Plot", variable=self.view_mode, value="plot",
                        command=self._switch_view).pack(side="left", padx=2)

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, padx=8, pady=(4, 8))
        self.picker = ItemPicker(body, on_change=self._refresh)
        self.picker.pack(side="left", fill="y", padx=(0, 8))

        self.content = ttk.Frame(body)
        self.content.pack(side="left", fill="both", expand=True)
        self.table_widget = DataFrameTable(self.content)
        self.plot_container = ttk.Frame(self.content)
        self.fig, self.canvas = self.make_canvas(self.plot_container)

        self._on_level_changed()
        self._switch_view()

    def _on_level_changed(self):
        level = self.level.get()
        self.picker.title_var.set("SKUs (empty = all)" if level == "SKU" else "Products (empty = all)")
        self.picker.set_items(MV.item_list(self.results, level))
        self._refresh()

    def _switch_view(self):
        self.table_widget.pack_forget()
        self.plot_container.pack_forget()
        (self.table_widget if self.view_mode.get() == "table" else self.plot_container).pack(fill="both", expand=True)
        self._refresh()

    def _refresh(self):
        level, items = self.level.get(), self.picker.get_selected()
        if self.view_mode.get() == "table":
            self.table_widget.load_dataframe(MV.forecast_view(self.results, level, items), max_rows=1000)
        else:
            self._render_plot(level, items)

    def _render_plot(self, level: str, items: list[str]):
        meta = self.results["meta"]
        hz = meta["horizons"]
        origin = meta["forecast_week_start"]
        id_col = MV.id_column(level)
        note = ""
        if not items:
            top = MV.forecast_view(self.results, level).head(5)
            items = top[id_col].astype(str).tolist()
            note = " (nothing selected: showing the 5 highest forecasts)"
        if len(items) > self.MAX_PLOT_ITEMS:
            items = items[: self.MAX_PLOT_ITEMS]
            note = f" (first {self.MAX_PLOT_ITEMS} selected)"

        self.fig.clear()
        ax = self.fig.add_subplot(111)
        colors = plt.cm.tab10.colors
        handles = []
        for i, item in enumerate(items):
            color = colors[i % len(colors)]
            hist = MV.history_series(self.results, level, [item], weeks=12)
            fc = MV.selected_forecast(self.results, level, [item])
            pred_dates = [origin] + [meta["target_weeks"][h] for h in hz]
            pred_vals = [float(hist["units"].iloc[-1])] + [fc[MC.horizon_label(h)][0] for h in hz]
            ax.plot(hist["week_start"], hist["units"], linestyle="-", marker="o", markersize=4, linewidth=2, color=color)
            ax.plot(pred_dates, pred_vals, linestyle=":", marker="o", markersize=5, linewidth=2, color=color)
            der_vals = [fc[MC.horizon_label(h)][1] for h in hz]
            ax.plot(pred_dates[1:], der_vals, linestyle="none", marker="x", markersize=8, markeredgewidth=2, color=color)
            handles.append(mlines.Line2D([], [], color=color, lw=2, marker="o", markersize=4, label=str(item)))

        ax.axvline(x=origin, color="#555555", linestyle="--", linewidth=1, alpha=0.7)
        ax.text(origin, ax.get_ylim()[1] * 0.95, "  Forecast week", fontsize=8, color="#444444")
        ax.set_title(f"XGBoost vs derivative forecast: units sold per week ({'SKU' if level == 'SKU' else 'Producto'}){note}",
                     fontsize=10, fontweight="bold")
        ax.set_xlabel("Week start (Monday)")
        ax.set_ylabel("Units sold per week")
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%d-%m-%Y"))
        self.fig.autofmt_xdate(rotation=20)
        ax.grid(True, linestyle="--", alpha=0.4)
        style = [mlines.Line2D([], [], color="#555555", linestyle="-", lw=2, label="Actual (solid)"),
                 mlines.Line2D([], [], color="#555555", linestyle=":", lw=2, marker="o", markersize=5, label="XGBoost (dotted)"),
                 mlines.Line2D([], [], color="#555555", linestyle="none", marker="x", markersize=8, markeredgewidth=2,
                               label="Derivatives (x)")]
        ax.legend(handles=handles + style, bbox_to_anchor=(1.02, 1), loc="upper left", fontsize=8, borderaxespad=0.)
        self.fig.tight_layout(rect=[0, 0, 0.82, 1])
        self.canvas.draw()


# ==============================================================================
# XGBOOST TAB 2: SHAP values
# ==============================================================================
class ShapPanel(_ModelTabBase):
    TOP_FEATURES = 12

    def __init__(self, parent, results: dict):
        super().__init__(parent, results)
        hz = results["meta"]["horizons"]
        self.horizon = tk.IntVar(value=hz[0])
        self.level = tk.StringVar(value="SKU")

        bar = ttk.Frame(self, padding=(8, 2))
        bar.pack(fill="x")
        ttk.Label(bar, text="Forecast horizon:", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 4))
        for h in hz:
            ttk.Radiobutton(bar, text=MC.horizon_label(h), variable=self.horizon, value=h,
                            command=self._refresh_all).pack(side="left", padx=2)
        ttk.Label(bar, text="   SHAP value = how many units a feature adds to / removes from the forecast "
                            "(forecast = base value + sum of the SHAP values).",
                  foreground="#555555").pack(side="left", padx=10)

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=8, pady=(4, 8))

        # --- global importance ---------------------------------------------------------------
        g = ttk.Frame(nb)
        nb.add(g, text="Global importance")
        self.g_fig, self.g_canvas = self.make_canvas(g, figsize=(10, 4.2))
        self.g_table = DataFrameTable(g)
        self.g_table.tree.configure(height=6)
        self.g_table.pack(fill="x", pady=(4, 0))

        # --- one forecast ---------------------------------------------------------------------
        s = ttk.Frame(nb)
        nb.add(s, text="Single forecast (SKU / Product)")
        left = ttk.Frame(s)
        left.pack(side="left", fill="y", padx=(0, 8))
        lvl = ttk.Frame(left)
        lvl.pack(anchor="w", pady=(0, 6))
        ttk.Label(lvl, text="Explain:", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 4))
        for text, val in (("SKU", "SKU"), ("Product", "Product")):
            ttk.Radiobutton(lvl, text=text, variable=self.level, value=val,
                            command=self._on_level_changed).pack(side="left", padx=2)
        self.picker = ItemPicker(left, on_change=self._refresh_local, selectmode="browse")
        self.picker.pack(fill="y", expand=True)
        right = ttk.Frame(s)
        right.pack(side="left", fill="both", expand=True)
        self.l_fig, self.l_canvas = self.make_canvas(right, figsize=(8, 4.0))
        self.l_table = DataFrameTable(right)
        self.l_table.tree.configure(height=7)
        self.l_table.pack(fill="x", pady=(4, 0))

        self._on_level_changed()
        self._refresh_global()

    def _refresh_all(self):
        self._refresh_global()
        self._refresh_local()

    # ---- global -----------------------------------------------------------------------------
    def _refresh_global(self):
        h = self.horizon.get()
        block = self.results["shap"][h]
        imp = block["importance"]
        top = imp.head(self.TOP_FEATURES)
        names = top["feature"].tolist()[::-1]

        self.g_fig.clear()
        ax1 = self.g_fig.add_subplot(121)
        ax1.barh(names, top["mean_abs_shap"].tolist()[::-1], color="#2b5c8f")
        ax1.set_title("Mean |SHAP| (units)", fontsize=10, fontweight="bold")
        ax1.tick_params(axis="y", labelsize=8)
        ax1.grid(axis="x", linestyle="--", alpha=0.4)

        ax2 = self.g_fig.add_subplot(122)
        X, S = block["sample_X"], block["sample_S"]
        feats = list(self.results["meta"]["features"][h])
        rng = np.random.default_rng(0)
        sc = None
        for pos, name in enumerate(names):
            j = feats.index(name)
            vals = X[name].to_numpy(dtype=float)
            ok = np.isfinite(vals)
            lo, hi = (np.nanpercentile(vals[ok], [5, 95]) if ok.any() else (0.0, 1.0))
            norm = np.clip((vals - lo) / (hi - lo), 0, 1) if hi > lo else np.full_like(vals, 0.5)
            sc = ax2.scatter(S[:, j], pos + rng.uniform(-0.28, 0.28, len(vals)), c=norm, cmap="coolwarm",
                             s=6, alpha=0.7, vmin=0, vmax=1, linewidths=0)
        ax2.set_yticks(range(len(names)))
        ax2.set_yticklabels(names, fontsize=8)
        ax2.axvline(0, color="#555555", linewidth=0.8)
        ax2.set_title("Each dot = one SKU-week (red = high feature value)", fontsize=10, fontweight="bold")
        ax2.set_xlabel("SHAP value (units)")
        ax2.grid(axis="x", linestyle="--", alpha=0.4)
        self.g_fig.tight_layout()
        self.g_canvas.draw()

        shown = imp.copy()
        shown = shown.rename(columns={"mean_abs_shap": "Mean |SHAP|", "share_of_total_%": "Share of total %",
                                      "mean_shap": "Mean SHAP", "value_vs_shap_corr": "Value/SHAP corr",
                                      "effect": "Effect"})
        self.g_table.load_dataframe(shown, max_rows=60)

    # ---- single forecast -----------------------------------------------------------------------
    def _on_level_changed(self):
        level = self.level.get()
        items = MV.item_list(self.results, level)
        self.picker.title_var.set("Pick one SKU" if level == "SKU" else "Pick one Product")
        self.picker.set_items(items)
        first = MV.forecast_view(self.results, level).head(1)
        if not first.empty:
            self.picker.select(str(first[MV.id_column(level)].iloc[0]))
        self._refresh_local()

    def _refresh_local(self):
        picked = self.picker.get_selected()
        self.l_fig.clear()
        if not picked:
            ax = self.l_fig.add_subplot(111)
            ax.text(0.5, 0.5, "Pick an item in the list to see what drives its forecast.", ha="center",
                    va="center", color="gray")
            ax.axis("off")
            self.l_canvas.draw()
            self.l_table.load_dataframe(None)
            return
        item, level, h = picked[0], self.level.get(), self.horizon.get()
        table, base, pred = MV.shap_local(self.results, h, level, item)
        if table.empty:
            self.l_canvas.draw()
            self.l_table.load_dataframe(None)
            return
        top = table.head(self.TOP_FEATURES).iloc[::-1]
        ax = self.l_fig.add_subplot(111)
        ax.barh(top["feature"], top["shap_value"], color=["#c0392b" if v < 0 else "#2b7a4b" for v in top["shap_value"]])
        ax.axvline(0, color="#555555", linewidth=0.8)
        ax.tick_params(axis="y", labelsize=8)
        ax.set_xlabel("SHAP value (units added to / removed from the forecast)")
        shown = MV.selected_forecast(self.results, level, [item])[MC.horizon_label(h)][0]
        flooring = f" (negative SKU outputs are floored at 0 -> forecast {shown:.2f})" if abs(shown - pred) > 0.005 else ""
        ax.set_title(f"{item}  |  {MC.horizon_label(h)}: base {base:.2f} + SHAP = {pred:.2f} units{flooring}",
                     fontsize=9, fontweight="bold")
        ax.grid(axis="x", linestyle="--", alpha=0.4)
        self.l_fig.tight_layout()
        self.l_canvas.draw()
        self.l_table.load_dataframe(table.rename(columns={"feature_value": "Feature value", "shap_value": "SHAP value"}),
                                    max_rows=60)


# ==============================================================================
# XGBOOST TAB 3: XGBoost vs the derivative predictions
# ==============================================================================
class XGBoostComparisonPanel(_ModelTabBase):
    def __init__(self, parent, results: dict):
        super().__init__(parent, results)
        self.horizon = tk.IntVar(value=results["meta"]["horizons"][0])
        self.level = tk.StringVar(value="SKU")

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=8, pady=(4, 8))

        # --- back-test -----------------------------------------------------------------------
        bt = ttk.Frame(nb, padding=6)
        nb.add(bt, text="Back-test (accuracy on past weeks)")
        info = self._backtest_caption()
        ttk.Label(bt, text=info, foreground="#444444", wraplength=1200, justify="left").pack(anchor="w", pady=(0, 4))
        self.metrics_table = DataFrameTable(bt)
        self.metrics_table.tree.configure(height=7)
        self.metrics_table.pack(fill="x")
        hbar = ttk.Frame(bt)
        hbar.pack(fill="x", pady=(6, 0))
        ttk.Label(hbar, text="Weekly total chart, horizon:", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 4))
        for h in results["meta"]["horizons"]:
            ttk.Radiobutton(hbar, text=MC.horizon_label(h), variable=self.horizon, value=h,
                            command=self._draw_charts).pack(side="left", padx=2)
        chart_box = ttk.Frame(bt)
        chart_box.pack(fill="both", expand=True)
        self.fig, self.canvas = self.make_canvas(chart_box, figsize=(11, 3.8))
        self.metrics_table.load_dataframe(self._metrics_display(), max_rows=30)
        self._draw_charts()

        # --- current forecast -------------------------------------------------------------------
        fc = ttk.Frame(nb, padding=6)
        nb.add(fc, text="Current forecast side by side")
        ctrl = ttk.Frame(fc)
        ctrl.pack(fill="x", pady=(0, 4))
        ttk.Label(ctrl, text="Compare by:", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 4))
        for text, val in (("SKU", "SKU"), ("Product (Producto)", "Product")):
            ttk.Radiobutton(ctrl, text=text, variable=self.level, value=val,
                            command=self._on_level_changed).pack(side="left", padx=2)
        body = ttk.Frame(fc)
        body.pack(fill="both", expand=True)
        self.picker = ItemPicker(body, on_change=self._refresh_table)
        self.picker.pack(side="left", fill="y", padx=(0, 8))
        self.table = DataFrameTable(body)
        self.table.pack(side="left", fill="both", expand=True)
        self._on_level_changed()

    def _backtest_caption(self) -> str:
        meta = self.results["meta"]
        spans = []
        for h in meta["horizons"]:
            t = meta["backtest"][h].get("test_target_weeks")
            if t:
                spans.append(f"{MC.horizon_label(h).lower()}: weeks of {t[0]:%d-%m-%Y} to {t[1]:%d-%m-%Y}")
        return ("Both methods are scored on the same SKU-weeks. The XGBoost model used here was trained only on data "
                "that was already known before the first test forecast. Derivatives = the app's existing method "
                "(next week: units + first derivative; later: flat 4-week average velocity). Lower MAE / RMSE / WAPE is "
                "better; negative 'MAE improvement' means XGBoost was worse.  Test windows: " + "; ".join(spans) + ".")

    def _metrics_display(self) -> pd.DataFrame:
        m = self.results["comparison_metrics"]
        return m.round(2) if m is not None and not m.empty else pd.DataFrame()

    def _draw_charts(self):
        self.fig.clear()
        m = self.results["comparison_metrics"]
        wk = self.results["backtest_weekly"]
        if m is None or m.empty:
            ax = self.fig.add_subplot(111)
            ax.text(0.5, 0.5, "Not enough history for a back-test.", ha="center", va="center", color="gray")
            ax.axis("off")
            self.canvas.draw()
            return

        ax1 = self.fig.add_subplot(121)
        labels = [f"{r.Level}\n{r.Horizon}" for r in m.itertuples()]
        x = np.arange(len(labels))
        w = 0.38
        b1 = ax1.bar(x - w / 2, m["WAPE % (XGBoost)"], w, label="XGBoost", color="#2b5c8f")
        b2 = ax1.bar(x + w / 2, m["WAPE % (Derivatives)"], w, label="Derivatives", color="#e08e45")
        for bars in (b1, b2):
            for b in bars:
                ax1.annotate(f"{b.get_height():.0f}", (b.get_x() + b.get_width() / 2, b.get_height()),
                             xytext=(0, 2), textcoords="offset points", ha="center", fontsize=7)
        ax1.set_xticks(x)
        ax1.set_xticklabels(labels, fontsize=7)
        ax1.set_ylabel("WAPE % (lower is better)")
        ax1.set_title("Error by level and horizon", fontsize=10, fontweight="bold")
        ax1.legend(fontsize=8)
        ax1.grid(axis="y", linestyle="--", alpha=0.4)

        ax2 = self.fig.add_subplot(122)
        h_label = MC.horizon_label(self.horizon.get())
        sub = wk[wk["Horizon"] == h_label].sort_values("target_week") if wk is not None and not wk.empty else wk
        if sub is not None and not sub.empty:
            ax2.plot(sub["target_week"], sub["actual_units"], "-o", color="#222222", linewidth=2, label="Actual")
            ax2.plot(sub["target_week"], sub["xgboost_units"], ":o", color="#2b5c8f", linewidth=2, label="XGBoost")
            ax2.plot(sub["target_week"], sub["derivative_units"], ":o", color="#e08e45", linewidth=2, label="Derivatives")
            ax2.legend(fontsize=8)
        ax2.set_title(f"Total units per week, predicted {h_label.lower()}", fontsize=10, fontweight="bold")
        ax2.set_ylabel("Units")
        ax2.xaxis.set_major_formatter(mdates.DateFormatter("%d-%m"))
        ax2.tick_params(axis="x", labelsize=7)
        ax2.grid(True, linestyle="--", alpha=0.4)
        self.fig.tight_layout()
        self.canvas.draw()

    def _on_level_changed(self):
        level = self.level.get()
        self.picker.title_var.set("SKUs (empty = all)" if level == "SKU" else "Products (empty = all)")
        self.picker.set_items(MV.item_list(self.results, level))
        self._refresh_table()

    def _refresh_table(self):
        self.table.load_dataframe(
            MV.comparison_forecast_view(self.results, self.level.get(), self.picker.get_selected()), max_rows=1000)


# ==============================================================================
