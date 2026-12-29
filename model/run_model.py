"""Command line entry point.

    python -m model.run_model path/to/EME_Caso_Practico_Datos_1.xlsx
    python -m model.run_model data.xlsx --target-date 09-11-2025 --out model/outputs

Cleans the workbook non-interactively with the same rules as the dashboard (settings.py), trains the XGBoost models, prints a summary and writes:
    <out>/xgboost_results.xlsx      all result tabs
    <out>/xgb_<horizon>.json        the trained models (xgboost native format)
"""
from __future__ import annotations

import argparse
import os

import pandas as pd

import settings as S
from analysis.sales_analysis import compute_weekly_aggregations_with_derivatives, prepare_all_sales

from . import config as C
from .data_loader import load_clean_frames
from .export import export_workbook
from .pipeline import run_xgboost_pipeline


def main(argv=None):
    ap = argparse.ArgumentParser(description="Train the XGBoost sales model and export the results.")
    ap.add_argument("excel", help="Excel workbook with VENTAS, PRODUCTO, STOCK, COMPRAS")
    ap.add_argument("--target-date", default="09-11-2025", help="DD-MM-YYYY (default 09-11-2025)")
    ap.add_argument("--exact-start", action="store_true", help="use the date as the window start instead of its Monday")
    ap.add_argument("--scenario", default="with_special_sales", choices=["with_special_sales", "without_special_sales"])
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "outputs"))
    args = ap.parse_args(argv)

    frames = load_clean_frames(args.excel)
    weekly_tables = compute_weekly_aggregations_with_derivatives(frames["sales_non"], frames["sales_sale"], frames["prod"])
    lines = prepare_all_sales(frames["sales_non"], frames["sales_sale"], frames["prod"])[2] if S.BASKET_FEATURES_ENABLED else None
    results = run_xgboost_pipeline(
        weekly_tables, frames["influencers"], frames["prod"], args.target_date, not args.exact_start,
        scenario=args.scenario, last_sales_date=frames["sales"]["Fecha"].max(), progress=print, sales_lines=lines,
    )

    os.makedirs(args.out, exist_ok=True)
    xlsx = export_workbook(results, os.path.join(args.out, "xgboost_results.xlsx"))
    for h, model in results["models"].items():
        if hasattr(model, "save_model"):
            model.save_model(os.path.join(args.out, f"xgb_{C.horizon_key(h)}.json"))

    pd.set_option("display.width", 220)
    pd.set_option("display.max_columns", 30)
    print("\nBack-test: XGBoost vs derivatives")
    print(results["comparison_metrics"].round(2).to_string(index=False))
    print(f"\nWrote {xlsx}")
    for n in results["meta"]["notes"]:
        print("NOTE:", n)


if __name__ == "__main__":
    main()
