"""COMPRAS cleaning: effective arrival date per supplier order line (and orders that can no longer arrive)."""
from __future__ import annotations

import numpy as np
import pandas as pd

import settings as S
from .report import DataQualityReport, FIXED, NOTED, OK, FLAGGED


def clean_purchases(purchases_raw: pd.DataFrame, prod: pd.DataFrame, snapshot: pd.Timestamp,
                    report: DataQualityReport) -> pd.DataFrame:
    """Adds 'Fecha llegada efectiva' and 'arrival_status'.

    * real date present                                -> that date                                   (received)
    * no real date, estimate AFTER the stock date      -> the estimate                                (pending)
    * no real date, estimate on/before the stock date  -> OVERDUE. Look at the longest delay (real - estimated) that
      supplier has ever had:
          estimate + longest delay has ALREADY PASSED  -> the order is DROPPED (not received, not pending) and listed in the report
          otherwise                                    -> the date estimate + longest delay is the new estimated arrival (pending)
      (settings.OVERDUE_RULE = "supplier_mean_delay" keeps the older, softer rule: estimate + average delay, never dropped.)
    """
    p = purchases_raw.copy()
    n_in = len(p)
    p["SKU"] = p["SKU"].astype(str).str.strip().str.upper()
    essential = ["Pedido proveedor", "SKU", "Proveedor", "Unidades"]
    miss = p[essential].isna().any(axis=1)
    report.add("A0g", "COMPRAS", "Rows missing order, SKU, supplier or units", int(miss.sum()), OK if not miss.sum() else FIXED,
               "None found." if not miss.sum() else "Dropped.")
    p = p[~miss].copy()
    for c in ["Fecha llegada estimada", "Fecha llegada real"]:
        p[c] = pd.to_datetime(p[c], errors="coerce")

    unk = ~p["SKU"].isin(set(prod["SKU"]))
    report.add("A0h", "COMPRAS", "Purchase lines for SKUs not in PRODUCTO", int(unk.sum()), OK if not unk.sum() else FLAGGED,
               "None found." if not unk.sum() else "Kept in the sheet but excluded from product views.")
    p = p[~unk].copy()

    snapshot = pd.Timestamp(snapshot).normalize()
    arrived = p["Fecha llegada real"].notna()
    delay = (p.loc[arrived, "Fecha llegada real"] - p.loc[arrived, "Fecha llegada estimada"]).dt.days
    stats = delay.groupby(p.loc[arrived, "Proveedor"]).agg(["mean", "max", "count"])
    mean_delay, max_delay = stats["mean"], stats["max"].clip(lower=0)
    report.meta["supplier_mean_delay_days"] = mean_delay.round(2).to_dict()
    report.meta["supplier_max_delay_days"] = max_delay.to_dict()

    no_real = ~arrived
    overdue = no_real & (p["Fecha llegada estimada"] <= snapshot)
    p["Fecha llegada efectiva"] = p["Fecha llegada real"]
    p["arrival_status"] = np.where(arrived, "Received (real date)", "")
    p.loc[no_real, "Fecha llegada efectiva"] = p.loc[no_real, "Fecha llegada estimada"]
    p.loc[no_real, "arrival_status"] = "Pending (estimated date)"

    use_max = S.OVERDUE_RULE == "supplier_max_delay"
    ref = (max_delay if use_max else mean_delay)
    extra = p.loc[overdue, "Proveedor"].map(ref).fillna(S.OVERDUE_FALLBACK_DELAY_DAYS).round().astype(int)
    p.loc[overdue, "delay_applied_days"] = extra
    p.loc[overdue, "Fecha llegada efectiva"] = p.loc[overdue, "Fecha llegada estimada"] + pd.to_timedelta(extra, unit="D")
    still_future = overdue & (p["Fecha llegada efectiva"] > snapshot)
    passed = overdue & ~still_future
    p.loc[still_future, "arrival_status"] = ("Overdue -> new estimate = estimate + supplier's longest delay (pending)" if use_max
                                             else "Overdue -> estimate + supplier's average delay (pending)")
    if use_max:
        p.loc[passed, "arrival_status"] = "DROPPED: estimate + supplier's longest delay has already passed"
    else:
        p.loc[passed, "arrival_status"] = "Overdue -> adjusted (assumed already received)"
    p["calculated"] = no_real.astype(int)

    report.add("A8a", "COMPRAS", "Order lines with no real arrival date", int(no_real.sum()), FIXED,
               "The estimated date is used as the arrival date.")
    cols = ["Pedido proveedor", "SKU", "Proveedor", "Unidades", "Fecha llegada estimada", "delay_applied_days", "Fecha llegada efectiva", "arrival_status"]
    detail = p.loc[overdue, cols].sort_values(["arrival_status", "Fecha llegada estimada"])
    delays = ", ".join(f"{k}: longest {max_delay[k]:.0f} d (avg {mean_delay[k]:+.1f})" for k in max_delay.index)
    if use_max:
        dropped_units = int(p.loc[passed, "Unidades"].sum())
        report.meta["dropped_po_lines"], report.meta["dropped_po_units"] = int(passed.sum()), dropped_units
        report.add("A8b", "COMPRAS",
                   f"No real date AND the estimate is already in the past (on/before the stock date {snapshot:%d-%m-%Y})",
                   int(overdue.sum()), FIXED,
                   f"Longest delay each supplier has ever had: {delays}. If estimate + longest delay has already passed the order is DROPPED; "
                   f"otherwise that date is the new estimated arrival. Result: {int(passed.sum())} order lines ({dropped_units:,} units) DROPPED "
                   f"(they are neither received nor pending - see the affected rows), {int(still_future.sum())} kept as pending with the new estimate.",
                   assumption="Dropped orders are treated as never delivered / cancelled. If any of them did arrive, stock and 'received' are understated.",
                   detail=detail)
        p = p[~passed].copy()
    else:
        report.add("A8b", "COMPRAS", f"No real date AND the estimate is already in the past (on/before {snapshot:%d-%m-%Y})",
                   int(overdue.sum()), FIXED, f"Expected arrival = estimate + average delay of the supplier ({delays}).", detail=detail)
    report.meta.setdefault("rows", {})["COMPRAS"] = (n_in, len(p))
    return p.reset_index(drop=True)
