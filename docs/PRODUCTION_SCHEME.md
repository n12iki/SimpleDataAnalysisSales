# How the weekly replenishment proposal works in production (Reto 2)

```
 ERP / WMS / e-commerce                       Excel export (today)  ->  database or API (production)
 ┌───────────────────────────┐   every Monday 06:00 (before the meeting)
 │ VENTAS  PRODUCTO  STOCK   │──────────────┐
 │ COMPRAS (open POs)        │              ▼
 └───────────────────────────┘     run_weekly.py  (cron / Task Scheduler / `docker compose --profile weekly run weekly`)
                                     1 clean   rules in settings.py, every fix logged in the Data Quality report
                                     2 forecast XGBoost: next week, 4, 8 and 14 weeks (14 = 6 lead + 8 cover) per SKU
                                     3 order    max(0, weekly demand x (6 + 8) - stock - pending POs), per SKU, grouped by model + sizes
                                     4 stock-outs  will run out / already out / keep watch (an order is landing), most urgent first
                                     5 export   exports/week_<monday>/...  (Excel with charts + PNG)  +  logs/last_success.json
                                              │
                                              ▼
              PURCHASING REVIEW (human in the loop)  - opens the Proposals workbook / dashboard tab
              edits "Adjusted units", ticks "Approved", writes a comment  (autosaved)
                                              │
                                              ▼
                      approved lines -> purchase orders in the ERP (manual today; an API push once the lines are trusted)
```

**Where the data comes from.** Today one Excel workbook with the four sheets (VENTAS, PRODUCTO, STOCK, COMPRAS). In production the same four tables are
read from the ERP/WMS (read-only database user or nightly CSV drop into `data/`); nothing else in the pipeline changes because cleaning reads the same columns.

**How often.** Weekly, Monday early morning, so the proposal is ready for the weekly purchasing meeting. The job takes about 1-2 minutes. Stock-outs are
worth a lighter daily run later (same code, `--no-xgboost`).

**Where a person intervenes.**
1. Purchasing reviews every proposed line: adjust the units, approve, comment. Nothing is ordered automatically.
2. Someone confirms the open points in the Data Quality report (assumptions listed there) when the data or the business rules change.
3. Orders that never arrived are *dropped* by rule (estimate + the supplier's longest delay already passed): a person should confirm cancelled ones with the supplier.

**What happens if it fails.**
- Any exception: exit code 1, an alert (e-mail and/or Slack/Teams webhook) with the error and the log path, `logs/LAST_FAILURE.txt` is written.
- XGBoost or one view fails but the rest works: exit code 2, partial alert, the proposals still run from the 4-week average.
- The job did not run at all: `logs/last_success.json` gets stale - monitor its age (alert if older than 8 days).
- Bad input (a sheet missing, wrong columns): the run stops before producing anything and says which sheet; the previous week's exports stay untouched.
- The previous proposal is never overwritten by a failed run; the human edits are autosaved and re-applied to the next export of the same week.

**Known limits** (said openly): COMPRAS has no order date, so supplier lead time is a configured 6 weeks; demand at single-SKU level is noisy (see the back-test
in the XGBoost tabs) so SKU-size splits deserve the review step; the sale-scenario uplift is an assumption, not measured.
