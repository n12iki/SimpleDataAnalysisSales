"""Settings for the XGBoost demand model. Everything you are likely to tune lives here."""
from __future__ import annotations

# --------------------------------------------------------------------------------------
# What is predicted
# --------------------------------------------------------------------------------------
# Units sold per SKU in the week that starts `h` weeks after the forecast week.
#   1 -> "next week"   4 -> "in 4 weeks"   8 -> "in 8 weeks"   14 -> "in 14 weeks" (= 6 weeks lead time + 8 weeks coverage)
# One model is trained per horizon. The order proposals interpolate between these points week by week.
import settings as _S

HORIZONS = tuple(sorted({1, 4, 8, _S.LEAD_TIME_WEEKS + _S.COVERAGE_WEEKS}))


def horizon_key(h: int) -> str:
    return "next_week" if h == 1 else f"in_{h}_weeks"


def horizon_label(h: int) -> str:
    return "Next week" if h == 1 else f"In {h} weeks"


# --------------------------------------------------------------------------------------
# Season (replaces the date: the model never sees a date, only the season of the week it predicts)
# --------------------------------------------------------------------------------------
SEASON_NAMES = ["Winter", "Spring", "Summer", "Autumn"]          # code 0..3 in the model
MONTH_TO_SEASON = {12: "Winter", 1: "Winter", 2: "Winter",
                   3: "Spring", 4: "Spring", 5: "Spring",
                   6: "Summer", 7: "Summer", 8: "Summer",
                   9: "Autumn", 10: "Autumn", 11: "Autumn"}      # northern hemisphere

# --------------------------------------------------------------------------------------
# Features
# --------------------------------------------------------------------------------------
INFLUENCER_COLUMNS = ["influencer_mentions_specific_week"] + [
    f"influencer_mentions_past_{w}_weeks_total" for w in range(1, 6)
]

BASKET_COLUMNS = [
    "cluster_code",                          # co-sale cluster of the product (0 = not clustered)
    "cluster_units_current_week",            # units this week of the OTHER products of the same cluster
    "cluster_units_avg_4w",                  # ... 4-week average
    "cosale_weighted_units_current_week",    # units of every other product, weighted by how often it sells on the same days
    "top_partner_units_current_week",        # units this week of the product that most often sells on the same days
]

FEATURE_COLUMNS = [
    # recent sales (the "forecast week" is the last full week we know about)
    "units_current_week", "units_1w_ago", "units_2w_ago", "units_3w_ago",
    "units_avg_4w", "units_avg_8w",
    # first and second derivative of weekly units (computed on the continuous weekly series)
    "first_derivative", "second_derivative",
    # life-cycle
    "weeks_since_last_sale", "weeks_since_first_sale",
    # pricing / promotion
    "pct_sold_at_sale", "discount_pct", "price_pvp", "cost_to_price_ratio",
    # influencers: that week + rolling totals for the last 1..5 weeks
    *INFLUENCER_COLUMNS,
    # product-level context (all sizes/colours of the same Producto)
    "product_units_current_week", "product_units_avg_4w",
    "product_influencer_past_5_weeks_total", "sku_share_of_product_8w",
    # products sold on the same days (clusters from analysis/basket.py; computed only from data BEFORE the back-test window)
    *BASKET_COLUMNS,
    # catalogue
    "category_code", "subcategory_code", "section_code", "size_code", "drop_year", "drop_number",
    # season of the week being predicted
    "season",
]

# --------------------------------------------------------------------------------------
# Stacking: longer horizons also receive the 1-week model's forecast as a feature
# --------------------------------------------------------------------------------------
STACK_ENABLED = True
STACK_FEATURE = "next_week_forecast"   # the 1-week model's forecast for the week after the forecast week
STACK_MIN_WEEKS = 20                   # first origin weeks only used to train the 1-week model (no out-of-fold value yet)
STACK_BLOCK_WEEKS = 8                  # the 1-week model is refit every N weeks (forward chaining)


def features_for(h: int, stacked: bool = True) -> list:
    """Feature list of the model for horizon h."""
    return list(FEATURE_COLUMNS) + ([STACK_FEATURE] if (stacked and STACK_ENABLED and h != 1) else [])


SIZE_ORDER = ["XS", "S", "M", "L", "XL", "XXL", "U"]  # U = one size

# --------------------------------------------------------------------------------------
# Training / evaluation
# --------------------------------------------------------------------------------------
TEST_WEEKS = 8             # back-test window: the last 8 weeks that have actual sales
VAL_WEEKS = 8              # inner window used only to pick the number of trees (early stopping)
EARLY_STOPPING_ROUNDS = 30
MIN_TREES = 25
SHAP_SAMPLE_ROWS = 4000    # rows used for the global SHAP summary
SHAP_HISTORY_WEEKS = 26    # ... drawn from the most recent N weeks of training rows
HISTORY_WEEKS_KEPT = 26    # weekly history kept for the line plots

XGB_PARAMS = dict(
    objective="reg:squarederror",   # SHAP values are then in units sold. "count:poisson" also works (log scale).
    n_estimators=600,               # upper bound; early stopping picks the real number
    learning_rate=0.05,
    max_depth=4,
    min_child_weight=3,
    subsample=0.8,
    colsample_bytree=0.8,
    reg_lambda=5.0,
    tree_method="hist",
    random_state=42,
)
