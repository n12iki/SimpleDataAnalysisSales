"""Business assumptions and file locations. Everything you may want to change lives here.

Nothing in this file depends on the machine: paths are relative to the project folder, so the app runs the same on
Windows, macOS, Linux and inside Docker.
"""
from __future__ import annotations

import os

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------------------------------------------------------
# Folders
# ---------------------------------------------------------------------------------------------------------------
DATA_DIR = os.environ.get("SALES_APP_DATA_DIR", os.path.join(PROJECT_ROOT, "data"))
# Exports live OUTSIDE the container's temporary file system (docker-compose mounts ./exports) so they survive
# closing the app. Override with the SALES_APP_EXPORT_DIR environment variable.
EXPORT_DIR = os.environ.get("SALES_APP_EXPORT_DIR", os.path.join(PROJECT_ROOT, "exports"))
LOG_DIR = os.environ.get("SALES_APP_LOG_DIR", os.path.join(PROJECT_ROOT, "logs"))
HICP_FILE = os.path.join(PROJECT_ROOT, "reference", "hicp_euro_area.csv")

# ---------------------------------------------------------------------------------------------------------------
# Cleaning rules (these replace the old input() / pop-up questions)
# ---------------------------------------------------------------------------------------------------------------
ACCEPTED_MARKETS = ["DE", "ES", "FR", "IT", "NL", "PT", "US"]
DEFAULT_MARKET = "ES"                       # confirmed: a blank market is a Spanish order
MARKET_ALIASES = {"SPAIN": "ES", "ESP": "ES", "ESPAÑA": "ES", "ESPANA": "ES",
                  "GERMANY": "DE", "FRANCE": "FR", "ITALY": "IT", "PORTUGAL": "PT",
                  "NETHERLANDS": "NL", "USA": "US", "UNITED STATES": "US"}
INVALID_MARKET_FALLBACK = DEFAULT_MARKET    # unknown codes that are not in MARKET_ALIASES
PRICE_MISMATCH_POLICY = "use_master"        # "keep_sales" | "use_master"  (currently 0 mismatches in the data)
RETURN_POLICY = "keep_negative"             # returns stay as negative units (reported, not removed)

# Tag families (matched case-insensitively). Order matters: first match wins.
TAG_RULES = [("influencer", "influencer"),   # (substring, family)
             ("special", "special"),
             ("welcome", "welcome")]
WELCOME_COUNTS_AS_SALE = True               # WELCOME10 (a 10% code) is grouped with "sales" in Sales vs Non-sales

# COMPRAS: a PO without a real arrival date uses its estimate. If that estimate is already in the past (<= stock date) the PO is
# overdue: look at the LONGEST delay (real - estimated) that supplier has had. If estimate + longest delay has already passed
# the PO is DROPPED (and listed in the Data Quality report); otherwise estimate + longest delay is the new estimated arrival.
# "supplier_mean_delay" = the older, softer rule (estimate + average delay, nothing is dropped).
OVERDUE_RULE = "supplier_max_delay"
# Unit-less fallback when a supplier has no arrived orders to learn a delay from
OVERDUE_FALLBACK_DELAY_DAYS = 6

# ---------------------------------------------------------------------------------------------------------------
# Money
# ---------------------------------------------------------------------------------------------------------------
# Confirmed (B9): PVP in the sales sheet includes 21% IVA, so "facturacion neta" is shown net of VAT.
PVP_INCLUDES_VAT = True
VAT_RATE = 0.21

# ---------------------------------------------------------------------------------------------------------------
# Inventory / replenishment (Reto 2)
# ---------------------------------------------------------------------------------------------------------------
LEAD_TIME_WEEKS = 6          # order -> arrival (COMPRAS has no order date, so this is an assumption)
COVERAGE_WEEKS = 8           # how many weeks of sales a new order should cover once it has arrived
EXCESS_COVER_WEEKS = 26      # a model is "excess" when stock covers more than this many weeks of demand
STOCKOUT_WEEKS_SHORT = 4     # case statement: stock-out within 4 weeks
STOCKOUT_WEEKS_LONG = 8
STOCKOUT_MIN_DEMAND_UNITS = 0.5   # a SKU is only listed if it is expected to sell at least this many units in the window
DEMAND_LOOKBACK_WEEKS = 4    # derivative method: flat average of the last N weeks
XGB_BLEND_WEIGHT = 1.0       # demand used by the XGBoost proposals = w * XGBoost + (1 - w) * 4-week average

# ---------------------------------------------------------------------------------------------------------------
# What-if scenarios (revenue / net margin of accepting the proposals)
# ---------------------------------------------------------------------------------------------------------------
SCENARIO_WEEKS = LEAD_TIME_WEEKS + COVERAGE_WEEKS     # simulated horizon
PRICE_LOOKBACK_WEEKS = 13    # realised net price per unit = last 13 weeks of the SKU
SALE_DISCOUNT_PCT = 0.30     # discount applied to models that are put on sale (median special line is 30-40%)
SALE_PRICE_ELASTICITY = 2.0  # ASSUMPTION: +2% units per +1% discount  -> uplift = 1 + elasticity * discount
SALE_MIN_CLEARANCE_PCT_PER_WEEK = 0.02   # ASSUMPTION: a model on sale sells at least 2% of its stock per week

# ---------------------------------------------------------------------------------------------------------------
# Growth / inflation views
# ---------------------------------------------------------------------------------------------------------------
GROWTH_BASES = ("month", "year")   # month = month-to-date vs same dates last year, year = year-to-date

# ---------------------------------------------------------------------------------------------------------------
# Co-sold products (same-day clusters)
# ---------------------------------------------------------------------------------------------------------------
BASKET_LEVEL = "Producto"          # "Producto" (55 products) or "Modelo" (product + colour, 119)
BASKET_MIN_DAYS = 8                # products sold on fewer days than this are left out of the clustering
BASKET_DEFAULT_K = 4               # number of clusters; None = pick the best silhouette automatically
BASKET_MIN_CLUSTER_SIZE = 3

# ---------------------------------------------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------------------------------------------
EXPORT_MAX_SERIES_PER_CHART = 12   # in "export everything" charts show at most this many products/models

# ---------------------------------------------------------------------------------------------------------------
# Scheduled run / alerts (run_weekly.py)
# ---------------------------------------------------------------------------------------------------------------
ALERT_EMAIL_TO = os.environ.get("SALES_APP_ALERT_TO", "")            # comma separated
ALERT_SMTP_HOST = os.environ.get("SALES_APP_SMTP_HOST", "")
ALERT_SMTP_PORT = int(os.environ.get("SALES_APP_SMTP_PORT", "587"))
ALERT_SMTP_USER = os.environ.get("SALES_APP_SMTP_USER", "")
ALERT_SMTP_PASSWORD = os.environ.get("SALES_APP_SMTP_PASSWORD", "")
ALERT_WEBHOOK_URL = os.environ.get("SALES_APP_ALERT_WEBHOOK", "")    # Slack / Teams compatible incoming webhook

# ---------------------------------------------------------------------------------------------------------------
# Misc
# ---------------------------------------------------------------------------------------------------------------
BASKET_FEATURES_ENABLED = True     # co-sold product features inside XGBoost (no measurable accuracy gain on the current data)
# What the dashboard tells the user when it reports where exports were saved (Docker sets this to the host folder name)
EXPORT_HINT = os.environ.get("SALES_APP_EXPORT_HINT", EXPORT_DIR)
