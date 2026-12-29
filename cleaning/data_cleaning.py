"""Loads the workbook and runs every cleaning step. No hard-coded paths, no questions asked."""
from __future__ import annotations

import logging
import os
import sys

import pandas as pd

import cleaning.product_clean as pro_p
import cleaning.purchase_clean as pur_p
import cleaning.sales_clean as sales_p
import cleaning.stock_clean as stock_p
from cleaning.report import DataQualityReport

log = logging.getLogger("cleaning")
REQUIRED_SHEETS = ["VENTAS", "PRODUCTO", "STOCK", "COMPRAS"]


def read_xcel(path: str):
    """Reads the four sheets. Works for .xlsx, .xls and .xlsb."""
    ext = os.path.splitext(path)[1].lower()
    engine = "pyxlsb" if ext == ".xlsb" else None
    sheets = pd.read_excel(path, sheet_name=None, engine=engine)
    missing = [s for s in REQUIRED_SHEETS if s not in sheets]
    if missing:
        raise ValueError(f"The workbook is missing the sheet(s): {', '.join(missing)}. Found: {', '.join(sheets)}")
    return sheets["VENTAS"], sheets["PRODUCTO"], sheets["STOCK"], sheets["COMPRAS"]


def clean_workbook(path: str) -> dict:
    """Full cleaning. Returns a dict with the cleaned tables and the DataQualityReport."""
    sales_raw, prod_raw, stocks_raw, purchases_raw = read_xcel(path)
    return clean_frames(sales_raw, prod_raw, stocks_raw, purchases_raw)


def clean_frames(sales_raw, prod_raw, stocks_raw, purchases_raw) -> dict:
    report = DataQualityReport()
    pre = sales_raw.copy()
    pre["SKU"] = pre["SKU"].astype(str).str.strip().str.upper()
    pre["Fecha"] = pd.to_datetime(pre["Fecha"], errors="coerce")
    pre["Unidades"] = pd.to_numeric(pre["Unidades"], errors="coerce")

    prod = pro_p.clean_prod(prod_raw, pre, report)
    sales, influencers, sales_non, sales_sale = sales_p.clean_sales(sales_raw, prod, report)
    stocks, ghost = stock_p.clean_stocks(stocks_raw, prod, report)
    snapshot = report.meta.get("stock_date") or sales["Fecha"].max()
    purchases = pur_p.clean_purchases(purchases_raw, prod, snapshot, report)
    import settings as S
    from cleaning.report import NOTED
    report.add("B2", "PRODUCTO", f"A 'model' is Producto + Color ({report.meta.get('n_models', '?')} models, each size is a SKU)", 0, NOTED,
               "Best/worst models, sell-through, stock plots, excess and proposals are grouped by Producto + Color, as the case asks "
               "(grouping by Producto alone gave 55 groups).")
    report.add("B9", "VENTAS", f"Is PVP gross of VAT? Taken as {'YES' if S.PVP_INCLUDES_VAT else 'NO'} ({S.VAT_RATE:.0%} IVA)", 0, NOTED,
               "Net revenue and margin are shown net of VAT (the safer reading of 'facturacion neta'). Assumed by the business; if the PVP turns out "
               "to be net of VAT, set PVP_INCLUDES_VAT = False in settings.py (revenue and margin rise ~21%).")
    report.add("C1", "COMPRAS", f"No order date in COMPRAS, so supplier lead time cannot be measured; {S.LEAD_TIME_WEEKS} weeks lead time + {S.COVERAGE_WEEKS} weeks of coverage used", 0, NOTED,
               "Confirmed by the business. Order proposal = max(0, weekly demand x (lead time + coverage) - stock - pending POs). "
               "Both values are in settings.py; XGBoost also forecasts the week that is lead + coverage weeks ahead.")
    log.info("Cleaning finished: %s", report.summary_line())
    return {"sales": sales, "influencers": influencers, "sales_non": sales_non, "sales_sale": sales_sale,
            "prod": prod, "stocks": stocks, "ghost_stock": ghost, "purchases": purchases,
            "report": report, "stock_date": pd.Timestamp(snapshot)}


def clean_xcel(path: str):
    """Backwards compatible tuple: sales, influencers, sales_non, sales_sale, purchases, stocks, prod."""
    c = clean_workbook(path)
    return c["sales"], c["influencers"], c["sales_non"], c["sales_sale"], c["purchases"], c["stocks"], c["prod"]


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: python -m cleaning.data_cleaning path/to/workbook.xlsx")
    out = clean_workbook(sys.argv[1])
    print(out["report"].to_markdown())
