"""STOCK cleaning: SKU case, null rows, ghost SKUs (in STOCK but not in PRODUCTO)."""
from __future__ import annotations

import pandas as pd

from .report import DataQualityReport, FIXED, FLAGGED, OK


def clean_stocks(stocks_raw: pd.DataFrame, prod: pd.DataFrame, report: DataQualityReport):
    """Returns (stocks, ghost_stock)."""
    s = stocks_raw.copy()
    s["SKU"] = s["SKU"].astype(str).str.strip().str.upper()
    n_in = len(s)
    bad = s["SKU"].isin(["", "NAN"]) | s["Fecha stock"].isna()
    s = s[~bad]
    miss = s["Stock disponible (uds)"].isna()
    s["Stock disponible (uds)"] = pd.to_numeric(s["Stock disponible (uds)"], errors="coerce").fillna(0).astype(int)
    report.add("A0f", "STOCK", "Rows without SKU/date or with empty stock", int(bad.sum() + miss.sum()),
               OK if not (bad.sum() + miss.sum()) else FIXED, "None found." if not (bad.sum() + miss.sum()) else "Dropped / set to 0.")

    s = s.sort_values("Fecha stock").drop_duplicates("SKU", keep="last")      # one row per SKU, latest snapshot
    ghost_mask = ~s["SKU"].isin(set(prod["SKU"]))
    ghost = s[ghost_mask].copy()
    report.add("A6", "STOCK", "Ghost SKU in STOCK that is not in PRODUCTO ("
               + ", ".join(f"{r['SKU']}: {r['Stock disponible (uds)']} units" for _, r in ghost.iterrows()) + ")", len(ghost),
               FLAGGED if len(ghost) else OK,
               "Flagged and excluded from every product view, stock total and proposal (it has no product, cost or price). "
               "It is listed here instead of being dropped silently.",
               assumption="Confirm whether EME999-BLA-M is a test/ghost record or a product missing from PRODUCTO." if len(ghost) else "",
               detail=ghost)
    s = s[~ghost_mask].reset_index(drop=True)
    report.meta.setdefault("rows", {})["STOCK"] = (n_in, len(s))
    report.meta["stock_date"] = s["Fecha stock"].max()
    return s, ghost
