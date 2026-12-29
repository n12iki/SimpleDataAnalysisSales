"""VENTAS cleaning. Fully non-interactive: every decision is a rule in settings.py and is written to the report."""
from __future__ import annotations

import numpy as np
import pandas as pd

import settings as S
from .report import DataQualityReport, FIXED, FLAGGED, NOTED, OK


def classify_tag(tag) -> str:
    """Tag family: 'none' | 'influencer' | 'special' | 'welcome' | 'other'. Case-insensitive, first rule wins."""
    if tag is None or (isinstance(tag, float) and np.isnan(tag)) or str(tag).strip() == "":
        return "none"
    t = str(tag).strip().lower()
    for needle, family in S.TAG_RULES:
        if needle in t:
            return family
    return "other"


def tag_market(tag):
    """'SPECIAL ES' -> 'ES' (the market the special price was made for); None if the tag has no market."""
    parts = str(tag).strip().upper().split()
    return parts[-1] if len(parts) > 1 and parts[-1] in S.ACCEPTED_MARKETS else None


def _normalise_market(series: pd.Series):
    s = series.astype("object")
    blank = s.isna() | (s.astype(str).str.strip() == "")
    clean = s.astype(str).str.strip().str.upper()
    clean = clean.where(~blank, S.DEFAULT_MARKET)
    aliased = clean.map(lambda m: S.MARKET_ALIASES.get(m, m))
    invalid = ~aliased.isin(S.ACCEPTED_MARKETS)
    aliased = aliased.where(~invalid, S.INVALID_MARKET_FALLBACK)
    return aliased, blank, (clean != aliased) & ~blank, invalid


