"""Feature engineering: one row per SKU x week, built only from information known at the end of that week.

The weekly SKU table of the app only has rows for weeks with sales, so its derivatives can span several
weeks. Here the series is made continuous first (weeks without sales = 0 units) and the first and second
derivatives are taken on that continuous series.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

import settings

from . import config as C


# ---------------------------------------------------------------------------------------------
# Season
# ---------------------------------------------------------------------------------------------
def season_name(week_start: pd.Series) -> pd.Series:
    """Season of a week, judged by its Thursday (so a week is never split between two seasons)."""
    mid = pd.to_datetime(week_start) + pd.Timedelta(days=3)
    return mid.dt.month.map(C.MONTH_TO_SEASON)


def season_code(week_start: pd.Series) -> pd.Series:
    return season_name(week_start).map({n: i for i, n in enumerate(C.SEASON_NAMES)}).astype(int)


# ---------------------------------------------------------------------------------------------
# numpy helpers on (n_sku x n_week) matrices
# ---------------------------------------------------------------------------------------------
def _shift(m: np.ndarray, k: int) -> np.ndarray:
    """Value k weeks earlier (0 before the first week)."""
    if k == 0:
        return m.copy()
    out = np.zeros_like(m)
    out[:, k:] = m[:, :-k]
    return out


def _rolling_mean(m: np.ndarray, k: int) -> np.ndarray:
    """Mean of the last k weeks including the current one (weeks before the start count as 0)."""
    cs = np.concatenate([np.zeros((m.shape[0], 1)), np.cumsum(m, axis=1)], axis=1)
    idx = np.arange(1, m.shape[1] + 1)
    return (cs[:, idx] - cs[:, np.maximum(idx - k, 0)]) / k


def _cat_codes(values: pd.Series, mapping: dict | None = None):
    if mapping is None:
        mapping = {v: i for i, v in enumerate(sorted(values.dropna().unique()))}
    return values.map(mapping).fillna(-1).astype(int), mapping


def _parse_drop(drop: pd.Series):
    parts = drop.astype(str).str.extract(r"(\d{4})\s*DROP\s*(\d+)", flags=re.IGNORECASE)
    return (pd.to_numeric(parts[0], errors="coerce").fillna(-1).astype(int),
            pd.to_numeric(parts[1], errors="coerce").fillna(-1).astype(int))


def _basket_features(skus, prod_master, U, basket, n_w) -> dict:
    """Co-sale features (see analysis/basket.py). All zeros when no clustering is available."""
    zeros = {c: np.zeros((len(skus), n_w)) for c in C.BASKET_COLUMNS}
    if not basket:
        return zeros
    items = list(basket["items"])
    sku_item = prod_master.set_index("SKU")[basket["level"]].reindex(skus).astype(object)
    idx = pd.Index(items).get_indexer(sku_item)
    ok = idx >= 0
    IU = np.zeros((len(items), n_w))
    np.add.at(IU, idx[ok], U[ok])                         # units of every clustered item per week
    labels = np.asarray(basket["labels"], dtype=int)
    sim = basket["similarity"].to_numpy(dtype=float).copy()
    np.fill_diagonal(sim, 0.0)
    cl_tot = np.zeros((labels.max() + 1, n_w))
    np.add.at(cl_tot, labels, IU)
    cl_other = cl_tot[labels] - IU                          # the item's own sales are not counted
    W = sim ** 2
    denom = W.sum(axis=1, keepdims=True)
    wavg = np.divide(W @ IU, denom, out=np.zeros_like(IU), where=denom > 0)
    top = IU[sim.argmax(axis=1)]
    per_item = {"cluster_code": np.repeat(labels[:, None].astype(float), n_w, axis=1),
                "cluster_units_current_week": cl_other, "cluster_units_avg_4w": _rolling_mean(cl_other, 4),
                "cosale_weighted_units_current_week": wavg, "top_partner_units_current_week": top}
    out = {}
    for name, arr in per_item.items():
        m = np.zeros((len(skus), n_w))
        m[ok] = arr[idx[ok]]
        out[name] = m
    return out


# ---------------------------------------------------------------------------------------------
# Panel (one row per SKU x week)
# ---------------------------------------------------------------------------------------------
def build_panel(
        weekly_sku_df: pd.DataFrame,
        prod_df: pd.DataFrame,
        influencer_weekly: pd.DataFrame | None,
        origin_week: pd.Timestamp,
        basket: dict | None = None,
) -> pd.DataFrame:
    """Features for every SKU and every week from its first sale up to and including `origin_week`.

    `weekly_sku_df` is the SKU table from compute_weekly_aggregations_with_derivatives
    (week_start, SKU, units, net_revenue, pct_sold_at_sale, ...). Columns of the result:
    SKU, Producto, week_start, <FEATURE_COLUMNS except season>.
    """
    origin_week = pd.Timestamp(origin_week).normalize()
    w = weekly_sku_df.copy()
    w["week_start"] = pd.to_datetime(w["week_start"]).dt.normalize()
    w = w[w["week_start"] <= origin_week]
    if w.empty:
        raise ValueError("No weekly sales on or before the forecast week.")

    weeks = pd.date_range(w["week_start"].min(), origin_week, freq="7D")
    skus = pd.Index(sorted(w["SKU"].unique()), name="SKU")
    n_s, n_w = len(skus), len(weeks)
    si = skus.get_indexer(w["SKU"])
    wi = weeks.get_indexer(w["week_start"])

    def to_matrix(col):
        m = np.zeros((n_s, n_w))
        np.add.at(m, (si, wi), pd.to_numeric(w[col], errors="coerce").fillna(0).to_numpy(dtype=float))
        return m

    U = to_matrix("units")
    NR = to_matrix("net_revenue")
    PCT = to_matrix("pct_sold_at_sale")

    first_idx = np.full(n_s, n_w)
    np.minimum.at(first_idx, si, wi)

    # ---- sales history ------------------------------------------------------------------
    lag1, lag2, lag3 = _shift(U, 1), _shift(U, 2), _shift(U, 3)
    d1 = U - lag1
    d2 = d1 - _shift(d1, 1)
    avg4, avg8 = _rolling_mean(U, 4), _rolling_mean(U, 8)

    pos = np.arange(n_w)[None, :]
    last_sale = np.maximum.accumulate(np.where(U > 0, pos, -1), axis=1)
    since_last = np.where(last_sale >= 0, pos - last_sale, 26).clip(max=26)
    since_first = np.maximum(pos - first_idx[:, None], 0)

    # ---- catalogue / price --------------------------------------------------------------
    prod_master = prod_df.drop_duplicates("SKU")
    prod = prod_master.set_index("SKU").reindex(skus)
    pvp = pd.to_numeric(prod.get("PVP (€)"), errors="coerce").to_numpy(dtype=float)
    cost = pd.to_numeric(prod.get("Coste unitario (€)"), errors="coerce").to_numpy(dtype=float)
    list_rev = pvp[:, None] * U
    if settings.PVP_INCLUDES_VAT:                 # net_revenue is net of VAT, so compare it with the net list price
        list_rev = list_rev / (1 + settings.VAT_RATE)
    with np.errstate(divide="ignore", invalid="ignore"):
        discount = np.where((U > 0) & (list_rev > 0), 1.0 - NR / list_rev, 0.0)
    discount = np.clip(np.nan_to_num(discount), 0.0, 1.0)

    # ---- influencers --------------------------------------------------------------------
    inf_mats = {c: np.zeros((n_s, n_w)) for c in C.INFLUENCER_COLUMNS}
    if influencer_weekly is not None and not influencer_weekly.empty:
        iw = influencer_weekly
        a = skus.get_indexer(iw["SKU"])
        b = weeks.get_indexer(pd.to_datetime(iw["week_start"]).dt.normalize())
        ok = (a >= 0) & (b >= 0)
        for c in C.INFLUENCER_COLUMNS:
            inf_mats[c][a[ok], b[ok]] = iw[c].to_numpy(dtype=float)[ok]

    # ---- product level (all SKUs of the same Producto) ----------------------------------------
    producto = prod["Producto"].astype("object").fillna("(unknown)").to_numpy()
    p_codes, p_names = pd.factorize(producto)
    p_names = pd.Index(p_names)

    def product_sum(m):
        out = np.zeros((len(p_names), m.shape[1]))
        np.add.at(out, p_codes, m)
        return out[p_codes]

    P_U = product_sum(U)                       # product total, repeated on every SKU row of that product
    P_avg4, P_avg8 = _rolling_mean(P_U, 4), _rolling_mean(P_U, 8)

    # Influencer mentions for the whole product. Summed over every SKU of the catalogue (not only the SKUs
    # that have sold so far), so the value at a given week never depends on later sales.
    P_inf5 = np.zeros((len(p_names), n_w))
    if influencer_weekly is not None and not influencer_weekly.empty:
        iw = influencer_weekly[["SKU", "week_start", "influencer_mentions_past_5_weeks_total"]].copy()
        iw["Producto"] = iw["SKU"].map(prod_master.set_index("SKU")["Producto"])
        pi = p_names.get_indexer(iw["Producto"])
        wj = weeks.get_indexer(pd.to_datetime(iw["week_start"]).dt.normalize())
        ok = (pi >= 0) & (wj >= 0)
        np.add.at(P_inf5, (pi[ok], wj[ok]), iw["influencer_mentions_past_5_weeks_total"].to_numpy(float)[ok])
    P_inf5 = P_inf5[p_codes]
    with np.errstate(divide="ignore", invalid="ignore"):
        share8 = np.where(P_avg8 > 0, avg8 / P_avg8, 0.0)

    # ---- static codes ---------------------------------------------------------------------
    # category codes come from the whole product master, so they do not change when new SKUs start selling
    def code_for(col):
        master = prod_master[col].astype("object")
        return _cat_codes(prod[col].astype("object"), {v: i for i, v in enumerate(sorted(master.dropna().unique()))})[0]

    cat_code, sub_code, sec_code = code_for("Categoría"), code_for("Subcategoría"), code_for("Sección")
    size_map = {s: i for i, s in enumerate(C.SIZE_ORDER)}
    size_code = prod["Talla"].astype("object").map(size_map).fillna(-1).astype(int)
    drop_year, drop_number = _parse_drop(prod["Drop"])
    with np.errstate(divide="ignore", invalid="ignore"):
        cost_ratio = np.where(pvp > 0, cost / pvp, np.nan)

    def rep(arr):  # static per-SKU value -> matrix
        return np.repeat(np.asarray(arr, dtype=float)[:, None], n_w, axis=1)

    basket_cols = _basket_features(skus, prod_master, U, basket, n_w)

    cols = {
        **basket_cols,
        "units_current_week": U, "units_1w_ago": lag1, "units_2w_ago": lag2, "units_3w_ago": lag3,
        "units_avg_4w": avg4, "units_avg_8w": avg8,
        "first_derivative": d1, "second_derivative": d2,
        "weeks_since_last_sale": since_last, "weeks_since_first_sale": since_first,
        "pct_sold_at_sale": PCT, "discount_pct": discount,
        "price_pvp": rep(pvp), "cost_to_price_ratio": rep(cost_ratio),
        **inf_mats,
        "product_units_current_week": P_U, "product_units_avg_4w": P_avg4,
        "product_influencer_past_5_weeks_total": P_inf5, "sku_share_of_product_8w": share8,
        "category_code": rep(cat_code), "subcategory_code": rep(sub_code), "section_code": rep(sec_code),
        "size_code": rep(size_code), "drop_year": rep(drop_year), "drop_number": rep(drop_number),
    }

    keep = pos >= first_idx[:, None]                       # rows only from the SKU's first sale on
    panel = pd.DataFrame({
        "SKU": np.repeat(skus.to_numpy(), n_w)[keep.ravel()],
        "Producto": np.repeat(producto, n_w)[keep.ravel()],
        "week_start": np.tile(weeks.to_numpy(), n_s)[keep.ravel()],
        **{name: m.ravel()[keep.ravel()] for name, m in cols.items()},
    })
    return panel.reset_index(drop=True)


# ---------------------------------------------------------------------------------------------
# Dataset for one horizon
# ---------------------------------------------------------------------------------------------
def make_horizon_dataset(panel: pd.DataFrame, h: int, origin_week: pd.Timestamp) -> pd.DataFrame:
    """Adds, for a horizon of `h` weeks: target_week, season and the target `y` (units in target_week).

    `y` is NaN when the target week is after `origin_week` (those rows are what we forecast).
    """
    origin_week = pd.Timestamp(origin_week).normalize()
    ds = panel.copy()
    ds["target_week"] = ds["week_start"] + pd.Timedelta(weeks=h)
    ds["season"] = season_code(ds["target_week"])
    ds["season_name"] = ds["season"].map(dict(enumerate(C.SEASON_NAMES)))

    units = panel.set_index(["SKU", "week_start"])["units_current_week"]
    key = pd.MultiIndex.from_arrays([ds["SKU"], ds["target_week"]])
    y = units.reindex(key).to_numpy(dtype=float)
    # A SKU's weeks run to the origin, so a missing key means "after the origin" (-> NaN, forecast row)
    ds["y"] = np.where(ds["target_week"] <= origin_week, np.nan_to_num(y, nan=0.0), np.nan)
    return ds
