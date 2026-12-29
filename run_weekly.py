"""Scheduled, no-GUI run: clean -> analyse -> export everything. Sends an alert if anything fails.

    python run_weekly.py --workbook auto                       # newest workbook in the data folder, last complete week
    python run_weekly.py --workbook data/EME.xlsx --date 09-11-2025 --no-xgboost

Schedule it (see README):  Windows Task Scheduler / cron / `docker compose --profile weekly run --rm weekly`.
Exit code 0 = ok, 1 = failed (an alert was sent and logs/LAST_FAILURE.txt written), 2 = finished with partial errors.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import smtplib
import sys
import traceback
import urllib.request
from datetime import datetime, timedelta
from email.message import EmailMessage

import pandas as pd

import settings as S

log = logging.getLogger("weekly")


def newest_workbook() -> str:
    files = [os.path.join(S.DATA_DIR, f) for f in os.listdir(S.DATA_DIR)
             if f.lower().endswith((".xlsx", ".xlsb", ".xls")) and not f.startswith("~$")] if os.path.isdir(S.DATA_DIR) else []
    if not files:
        raise FileNotFoundError(f"No Excel workbook found in {S.DATA_DIR}")
    return max(files, key=os.path.getmtime)


def last_complete_sunday(clean: dict) -> str:
    last = pd.Timestamp(clean["sales"]["Fecha"].max()).normalize()
    sunday = last if last.dayofweek == 6 else last - pd.Timedelta(days=last.dayofweek + 1)
    return f"{sunday:%d-%m-%Y}"


def send_alert(subject: str, body: str) -> list[str]:
    """E-mail (SMTP) and/or webhook (Slack / Teams style). Returns what was used; always logs."""
    used = []
    log.error("ALERT: %s\n%s", subject, body)
    if S.ALERT_SMTP_HOST and S.ALERT_EMAIL_TO:
        try:
            msg = EmailMessage()
            msg["Subject"], msg["From"], msg["To"] = subject, S.ALERT_SMTP_USER or "sales-app@localhost", S.ALERT_EMAIL_TO
            msg.set_content(body)
            with smtplib.SMTP(S.ALERT_SMTP_HOST, S.ALERT_SMTP_PORT, timeout=30) as smtp:
                smtp.starttls()
                if S.ALERT_SMTP_USER:
                    smtp.login(S.ALERT_SMTP_USER, S.ALERT_SMTP_PASSWORD)
                smtp.send_message(msg)
            used.append("email")
        except Exception:
            log.exception("could not send the alert e-mail")
    if S.ALERT_WEBHOOK_URL:
        try:
            req = urllib.request.Request(S.ALERT_WEBHOOK_URL, data=json.dumps({"text": f"*{subject}*\n{body[:3500]}"}).encode(),
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=30).read()
            used.append("webhook")
        except Exception:
            log.exception("could not call the alert webhook")
    return used


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workbook", default="auto")
    ap.add_argument("--date", default="auto", help="DD-MM-YYYY inside the week to analyse, or 'auto' = last complete week in the data")
    ap.add_argument("--no-xgboost", action="store_true")
    ap.add_argument("--out", default=S.EXPORT_DIR)
    a = ap.parse_args(argv)

    os.makedirs(S.LOG_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    logfile = os.path.join(S.LOG_DIR, f"weekly_{stamp}.log")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", force=True,
                        handlers=[logging.FileHandler(logfile, encoding="utf-8"), logging.StreamHandler()])
    try:
        from analysis.orchestrator import run_full_analysis
        from cleaning.data_cleaning import clean_workbook
        from reporting import bundles as B
        from reporting import writer as W

        path = newest_workbook() if a.workbook == "auto" else a.workbook
        log.info("workbook: %s", path)
        clean = clean_workbook(path)
        date = last_complete_sunday(clean) if a.date == "auto" else a.date
        log.info("reference date: %s", date)
        res = run_full_analysis(clean, date, True, progress=log.info, run_xgboost=not a.no_xgboost)

        edits = None
        autosave = os.path.join(S.EXPORT_DIR, "_autosave", f"proposal_edits_{res['weeks']['current_start']:%Y-%m-%d}.json")
        if os.path.exists(autosave):
            edits = pd.read_json(autosave, orient="records")
        out = W.export_sections(res, B.build_everything(res, edits), "weekly run", root=a.out, progress=lambda i, n, m: log.info("export %s/%s %s", i, n, m))
        md = os.path.join(out["folder"], "00 Data Quality", "data_quality_report.md")
        os.makedirs(os.path.dirname(md), exist_ok=True)
        with open(md, "w", encoding="utf-8") as fh:
            fh.write(res["report"].to_markdown())

        with open(os.path.join(S.LOG_DIR, "last_success.json"), "w") as fh:
            json.dump({"finished": datetime.now().isoformat(timespec="seconds"), "workbook": path, "week": date, "exports": out["folder"]}, fh)
        if res["errors"]:
            send_alert("Sales analysis finished with PARTIAL errors", "\n".join(res["errors"]) + f"\n\nLog: {logfile}")
            return 2
        log.info("OK - %s files in %s", len(out["files"]), out["folder"])
        return 0
    except Exception as exc:
        tb = traceback.format_exc()
        with open(os.path.join(S.LOG_DIR, "LAST_FAILURE.txt"), "w", encoding="utf-8") as fh:
            fh.write(f"{datetime.now():%Y-%m-%d %H:%M}\n{tb}")
        send_alert(f"Sales analysis FAILED: {type(exc).__name__}: {exc}", f"{tb}\n\nLog: {logfile}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
