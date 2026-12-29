"""Non-interactive loading + cleaning, for running the model from the command line.

Uses exactly the same cleaning (and the same rules in settings.py) as the dashboard."""
from __future__ import annotations

from cleaning.data_cleaning import clean_workbook


def load_clean_frames(path: str, default_country: str | None = None) -> dict:
    return clean_workbook(path)
