# Sales & Inventory Analysis

Tk dashboard (runs natively or in Docker) + a headless weekly job. The original Excel workbook is **never modified**:
every fix is applied in memory on each run, listed in the **Data Quality** tab, and exportable to Excel.

## Run it
**Docker (browser, no Python needed)** - see "Docker" below.  **Without Docker (recommended for the demo - no Docker Desktop needed):**

    pip install -r requirements.txt
    python gui_app.py                                   # window opens; Browse... -> your workbook
    python gui_app.py --workbook data/EME.xlsx --date 09-11-2025 --autorun

Backup for the demo: keep a short screen recording of the run (Docker Desktop can fail on a presenter's machine).

## Tabs (each has a "What to decide" box and an **Export this tab** button)
| Tab | What it shows |
|---|---|
| Quality | every data issue found, rows affected, what was done, assumptions to confirm; click a row for the full text |
| Weekly | current vs previous vs last year, **last year x growth** (month-to-date and year-to-date), same figures in **constant euros** (euro-area HICP), charts; **Sales vs Non-sales** comparison (influencers excluded) |
| Distribution | by market / section / category and by price bucket: full price, special, WELCOME10 |
| Best / Worst | top 10 **models (Producto + Color)**; worst includes models with stock and no sales; weekly **and** cumulative sell-through; rank worst by weeks of cover or sell-through |
| Running Low | stock-outs in the next **4** (or 8) weeks, **most urgent first**, in three groups: **Will run out** (has stock, no order lands in the window), **Already out of stock** (0 today, nothing landing) and **Keep watch** (an order lands inside the window - flagged if the SKU is out *before* it lands). Demand = XGBoost forecast or 4-week average; by market |
| Excess | models with more than 26 weeks of cover (model level) |
| Proposals | order proposals from derivatives and from XGBoost, a comparison, and sale proposals; **editable** Adjusted units / Approved / Comment grouped by model with sizes (auto-saved) |
| What-if | revenue and net margin of: no action / accept XGBoost orders / accept XGBoost sale proposals / both |
| Co-sold | products sold on the same days: clusters, pairs, heatmap, dendrogram |
| XGB Forecast, SHAP, XGB vs Deriv. | the XGBoost model: forecasts for **next week, in 4, 8 and 14 weeks** (14 = 6 weeks lead time + 8 weeks coverage), also using the co-sold features |

### Exports (they stay on disk after the app closes)
`Export this tab` writes your **selected** view (`Selected - ...` folder) and, automatically, every other option of that tab.
`Export everything` writes all tabs. Layout:

    exports/week_2025-11-03/<tab>/<option>/<name>.xlsx      tables + a "Charts" sheet with the charts embedded
    exports/week_2025-11-03/<tab>/<option>/<name> - <chart>.png

In Docker, `./exports` and `./logs` are mounted next to `docker-compose.yml`, so files survive the container.

## Weekly scheduled run + alerts (no GUI)

    python run_weekly.py --workbook auto --date auto        # newest workbook in data/, last complete week
    docker compose --profile weekly run --rm weekly

Exit code 0 = ok, 2 = finished with partial errors, 1 = failed. On 1 and 2 an alert is sent (e-mail via SMTP and/or a Slack/Teams webhook,
configured with environment variables or an `alerts.env` file: `SALES_APP_ALERT_TO`, `SALES_APP_SMTP_HOST`, `SALES_APP_SMTP_PORT`,
`SALES_APP_SMTP_USER`, `SALES_APP_SMTP_PASSWORD`, `SALES_APP_ALERT_WEBHOOK`), `logs/LAST_FAILURE.txt` is written and `logs/last_success.json`
is updated after every good run (monitor its age to catch a job that did not run at all).
Schedule: Windows Task Scheduler -> `python C:\path\run_weekly.py` every Monday 07:00; Linux/macOS cron: `0 7 * * 1 cd /path && python run_weekly.py`.

## Purchase orders that never arrived
A COMPRAS line with no real arrival date uses its estimate. If that estimate is already in the past, the app looks at the longest delay that
supplier has ever had: if estimate + longest delay has also passed, the line is **dropped** (neither received nor pending) and listed in the
Data Quality report (A8b); otherwise estimate + longest delay is its new estimated arrival. (`OVERDUE_RULE` in `settings.py`.)

## Rules and assumptions: `settings.py`
All cleaning decisions are rules there (market aliases, blank market -> ES, tag families, price-mismatch policy, overdue purchase orders),
not pop-ups. The ones that change the numbers: `PVP_INCLUDES_VAT` / `VAT_RATE` (net revenue is net of 21% IVA), `LEAD_TIME_WEEKS` (6) and
`COVERAGE_WEEKS` (8) for order proposals, `EXCESS_COVER_WEEKS` (26), the sale scenario (`SALE_DISCOUNT_PCT`, `SALE_PRICE_ELASTICITY`,
`SALE_MIN_CLEARANCE_PCT_PER_WEEK` - assumptions, not measured), `BASKET_DEFAULT_K`, `BASKET_FEATURES_ENABLED`.
Inflation data: `reference/hicp_euro_area.csv` (Eurostat euro-area HICP, replaceable - see `reference/README.txt`).

## How it works in production
See `docs/PRODUCTION_SCHEME.md` (data sources, schedule, human review, failure handling).

## Tests

    pip install pytest && python -m pytest tests -q        # needs the workbook in data/ or SALES_APP_TEST_WORKBOOK

## Docker
**Brand-new computer? Read `START HERE - Install.txt`.** One installer per system sets up Docker (and the virtual
machine it needs) plus the app, on a machine that has nothing installed:

| System | Run once | Start later |
|---|---|---|
| Windows 10/11 | `Install-Windows.bat` (turns on WSL 2, installs Docker Desktop, may restart once and continues by itself) | Desktop icon / `Launch Sales Analysis.bat` |
| macOS | `Install-Mac.command` (installs Docker Desktop) | Desktop icon / `Launch Sales Analysis.command` |
| Linux | `bash Install-Linux.sh` (installs Docker Engine via get.docker.com) | applications menu / `./launch.sh` |

All libraries (Tk, the Python packages, the OpenMP runtime XGBoost needs, fonts, the virtual screen) are installed
**inside the Docker image** (`Dockerfile`); nothing but Docker is installed on the host. The build fails with a clear
message if any library is missing.

Already have Docker? Skip the installers: copy your Excel file into `data/` and run the launcher, or open
http://localhost:6080 and click Browse.... Closing the dashboard stops the container. The container only listens on 127.0.0.1.
Installer helpers live in `installer/`; install logs are written to `logs/`.

## XGBoost forecast (folder `model/`)
Three extra dashboard tabs: **XGBoost Forecast**, **SHAP Values**, **XGBoost vs Derivatives**
(the original six tabs are unchanged). If `xgboost` is missing the new tabs say so and the rest still works.

- Predicts units sold per SKU **next week** and **in 8 weeks** (the single week 8 weeks ahead). Forecasts are shown
  per **SKU** or per **Producto** (sum of its SKUs) - pick the level and the items in each tab.
- The forecast tab shows the existing derivative forecast next to the XGBoost one.
- Features: first/second derivative, last weeks' units, influencer mentions (that week + rolling 1-5 weeks), pricing/promo,
  product context, catalogue, and **season** of the week being predicted. No date is used.
- The 8-week model also receives the 1-week model's forecast as an input. During training that value is always
  *out of fold* (from a model that had not seen that week), so it behaves the same as at forecast time.
- Accuracy is back-tested on the last 8 weeks with a model trained only on earlier data, and compared with the derivative method.
- SHAP values are computed by XGBoost itself (`pred_contribs`).

Command line (also writes `model/outputs/xgboost_results.xlsx` with one tab per table, incl. the weekly influencer table):

    python -m model.run_model data/EME_Caso_Practico_Datos_1.xlsx --target-date 09-11-2025

Settings (horizons, features, hyper-parameters, back-test length) are in `model/config.py`.
