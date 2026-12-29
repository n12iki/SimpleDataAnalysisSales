import os
import sys
import warnings

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
warnings.filterwarnings("ignore")

CANDIDATES = [os.environ.get("SALES_APP_TEST_WORKBOOK", ""), "data/EME_Caso_Practico_Datos_1.xlsx",
              "/mnt/user-data/uploads/EME_Caso_Practico_Datos_1.xlsx"]


@pytest.fixture(scope="session")
def workbook():
    for p in CANDIDATES:
        if p and os.path.exists(p):
            return p
    pytest.skip("workbook not available (set SALES_APP_TEST_WORKBOOK)")


@pytest.fixture(scope="session")
def clean(workbook):
    from cleaning.data_cleaning import clean_workbook
    return clean_workbook(workbook)


@pytest.fixture(scope="session")
def results(clean):
    from analysis.orchestrator import run_full_analysis
    return run_full_analysis(clean, "09-11-2025", True, run_xgboost=True)
