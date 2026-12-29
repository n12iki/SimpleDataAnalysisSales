"""Main results window: 13 tabs, each with a takeaway box and an export button, plus 'Export everything'."""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import traceback
from tkinter import messagebox, ttk

import settings as S
from gui import panels as P
from gui.widgets import ShapPanel, XGBoostComparisonPanel, XGBoostForecastPanel
from reporting import bundles as B
from reporting import writer as W


def open_folder(path: str) -> bool:
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)  # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
        return True
    except Exception:
        return False


class AnalyticsDashboardWindow(tk.Toplevel):
    def __init__(self, master, results: dict, on_close=None):
        super().__init__(master)
        self.results = results
        self.title(f"Sales & Inventory Analytics - week {results['weeks']['current_start']:%d-%m-%Y} to {results['weeks']['current_end']:%d-%m-%Y}")
        self.geometry("1400x880")
        self.minsize(1080, 700)
        self.protocol("WM_DELETE_WINDOW", on_close or master.destroy)
        self.exporting = False
        self.last_folder = None
        self._q: queue.Queue = queue.Queue()      # worker threads post callables here; the main thread runs them
        self.after(100, self._poll)

        top = ttk.Frame(self, padding=(12, 8))
        top.pack(fill="x")
        mode = "closest Monday (full week)" if results["find_latest_monday"] else "exact start date (7-day window)"
        ttk.Label(top, text=f"Sales & Inventory Analysis  |  reference date {results['target_date']} ({mode})", font=("Segoe UI", 12, "bold")).pack(side="left")
        self.btn_open = ttk.Button(top, text="Open exports folder", command=self._open_exports)
        self.btn_open.pack(side="right", padx=(6, 0))
        self.btn_all = ttk.Button(top, text="Export everything", command=self.export_all)
        self.btn_all.pack(side="right", padx=6)
        self.progress = ttk.Progressbar(top, length=190, mode="determinate")
        self.status = tk.StringVar(value=f"Exports are saved to {S.EXPORT_HINT} and stay there after you close the app.")
        sb = ttk.Frame(self, padding=(12, 0))
        sb.pack(fill="x")
        ttk.Label(sb, textvariable=self.status, foreground="#444444").pack(side="left")
        self.progress_holder = top

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=10, pady=(4, 10))
        self.tabs: dict[str, ttk.Frame] = {}
        specs = [
            (B.TAB_QUALITY, lambda p: P.QualityTab(p, self), "Quality"),
            (B.TAB_WEEKLY, lambda p: P.WeeklyTab(p, self), "Weekly"),
            (B.TAB_DIST, lambda p: P.DistributionTab(p, self), "Distribution"),
            (B.TAB_BEST, lambda p: P.StockTab(p, self, "best"), "Best"),
            (B.TAB_WORST, lambda p: P.StockTab(p, self, "worst"), "Worst"),
            (B.TAB_LOW, lambda p: P.RunningLowTab(p, self), "Running Low"),
            (B.TAB_EXCESS, lambda p: P.StockTab(p, self, "excess"), "Excess"),
            (B.TAB_PROPOSALS, lambda p: P.ProposalsTab(p, self), "Proposals"),
            (B.TAB_SCENARIO, lambda p: P.ScenarioTab(p, self), "What-if"),
            (B.TAB_BASKET, lambda p: P.BasketTab(p, self), "Co-sold"),
            (B.TAB_XGB, lambda p: P.XGBTab(p, self, B.TAB_XGB, XGBoostForecastPanel), "XGB Forecast"),
            (B.TAB_SHAP, lambda p: P.XGBTab(p, self, B.TAB_SHAP, ShapPanel), "SHAP"),
            (B.TAB_CMP, lambda p: P.XGBTab(p, self, B.TAB_CMP, XGBoostComparisonPanel), "XGB vs Deriv."),
        ]
        for tab, factory, title in specs:
            try:
                frame = factory(self.nb)
            except Exception as exc:        # one broken tab must not stop the others
                traceback.print_exc()
                frame = ttk.Frame(self.nb)
                ttk.Label(frame, text=f"This tab could not be built: {type(exc).__name__}: {exc}", foreground="#a00000", padding=20).pack()
            self.tabs[tab] = frame
            self.nb.add(frame, text=title)

    def _poll(self):
        try:
            while True:
                self._q.get_nowait()()
        except queue.Empty:
            pass
        if self.winfo_exists():
            self.after(100, self._poll)

    # ---- export -------------------------------------------------------------------------------------------------
    def _proposal_edits(self):
        t = self.tabs.get(B.TAB_PROPOSALS)
        return t.edits() if isinstance(t, P.ProposalsTab) and t.editors else None

    def export_tab(self, tab_name: str, selection):
        edits = selection.get("edits") if tab_name == B.TAB_PROPOSALS and selection else None
        sel = None if tab_name == B.TAB_PROPOSALS else selection
        self._run_export(lambda: B.build_tab(self.results, tab_name, sel, edits), f"tab: {tab_name}")

    def export_all(self):
        self._run_export(lambda: B.build_everything(self.results, self._proposal_edits()), "everything")

    def _run_export(self, make_sections, label):
        if self.exporting:
            return
        self.exporting = True
        self.btn_all.state(["disabled"])
        for t in self.tabs.values():
            if hasattr(t, "export_btn"):
                t.export_btn.state(["disabled"])
        self.progress.pack(side="right", padx=6)
        self.progress["value"] = 0
        self.status.set("Building tables and charts...")

        def worker():
            try:
                sections = make_sections()
                def prog(i, n, msg):
                    self._q.put(lambda: (self.progress.configure(maximum=n, value=i), self.status.set(f"Writing {i}/{n}: {msg}")))
                out = W.export_sections(self.results, sections, label, progress=prog)
                self._q.put(lambda: self._export_done(out, len(sections)))
            except Exception as exc:
                traceback.print_exc()
                self._q.put(lambda: self._export_failed(exc))
        threading.Thread(target=worker, daemon=True).start()

    def _finish(self):
        self.exporting = False
        self.btn_all.state(["!disabled"])
        for t in self.tabs.values():
            if hasattr(t, "export_btn"):
                t.export_btn.state(["!disabled"])
        self.progress.pack_forget()

    def _export_done(self, out, n_sections):
        self._finish()
        self.last_folder = out["folder"]
        self.status.set(f"Exported {len(out['files'])} files ({n_sections} sections) to {out['folder']}")
        if messagebox.askyesno("Export finished", f"{len(out['files'])} files were saved to:\n{out['folder'].replace(S.EXPORT_DIR, S.EXPORT_HINT)}\n\nThey stay there after you close the app.\n\nOpen the folder?", parent=self):
            if not open_folder(out["folder"]):
                messagebox.showinfo("Folder", out["folder"].replace(S.EXPORT_DIR, S.EXPORT_HINT), parent=self)

    def _export_failed(self, exc):
        self._finish()
        self.status.set("Export failed.")
        messagebox.showerror("Export failed", f"{type(exc).__name__}: {exc}", parent=self)

    def _open_exports(self):
        path = self.last_folder or W.run_folder(self.results)
        os.makedirs(path, exist_ok=True)
        if not open_folder(path):
            messagebox.showinfo("Exports folder", path.replace(S.EXPORT_DIR, S.EXPORT_HINT), parent=self)
