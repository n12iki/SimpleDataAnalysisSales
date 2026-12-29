"""PRODUCTO cleaning: SKU case, missing prices, model key (Producto + Color) and the same-model-two-codes check."""
from __future__ import annotations

import pandas as pd

from .report import DataQualityReport, FIXED, NOTED, OK


def add_model_key(prod: pd.DataFrame) -> pd.DataFrame:
    """'Modelo' = Producto + Color. The case defines a model as product + colour (119); each size is a SKU."""
    prod = prod.copy()
    prod["Modelo"] = prod["Producto"].astype(str).str.strip() + " " + prod["Color"].astype(str).str.strip()
    return prod


def clean_prod(prod_raw: pd.DataFrame, sales: pd.DataFrame, report: DataQualityReport,
               price_col: str = "PVP (€)") -> pd.DataFrame:
    prod = prod_raw.copy()
    prod["SKU"] = prod["SKU"].astype(str).str.strip().str.upper()
    dup = prod.duplicated("SKU", keep="first")
    report.add("A0d", "PRODUCTO", "Duplicate SKU rows in the master", dup.sum(), OK if not dup.sum() else FIXED,
               "None found." if not dup.sum() else "First kept.")
    prod = prod[~dup].copy()

    # missing PVP -> median realised price of the last month of sales (existing rule)
    missing = prod[price_col].isna()
    fixed = 0
    if missing.any():
        s = sales[(sales["Unidades"] > 0)]
        for idx in prod.index[missing]:
            sku = prod.at[idx, "SKU"]
            h = s[s["SKU"] == sku]
            if h.empty:
                continue
            recent = h[h["Fecha"] >= h["Fecha"].max() - pd.DateOffset(months=1)]
            prod.at[idx, price_col] = round(pd.to_numeric(recent["PVP unitario (€)"], errors="coerce").median(), 2)
            fixed += 1
    report.add("A0e", "PRODUCTO", "Missing PVP in the master", int(missing.sum()), OK if not missing.sum() else FIXED,
               "None found." if not missing.sum() else f"{fixed} filled with the median price of the SKU's last month of sales.")

    prod = add_model_key(prod)

    # A7: same product + colour under two SKU codes with different prices / sections
    prod["_code"] = prod["SKU"].str.split("-").str[0]
    g = prod.groupby(["Producto", "Color"]).agg(
        codes=("_code", lambda x: " / ".join(sorted(set(x)))), n_codes=("_code", "nunique"),
        prices=(price_col, lambda x: " / ".join(f"{p:g}" for p in sorted(set(x)))), n_prices=(price_col, "nunique"),
        sections=("Sección", lambda x: " / ".join(sorted(set(x)))), n_sections=("Sección", "nunique"),
        drops=("Drop", lambda x: " / ".join(sorted(set(x)))), skus=("SKU", "count")).reset_index()
    a7 = g[(g["n_codes"] > 1)]
    report.add("A7", "PRODUCTO", "Same product + colour under two SKU codes with different prices "
               + (", ".join(f"{r.Producto} {r.Color} (EUR {r.prices})" for r in a7.itertuples()) if len(a7) else ""),
               int(a7["skus"].sum()) if len(a7) else 0, NOTED,
               "Not merged or re-priced: each SKU keeps its own price and cost. Probably a re-pricing or a re-drop. "
               "Models are grouped by Producto + Color, so both codes appear as one model (sizes of both listed). "
               "Please check the section: " + "; ".join(f"{r.Producto} {r.Color} is in {r.sections}" for r in a7.itertuples() if r.n_sections > 1),
               assumption="Confirm whether the second code is a new drop or a duplicate listing.",
               detail=a7.drop(columns=["n_codes", "n_prices", "n_sections"]))
    prod = prod.drop(columns=["_code"])
    report.meta.setdefault("rows", {})["PRODUCTO"] = (len(prod_raw), len(prod))
    report.meta["n_models"] = int(prod["Modelo"].nunique())
    return prod
