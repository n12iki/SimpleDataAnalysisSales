"""Write the model tables to an Excel workbook (one tab per table)."""
from __future__ import annotations

import pandas as pd

from . import config as C
from .views import comparison_forecast_view, forecast_view


def _run_info(results) -> pd.DataFrame:
    m = results["meta"]
    rows = [
        ("Forecast week (Mon-Sun)", f"{m['forecast_week_start']:%d-%m-%Y} to {m['forecast_week_end']:%d-%m-%Y}"),
        ("Scenario", m["scenario"]),
        ("XGBoost version", m["xgboost_version"]),
        ("Objective", m["params"].get("objective")),
        ("Stacking", "8-week model also uses the 1-week forecast as a feature" if m.get("stacked") else "off"),
        ("season codes", ", ".join(f"{k}={v}" for k, v in m["season_codes"].items())),
    ]
    for h in m["horizons"]:
        bt = m["backtest"][h]
        rows += [
            (f"{C.horizon_label(h)}: target week", f"{m['target_weeks'][h]:%d-%m-%Y}"),
            (f"{C.horizon_label(h)}: trees / training rows", f"{m['trees'][h]} / {m['train_rows'][h]}"),
            (f"{C.horizon_label(h)}: back-test target weeks",
             "" if "test_target_weeks" not in bt else
             f"{bt['test_target_weeks'][0]:%d-%m-%Y} to {bt['test_target_weeks'][1]:%d-%m-%Y}"),
        ]
    for h in m["horizons"]:
        rows.append((f"{C.horizon_label(h)}: features", ", ".join(m["features"][h])))
    rows += [("Note", n) for n in m["notes"]]
    return pd.DataFrame(rows, columns=["Item", "Value"])


def _shap_importance_all(results) -> pd.DataFrame:
    frames = []
    for h in results["meta"]["horizons"]:
        imp = results["shap"][h]["importance"].copy()
        imp.insert(0, "Horizon", C.horizon_label(h))
        frames.append(imp)
    return pd.concat(frames, ignore_index=True)


def _shap_local_all(results) -> pd.DataFrame:
    frames = []
    for h in results["meta"]["horizons"]:
        loc = results["shap"][h]["local"].copy()
        loc.insert(0, "Horizon", C.horizon_label(h))
        frames.append(loc)
    return pd.concat(frames, ignore_index=True)


def export_workbook(results: dict, path: str) -> str:
    tabs = {
        "XGBoost Forecast - SKU": forecast_view(results, "SKU"),
        "XGBoost Forecast - Product": forecast_view(results, "Product"),
        "SHAP Importance": _shap_importance_all(results),
        "SHAP Values": _shap_local_all(results),
        "XGBoost vs Derivatives": results["comparison_metrics"],
        "Forecast Comparison - SKU": comparison_forecast_view(results, "SKU"),
        "Forecast Comparison - Product": comparison_forecast_view(results, "Product"),
        "Backtest Weekly Totals": results["backtest_weekly"],
        "Influencers Weekly": results["influencer_weekly"] if results["influencer_weekly"] is not None else pd.DataFrame(),
        "Run Info": _run_info(results),
    }
    with pd.ExcelWriter(path, engine="openpyxl", date_format="YYYY-MM-DD", datetime_format="YYYY-MM-DD") as xw:
        for name, df in tabs.items():
            df.to_excel(xw, sheet_name=name[:31], index=False)
            ws = xw.sheets[name[:31]]
            ws.freeze_panes = "A2"
            for i, col in enumerate(df.columns, start=1):
                width = min(60, max(10, len(str(col)) + 2))
                ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = width
    return path