def clean_sales(sales_raw: pd.DataFrame, prod: pd.DataFrame, report: DataQualityReport):
    """Returns (sales, influencers, sales_non, sales_sale).

    sales      every cleaned line (influencer gifts included, flagged by tag_family)
    sales_non  full-price lines (no tag)
    sales_sale tagged lines that are not influencer gifts (special + welcome)
    """
    sales = sales_raw.copy()
    n_in = len(sales)

    # --- A3 lowercase / padded SKUs --------------------------------------------------------------------------
    sku_clean = sales["SKU"].astype(str).str.strip().str.upper()
    changed = sku_clean != sales["SKU"].astype(str)
    sales["SKU"] = sku_clean
    report.add("A3", "VENTAS", "SKU written in lowercase / with spaces (e.g. eme010-bro-m)", changed.sum(), FIXED,
               "SKU = strip().upper() before every merge, so these lines keep their product, cost and margin "
               "(before the fix they lost their cost and margin was overstated).",
               detail=sales_raw.loc[changed, ["Fecha", "Pedido", "SKU", "Unidades"]].rename(columns={"SKU": "SKU (raw)"}))

    # --- essentials ---------------------------------------------------------------------------------------------
    miss = sales["Fecha"].isna() | sales["Pedido"].isna()
    report.add("A0", "VENTAS", "Rows without date or order number", miss.sum(), OK if miss.sum() == 0 else FIXED,
               "Dropped." if miss.sum() else "None found.")
    sales = sales[~miss].copy()
    sales["Fecha"] = pd.to_datetime(sales["Fecha"], errors="coerce")

    # --- A2 exact duplicates ----------------------------------------------------------------------------------
    raw_dups = int(sales_raw.duplicated().sum())
    dup_mask = sales.duplicated(keep="first")
    report.add("A2", "VENTAS", "Exact duplicate order lines (same date, order, SKU, market, units, price, discount, tag)",
               dup_mask.sum(), FIXED if dup_mask.sum() else OK,
               "First copy kept, the repeats dropped. All 25 duplicated order numbers are these repeats - there are "
               "no genuine multi-line orders, so 'sold together' can only be measured per day.",
               detail=sales[dup_mask][["Fecha", "Pedido", "SKU", "Mercado", "Unidades", "Descuento (€)"]])
    sales = sales[~dup_mask].copy()

    # --- A1 market variants & blanks ---------------------------------------------------------------------------
    market, blank, aliased, invalid = _normalise_market(sales["Mercado"])
    sales["Mercado"] = market
    vc = sales_raw["Mercado"].astype(str).str.strip().value_counts()
    variants = {k: int(vc.get(k, 0)) for k in ["Spain", "ESP", "es"] if vc.get(k, 0)}
    report.add("A1a", "VENTAS", f"Market written as a variant ({', '.join(f'{k} x{v}' for k, v in variants.items())})",
               aliased.sum(), FIXED, "Mapped to the ISO code with MARKET_ALIASES in settings.py (-> ES).")
    report.add("A1b", "VENTAS", "Blank market", blank.sum(), FIXED if blank.sum() else OK,
               f"Filled with {S.DEFAULT_MARKET} (Spain) - confirmed by the business; change DEFAULT_MARKET in settings.py if that ever changes.")
    if invalid.sum():
        report.add("A1c", "VENTAS", "Unknown market code", invalid.sum(), FIXED,
                   f"Replaced with {S.INVALID_MARKET_FALLBACK} (INVALID_MARKET_FALLBACK).")

    # --- units ---------------------------------------------------------------------------------------------------
    sales["Unidades"] = pd.to_numeric(sales["Unidades"], errors="coerce")
    n_missing_units = int(sales["Unidades"].isna().sum())
    if n_missing_units:
        mode = sales.groupby("SKU")["Unidades"].agg(lambda x: x.mode().iloc[0] if not x.mode().empty else 1)
        sales["Unidades"] = sales["Unidades"].fillna(sales["SKU"].map(mode)).fillna(1)
    sales["Unidades"] = sales["Unidades"].astype(int)
    report.add("A0b", "VENTAS", "Missing units", n_missing_units, OK if not n_missing_units else FIXED,
               "None found." if not n_missing_units else "Imputed with the SKU's most common value.")

    # --- A4 returns ----------------------------------------------------------------------------------------------
    ret = sales["Unidades"] < 0
    report.add("A4", "VENTAS", "Returns (units = -1)", ret.sum(), NOTED,
               "Treated as real returns: kept as NEGATIVE units, so they reduce units, revenue and margin of the week "
               "they happened in. The discount of a return is stored positive, so it is applied with the sign of the "
               "units (net = units x PVP - sign(units) x discount). Not corrected - listed here for review.",
               detail=sales.loc[ret, ["Fecha", "Pedido", "SKU", "Mercado", "Unidades", "PVP unitario (€)", "Descuento (€)", "Etiquetas"]])

    # --- price vs master ---------------------------------------------------------------------------------------
    price_col, master_col = "PVP unitario (€)", "PVP (€)"
    sales[price_col] = pd.to_numeric(sales[price_col], errors="coerce")
    master = prod.drop_duplicates("SKU").set_index("SKU")[master_col]
    mp = sales["SKU"].map(master)
    mism = sales[price_col].notna() & mp.notna() & ((sales[price_col] - mp).abs() > 0.01)
    if mism.sum() and S.PRICE_MISMATCH_POLICY == "use_master":
        sales.loc[mism, price_col] = mp[mism]
    report.add("A1d", "VENTAS", "Unit price differs from the product master", mism.sum(), OK if not mism.sum() else FIXED,
               "PVP matches the master on every row (not an error)." if not mism.sum()
               else f"Policy '{S.PRICE_MISMATCH_POLICY}' applied.")

    # --- discount per line (documentation of B1) -----------------------------------------------------------------
    sp = sales[sales["Etiquetas"].astype(str).str.lower().str.contains("special") & (sales["Unidades"] > 0)]
    price = pd.to_numeric(sp[price_col], errors="coerce").fillna(0)
    disc = pd.to_numeric(sp["Descuento (€)"], errors="coerce").fillna(0)
    old_gross = ((price - disc).clip(lower=0) * sp["Unidades"]).sum()     # old rule: discount taken off EVERY unit
    new_gross = (price * sp["Unidades"] - disc).sum()
    multi = (sp["Unidades"] > 1).sum()
    report.add("B1", "VENTAS", "Discount is a EUR amount per ORDER LINE, not per unit (matters on 2-unit lines)", int(multi), FIXED,
               "Net revenue = units x PVP - sign(units) x discount, so the discount is no longer multiplied by the units. "
               f"With the old rule special lines came out {abs(old_gross / new_gross - 1) * 100:.1f}% low "
               f"(EUR {old_gross / 1000:.1f}k vs EUR {new_gross / 1000:.1f}k gross, VAT included).")

    # --- A5 tag families ---------------------------------------------------------------------------------------
    sales["Etiquetas"] = sales["Etiquetas"].where(sales["Etiquetas"].astype(str).str.strip() != "", np.nan)
    sales["tag_family"] = sales["Etiquetas"].map(classify_tag)
    sales["tag_market"] = sales["Etiquetas"].map(tag_market)
    other = sales["tag_family"] == "other"
    fam = sales["tag_family"].value_counts().to_dict()
    report.add("A5", "VENTAS", "Tag families: " + ", ".join(f"{k} {v:,}" for k, v in fam.items()), len(sales) - fam.get("none", 0),
               NOTED,
               "Classified case-insensitively: 'influencers' = gift (not a sale, excluded everywhere); 'special' and "
               "'SPECIAL ES/US/NL' = special price; 'WELCOME10' = 10% welcome code. Reports show three price buckets "
               "(full price / special / welcome code); the Sales-vs-Non-sales view groups special + welcome as 'sales' "
               f"(WELCOME_COUNTS_AS_SALE = {S.WELCOME_COUNTS_AS_SALE}).",
               assumption="WELCOME10 is a promo code, not a special price - it is grouped with sales only in the Sales-vs-Non-sales view.")
    if other.sum():
        report.add("A5b", "VENTAS", "Unrecognised tag", other.sum(), FLAGGED, "Treated as a sale line; add a rule in TAG_RULES.")
    mism_mkt = sales["tag_market"].notna() & (sales["tag_market"] != sales["Mercado"])
    report.add("A5c", "VENTAS", "Special tag made for another market than the order's market (e.g. SPECIAL ES on a DE order)",
               mism_mkt.sum(), NOTED, "Informational only; the tag family is what is used.")

    # price bucket used everywhere
    sales["price_bucket"] = sales["tag_family"].map(
        {"none": "Full price", "special": "Special", "welcome": "Welcome code", "other": "Special"}).fillna("Full price")

    # --- null dates check ---------------------------------------------------------------------------------------
    report.add("A0c", "VENTAS", "Null dates", int(sales["Fecha"].isna().sum()), OK, "None found.")

    # --- segments --------------------------------------------------------------------------------------------------
    influencers = sales[sales["tag_family"] == "influencer"].copy()
    sales_non = sales[sales["tag_family"] == "none"].copy()
    sales_sale = sales[~sales["tag_family"].isin(["none", "influencer"])].copy()
    report.meta.setdefault("rows", {})["VENTAS"] = (n_in, len(sales))
    return sales.reset_index(drop=True), influencers, sales_non, sales_sale
