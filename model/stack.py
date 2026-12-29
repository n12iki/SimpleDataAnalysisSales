"""Stacking: the 1-week model's forecast as an input to the longer-horizon model.

For training rows the 1-week forecast must be *out of fold*. A forecast made by a model that had already
seen the row's own outcome would look far better than it can at inference time, and the 8-week model would
learn to trust it too much. So the 1-week model is refit with forward chaining: the forecast for each block of
weeks comes from a model trained only on earlier weeks (the same way it would have been used live). Rows from
the first weeks have no earlier data; they are used to train the 1-week model but not the 8-week model.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as C
from .train import fit_model, predict_units


def add_next_week_feature(ds: pd.DataFrame, ds1: pd.DataFrame, cutoff: pd.Timestamp, features1: list,
                          params: dict | None = None, final_model=None,
                          final_cutoff: pd.Timestamp | None = None) -> pd.DataFrame:
    """Return `ds` with column STACK_FEATURE = 1-week forecast made at each row's origin week.

    Only labels known at `cutoff` (1-week targets with target_week <= cutoff) are used.
    Rows with origin <= cutoff - 1 week: out-of-fold forecast (NaN for the first STACK_MIN_WEEKS weeks).
    Rows after that (the back-test window / the forecast week): forecast of one model fit on all labels <= cutoff.
    `final_model` lets the caller hand over the already-fitted 1-week model when cutoff == final_cutoff.
    """
    cutoff = pd.Timestamp(cutoff).normalize()
    lab1 = ds1[ds1["y"].notna() & (ds1["target_week"] <= cutoff)]
    origins = np.sort(lab1["week_start"].unique())
    if len(origins) <= C.STACK_MIN_WEEKS + 1:
        raise ValueError("Not enough history to build the 1-week forecast feature.")

    if final_model is not None and final_cutoff is not None and cutoff == pd.Timestamp(final_cutoff).normalize():
        full = final_model
    else:
        full, _ = fit_model(lab1, 1, features1, params)

    key = pd.MultiIndex.from_arrays([ds1["SKU"], ds1["week_start"]])
    out = pd.Series(np.nan, index=key)

    for i in range(C.STACK_MIN_WEEKS, len(origins), C.STACK_BLOCK_WEEKS):
        block = origins[i:i + C.STACK_BLOCK_WEEKS]
        train = lab1[lab1["week_start"] < block[0]]               # every label here is older than the block
        rows = lab1[lab1["week_start"].isin(block)]
        model, _ = fit_model(train, 1, features1, params)         # tree count also chosen from older data only
        out.loc[pd.MultiIndex.from_arrays([rows["SKU"], rows["week_start"]])] = predict_units(model, rows, features1)

    later = ds1[ds1["week_start"] > origins[-1]]
    if len(later):
        out.loc[pd.MultiIndex.from_arrays([later["SKU"], later["week_start"]])] = predict_units(full, later, features1)

    result = ds.copy()
    result[C.STACK_FEATURE] = out.reindex(pd.MultiIndex.from_arrays([ds["SKU"], ds["week_start"]])).to_numpy()
    return result
