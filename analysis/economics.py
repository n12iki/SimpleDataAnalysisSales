"""Line economics: net revenue and margin of every sales line, shared by every view."""
from __future__ import annotations

import numpy as np
import pandas as pd

import settings as S


def line_economics(df: pd.DataFrame, price_col="PVP unitario (€)", disc_col="Descuento (€)", cost_col="Coste unitario (€)",
                   units_col="Unidades") -> pd.DataFrame:
    """Adds gross_amount, net_revenue, cost_amount, margin.

    * The discount is a EUR amount for the WHOLE LINE (not per unit):  gross = units x PVP - sign(units) x discount.
      The sign keeps returns right (a return has negative units and a positive stored discount).
    * PVP is assumed to include VAT (settings.PVP_INCLUDES_VAT): net revenue = gross / (1 + VAT).
    * margin = net revenue - cost x units   (a return gives the cost back).
    """
    out = df.copy()
    units = pd.to_numeric(out[units_col], errors="coerce").fillna(0)
    price = pd.to_numeric(out[price_col], errors="coerce").fillna(0)
    disc = pd.to_numeric(out[disc_col], errors="coerce").fillna(0) if disc_col in out.columns else 0.0
    out["gross_amount"] = units * price - np.sign(units) * disc
    out["net_revenue"] = out["gross_amount"] / (1 + S.VAT_RATE) if S.PVP_INCLUDES_VAT else out["gross_amount"]
    if cost_col in out.columns:
        out["cost_amount"] = pd.to_numeric(out[cost_col], errors="coerce").fillna(0) * units
    else:
        out["cost_amount"] = 0.0
    out["margin"] = out["net_revenue"] - out["cost_amount"]
    return out
