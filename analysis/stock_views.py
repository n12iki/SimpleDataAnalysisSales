"""Tables behind the stock tabs (best / worst models, running low, excess). No GUI code, so the same tables are shown
on screen and written by the export."""
from __future__ import annotations

import numpy as np
import pandas as pd

import settings as S
from analysis.sales_analysis import compute_model_sell_through

MARKET_TOTAL = "Total"


class StockViews:
    """Holds the analysis results and builds every stock table / plot input for any market, mode and horizon."""

    def __init__(self, results: dict):
        self.r = results
        self.c = results["clean"]
        self.prod = self.c["prod"]
        self.weeks = results["weeks"]
        self.lines = results["lines"]
        self._share_cache, self._weekly_cache, self._perf_cache = {}, {}, {}

    # ---- options ---------------------------------------------------------------------------------------------
    @property
    def markets(self) -> list[str]:
        return [MARKET_TOTAL] + sorted(self.lines["Mercado"].dropna().unique().tolist())

    # ---- predictions -------------------------------------------------------------------------------------------
    def pred(self, mode: str = "with_incoming", scenario: str = "with_special_sales") -> pd.DataFrame:
        src = self.r["pred_with_orders"] if mode == "with_incoming" else self.r["pred_no_orders"]
        return src[scenario]["full_predictions"]

    # ---- market slice of the (single) warehouse ----------------------------------------------------------------
    def market_share_by_sku(self, market: str, lookback_weeks: int = 12):
        if market in self._share_cache:
            return self._share_cache[market]
        end = self.weeks["current_end"]
        s = self.lines[(self.lines["Fecha"] < end + pd.Timedelta(days=1))]
        w = s[s["Fecha"] > end - pd.Timedelta(weeks=lookback_weeks)]
        w = w if not w.empty else s
        total = w.groupby("SKU")["Unidades"].sum()
        inm = w[w["Mercado"] == market].groupby("SKU")["Unidades"].sum()
        share = (inm.reindex(total.index).fillna(0.0) / total.where(total > 0)).clip(0.0, 1.0)
        fb = float(inm.sum() / total.sum()) if total.sum() > 0 else 0.0
        self._share_cache[market] = (share, min(max(fb, 0.0), 1.0))
        return self._share_cache[market]

    def weekly_units(self, market: str) -> pd.DataFrame:
        """Real weekly units per SKU (all markets or one)."""
        if market in self._weekly_cache:
            return self._weekly_cache[market]
        d = self.lines if market == MARKET_TOTAL else self.lines[self.lines["Mercado"] == market]
        d = d.assign(week_start=d["Fecha"].dt.normalize() - pd.to_timedelta(d["Fecha"].dt.dayofweek, unit="D"))
        out = d.groupby(["SKU", "week_start"], as_index=False)["Unidades"].sum().rename(columns={"Unidades": "units"})
        self._weekly_cache[market] = out
        return out

    # ---- best / worst models ---------------------------------------------------------------------------------
    def model_perf(self, market: str, scenario: str = "with_special_sales", rank_worst_by: str = "weeks_of_cover") -> dict:
        key = (market, rank_worst_by)
        if key not in self._perf_cache:
            self._perf_cache[key] = compute_model_sell_through(
                self.c["sales_non"], self.c["sales_sale"], self.prod, self.c["stocks"], self.r["target_date"],
                self.r["find_latest_monday"], market=None if market == MARKET_TOTAL else market,
                purchases_df=self.c["purchases"], rank_worst_by=rank_worst_by)
        return self._perf_cache[key][scenario]

    # ---- running low: will run out / keep watch -------------------------------------------------------------------------
    def stockout(self, market: str, basis: str, horizon_weeks: int) -> dict:
        """Priority-ordered tables of the stock-out analysis, optionally limited to the SKUs sold in one market."""
        rep = self.r.get("replenishment") or {}
        by_basis = rep.get("stockout", {})
        if basis not in by_basis:
            basis = "derivative" if "derivative" in by_basis else None
        if basis is None:
            return {}
        res = dict(by_basis[basis][horizon_weeks])
        res["basis"] = basis
        if market != MARKET_TOTAL:
            share, _ = self.market_share_by_sku(market)
            for key, mkey in (("run_sku", "run_model"), ("out_sku", "out_model"), ("watch_sku", "watch_model")):
                d = res[key].copy()
                d = d[d["SKU"].map(share).fillna(0) > 0].reset_index(drop=True) if len(d) else d
                if len(d) and "Priority" in d:
                    d["Priority"] = range(1, len(d) + 1)
                if len(d) and "Order" in d:
                    d["Order"] = range(1, len(d) + 1)
                res[key] = d
                m = res[mkey]
                res[mkey] = m[m["Modelo"].isin(d["Modelo"])].reset_index(drop=True) if len(m) else m
        res["market"] = market
        return res

    def stockout_bases(self) -> list[str]:
        return list((self.r.get("replenishment") or {}).get("stockout", {}))

    # ---- excess (B7: weeks of cover, model level) -------------------------------------------------------------------
    def excess(self, market: str, mode: str) -> pd.DataFrame:
        p = self.pred(mode).copy()
        if market != MARKET_TOTAL:
            share, fb = self.market_share_by_sku(market)
            f = p["SKU"].map(share).fillna(fb).clip(0, 1)
            p["current_stock"] = p["current_stock"] * f
            p["weekly_velocity"] = p["weekly_velocity"] * f
        cost = self.prod.drop_duplicates("SKU").set_index("SKU")["Coste unitario (€)"]
        p["stock_value"] = p["current_stock"] * p["SKU"].map(cost).fillna(0)
        incoming = p["total_incoming_8w"] if "total_incoming_8w" in p else 0
        g = p.groupby("Modelo").agg(Producto=("Producto", "first"), Color=("Color", "first"), SKUs=("SKU", "count"),
                                    Stock=("current_stock", "sum"), Incoming=("total_incoming_8w", "sum"),
                                    velocity=("weekly_velocity", "sum"), value=("stock_value", "sum")).reset_index()
        supply = g["Stock"] + (g["Incoming"] if mode == "with_incoming" else 0)
        g["Weeks of cover"] = np.where(g["velocity"] > 0, np.minimum(supply / np.where(g["velocity"] > 0, g["velocity"], 1), 999), np.where(supply > 0, 999, 0)).round(1)
        g["Excess units"] = np.maximum(0, supply - g["velocity"] * S.EXCESS_COVER_WEEKS).round(0)
        g = g.rename(columns={"velocity": "Weekly sales (4-wk avg)", "value": "Stock value at cost (€)"})
        g["Stock value at cost (€)"] = g["Stock value at cost (€)"].round(2)
        out = g[(g["Weeks of cover"] > S.EXCESS_COVER_WEEKS) & (g["Stock"] > 0)]
        return out.sort_values("Excess units", ascending=False).reset_index(drop=True).round(2)

    def excess_totals(self, market: str = MARKET_TOTAL, mode: str = "with_incoming") -> dict:
        t = self.excess(market, mode)
        return {"models": len(t), "units": float(t["Excess units"].sum()), "value": float(t["Stock value at cost (€)"].sum())}
