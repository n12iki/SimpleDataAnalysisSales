import numpy as np
import pandas as pd

import settings as S
from analysis import proposals as PR
from analysis.growth_inflation import add_real_values, comparison_table, growth_factors, load_hicp
from analysis.sales_analysis import get_week_boundaries


def _lines():
    """Two years of one line per day; this year sells 2x last year, price stays equal."""
    days = pd.date_range("2024-01-01", "2025-11-09")
    units = np.where(days.year == 2024, 1, 2)
    return pd.DataFrame({"Fecha": days, "Unidades": units, "net_revenue": units * 10.0, "margin": units * 6.0})


def test_growth_adjusted_last_year_matches_current_when_growth_is_the_only_difference():
    full = add_real_values(_lines(), pd.Timestamp("2025-11-09"))
    weeks = get_week_boundaries("09-11-2025", True)
    table, gf = comparison_table(full, weeks)
    row = table.set_index("Period")
    assert np.isclose(gf.loc[gf["Basis"] == "Month to date", "Unidades"].iloc[0], 2.0)
    assert np.isclose(row.loc["Last Year x Growth (Month to date)", "Units Sold"], row.loc["Current Week", "Units Sold"])
    assert np.isclose(row.loc["Last Year x Growth (Year to date)", "Net Revenue (€)"], row.loc["Current Week", "Net Revenue (€)"], rtol=0.02)


def test_inflation_restates_old_euros_upwards():
    h = load_hicp()
    full = add_real_values(_lines(), pd.Timestamp("2025-11-09"), h)
    old = full[full["Fecha"] == "2024-01-15"].iloc[0]
    assert old["net_revenue_real"] > old["net_revenue"]                      # prices rose since Jan 2024
    assert np.isclose(old["inflation_factor"], h[pd.Timestamp("2025-11-01")] / h[pd.Timestamp("2024-01-01")])
    new = full[full["Fecha"] == "2025-11-05"].iloc[0]
    assert np.isclose(new["inflation_factor"], 1.0)


def test_order_formula():
    state = pd.DataFrame({"SKU": ["A", "B", "C"], "Modelo": ["M"] * 3, "Producto": ["P"] * 3, "Color": ["C"] * 3, "Talla": ["S", "M", "L"],
                          "stock": [10.0, 500.0, 0.0], "unit_cost": [5.0, 5.0, 5.0]})
    H = S.LEAD_TIME_WEEKS + S.COVERAGE_WEEKS
    for k in range(H):
        state[f"pend_w{k + 1}"] = 0.0
    state.loc[0, "pend_w3"] = 20.0
    demand = np.tile(np.array([[5.0], [5.0], [0.0]]), (1, H))
    out = PR.order_proposals(state, demand, "derivative").set_index("SKU")
    assert out.loc["A", "Proposed units"] == int(np.ceil(5 * H - 10 - 20))        # demand x (6+8) - stock - pending
    assert out.loc["B", "Proposed units"] == 0 and out.loc["C", "Proposed units"] == 0


def test_xgboost_demand_is_interpolated_and_flat_after_last_horizon():
    f = pd.DataFrame({"SKU": ["A"], "avg_units_4w": [1.0], "xgb_units_next_week": [2.0], "xgb_units_in_8_weeks": [9.0]})
    d = PR.demand_matrix(f, pd.Series(["A"]), "xgboost", 14)[0]
    assert d[0] == 2.0 and d[7] == 9.0 and d[13] == 9.0 and 2.0 < d[3] < 9.0
