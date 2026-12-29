import numpy as np
import pandas as pd

import settings as S
from analysis.economics import line_economics
from cleaning.purchase_clean import clean_purchases
from cleaning.report import DataQualityReport
from cleaning.sales_clean import classify_tag


def test_tag_families():
    assert classify_tag(None) == "none" and classify_tag(np.nan) == "none" and classify_tag("  ") == "none"
    assert classify_tag("influencers") == "influencer" and classify_tag("Influencers") == "influencer"
    assert classify_tag("special") == "special" and classify_tag("SPECIAL ES") == "special" and classify_tag("SPECIAL NL") == "special"
    assert classify_tag("WELCOME10") == "welcome" and classify_tag("welcome10") == "welcome"
    assert classify_tag("black friday") == "other"


def test_line_economics_discount_is_per_line_and_returns_keep_sign():
    df = pd.DataFrame({"Unidades": [2, -1, 1], "PVP unitario (€)": [100.0, 40.0, 50.0], "Descuento (€)": [30.0, 4.0, 0.0],
                       "Coste unitario (€)": [10.0, 10.0, 10.0]})
    e = line_economics(df)
    # 2 x 100 - 30 (discount is for the WHOLE line), not 2 x (100 - 30)
    assert np.isclose(e.loc[0, "gross_amount"], 170.0)
    # return: -40 - sign(-1) x 4 = -36
    assert np.isclose(e.loc[1, "gross_amount"], -36.0)
    assert np.isclose(e.loc[0, "net_revenue"], 170 / (1 + S.VAT_RATE))
    assert np.isclose(e.loc[1, "margin"], -36 / (1 + S.VAT_RATE) + 10.0)       # the returned unit gives its cost back


def test_overdue_purchase_rule_drops_when_longest_delay_has_passed():
    prod = pd.DataFrame({"SKU": ["A"]})
    snap = pd.Timestamp("2025-11-09")
    p = pd.DataFrame({
        "Pedido proveedor": [1, 2, 3, 4, 5], "SKU": ["a"] * 5, "Proveedor": ["F1"] * 5, "Unidades": [10] * 5,
        "Fecha llegada estimada": pd.to_datetime(["2025-01-01", "2025-01-11", "2025-11-08", "2025-12-01", "2025-01-20"]),
        "Fecha llegada real": pd.to_datetime(["2025-01-05", "2025-01-17", None, None, None])})   # F1: delays of 4 and 6 days -> longest 6
    rep = DataQualityReport()
    out = clean_purchases(p, prod, snap, rep).set_index("Pedido proveedor")
    assert out.loc[1, "Fecha llegada efectiva"] == pd.Timestamp("2025-01-05")                # real date wins
    assert out.loc[3, "Fecha llegada efectiva"] == pd.Timestamp("2025-11-14")                # estimate + LONGEST delay (6 d): still ahead -> pending
    assert out.loc[3, "arrival_status"].startswith("Overdue") and "pending" in out.loc[3, "arrival_status"]
    assert out.loc[4, "Fecha llegada efectiva"] == pd.Timestamp("2025-12-01")                # future estimate used as is
    assert 5 not in out.index                                                                # 20 Jan + 6 d has long passed -> dropped
    assert rep.meta["dropped_po_lines"] == 1 and "A8b" in rep.details and (rep.details["A8b"]["arrival_status"].str.startswith("DROPPED")).sum() == 1


def test_real_data_fixes(clean):
    rep = {i.code: i for i in clean["report"].issues}
    assert rep["A2"].rows == 25 and rep["A3"].rows == 15 and rep["A4"].rows == 10
    assert rep["A8a"].rows == 168 and rep["A8b"].rows == 37                      # 37 overdue ...
    assert clean["report"].meta["dropped_po_lines"] == 24 and len(clean["purchases"]) == 723 - 24   # ... of which 24 can no longer arrive
    assert rep["A6"].rows == 1 and "EME999-BLA-M" in clean["ghost_stock"]["SKU"].tolist()
    assert "EME999-BLA-M" not in clean["stocks"]["SKU"].tolist()
    s, p = clean["sales"], clean["prod"]
    assert not s.duplicated().any()
    assert (s["SKU"] == s["SKU"].str.upper()).all() and s["SKU"].isin(p["SKU"]).all()
    assert set(s["Mercado"]) <= set(S.ACCEPTED_MARKETS)
    assert (s["Unidades"] < 0).sum() == 10                              # returns are kept
    assert p["Modelo"].nunique() == 119                                 # product + colour
    assert clean["purchases"]["Fecha llegada efectiva"].notna().all()
    assert not clean["purchases"]["arrival_status"].str.startswith("DROPPED").any()
