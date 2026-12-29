"""Start window: pick the workbook and the date, run cleaning + analysis in the background, open the dashboard."""
from __future__ import annotations

import logging
import os
import queue
import threading
import tkinter as tk
import traceback
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

import settings as S
from analysis.orchestrator import run_full_analysis
from cleaning.data_cleaning import clean_workbook


def setup_logging() -> str:
    os.makedirs(S.LOG_DIR, exist_ok=True)
    path = os.path.join(S.LOG_DIR, f"app_{datetime.now():%Y-%m-%d}.log")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=[logging.FileHandler(path, encoding="utf-8"), logging.StreamHandler()], force=True)
    return path


def default_workbook() -> str:
    if os.path.isdir(S.DATA_DIR):
        for f in sorted(os.listdir(S.DATA_DIR)):
            if f.lower().endswith((".xlsx", ".xlsb", ".xls")) and not f.startswith("~$"):
                return os.path.join(S.DATA_DIR, f)
    return ""


class LauncherApp(tk.Tk):
    def __init__(self, workbook: str = "", target_date: str = "09-11-2025", autorun: bool = False):
        super().__init__()
        self.title("Sales & Inventory Analytics")
        self.geometry("640x400")
        self.resizable(False, False)
        self.dashboard = None
        self._q: queue.Queue = queue.Queue()
        self.after(100, self._poll)
        self.path = tk.StringVar(value=workbook or default_workbook())
        self.date = tk.StringVar(value=target_date)
        self.monday = tk.BooleanVar(value=True)
        self.xgb = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="Choose the Excel workbook (sheets VENTAS, PRODUCTO, STOCK, COMPRAS).")

        f = ttk.Frame(self, padding=20)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Sales & Inventory Analytics", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(f, text="Data fixes are applied automatically and listed in the 'Data Quality' tab.", foreground="#555555").pack(anchor="w", pady=(0, 12))
        row = ttk.Frame(f)
        row.pack(fill="x", pady=4)
        ttk.Entry(row, textvariable=self.path).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Browse...", command=self._browse).pack(side="left", padx=(6, 0))
        row = ttk.Frame(f)
        row.pack(fill="x", pady=8)
        ttk.Label(row, text="Reference date (DD-MM-YYYY):").pack(side="left")
        ttk.Entry(row, textvariable=self.date, width=12).pack(side="left", padx=6)
        ttk.Checkbutton(f, text="Use the Monday-to-Sunday week of that date", variable=self.monday).pack(anchor="w")
        ttk.Checkbutton(f, text="Train the XGBoost model (needed for XGBoost proposals and what-if scenarios)", variable=self.xgb).pack(anchor="w", pady=(2, 10))
        self.btn = ttk.Button(f, text="Run analysis", command=self._start)
        self.btn.pack(anchor="w")
        self.bar = ttk.Progressbar(f, mode="indeterminate")
        self.bar.pack(fill="x", pady=(14, 4))
        ttk.Label(f, textvariable=self.status, wraplength=590, foreground="#333333").pack(anchor="w")
        if autorun:
            self.after(200, self._start)

    def _browse(self):
        p = filedialog.askopenfilename(title="Select the workbook", filetypes=[("Excel", "*.xlsx *.xlsb *.xls"), ("All files", "*.*")])
        if p:
            self.path.set(p)

    def _poll(self):
        try:
            while True:
                self._q.get_nowait()()
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _say(self, msg):
        self._q.put(lambda: self.status.set(msg))

    def _start(self):
        path = self.path.get().strip()
        if not path or not os.path.isfile(path):
            messagebox.showerror("Workbook", "Please choose an existing Excel workbook.")
            return
        try:
            datetime.strptime(self.date.get().strip(), "%d-%m-%Y")
        except ValueError:
            messagebox.showerror("Date", "Use the format DD-MM-YYYY, e.g. 09-11-2025.")
            return
        self.btn.state(["disabled"])
        self.bar.start(12)
        threading.Thread(target=self._worker, args=(path, self.date.get().strip(), self.monday.get(), self.xgb.get()), daemon=True).start()

    def _worker(self, path, date, monday, xgb):
        try:
            self._say("Reading and cleaning the workbook...")
            clean = clean_workbook(path)
            results = run_full_analysis(clean, date, monday, progress=self._say, run_xgboost=xgb)
            self._q.put(lambda: self._open(results))
        except Exception as exc:
            logging.getLogger("app").error(traceback.format_exc())
            self._q.put(lambda: self._error(exc))

    def _error(self, exc):
        self.bar.stop()
        self.btn.state(["!disabled"])
        self.status.set(f"Error: {exc}")
        messagebox.showerror("Analysis failed", f"{type(exc).__name__}: {exc}\n\nDetails are in the log folder ({S.LOG_DIR}).")

    def _open(self, results):
        from gui.dashboard import AnalyticsDashboardWindow
        self.bar.stop()
        self.btn.state(["!disabled"])
        self.status.set("Done.")
        self.withdraw()
        self.dashboard = AnalyticsDashboardWindow(self, results, on_close=self.destroy)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--workbook", default="")
    ap.add_argument("--date", default="09-11-2025")
    ap.add_argument("--autorun", action="store_true")
    a = ap.parse_args(argv)
    setup_logging()
    LauncherApp(a.workbook, a.date, a.autorun).mainloop()
