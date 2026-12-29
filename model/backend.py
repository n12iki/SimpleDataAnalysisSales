"""Thin wrapper around xgboost so the rest of the package fails with a clear message if it is missing."""
from __future__ import annotations


class XGBoostNotInstalled(ImportError):
    pass


def get_xgboost():
    try:
        import xgboost as xgb
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise XGBoostNotInstalled(
            "The 'xgboost' package is not installed. Install it with:  pip install xgboost  "
            "(it is listed in requirements.txt; rebuild the Docker image if you use Docker)."
        ) from exc
    return xgb


def xgboost_version() -> str:
    try:
        return get_xgboost().__version__
    except XGBoostNotInstalled:
        return "not installed"
