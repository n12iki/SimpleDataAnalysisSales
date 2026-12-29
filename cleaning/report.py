"""Collects every data issue found while cleaning: what, how many rows, what was done. Used by the GUI, the CLI and Excel."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

import pandas as pd

log = logging.getLogger("cleaning")

FIXED, NOTED, FLAGGED, OK = "Fixed", "Kept & noted", "Flagged / excluded", "Check passed"


@dataclass
class Issue:
    code: str
    sheet: str
    issue: str
    rows: int
    status: str
    treatment: str
    assumption: str = ""


@dataclass
class DataQualityReport:
    issues: list[Issue] = field(default_factory=list)
    details: dict[str, pd.DataFrame] = field(default_factory=dict)   # code -> affected rows
    meta: dict = field(default_factory=dict)                          # rows in/out per sheet, etc.

    def add(self, code, sheet, issue, rows, status, treatment, assumption="", detail: pd.DataFrame | None = None):
        self.issues.append(Issue(code, sheet, issue, int(rows), status, treatment, assumption))
        if detail is not None and len(detail):
            self.details[code] = detail.reset_index(drop=True)
        log.info("[%s] %s | %s rows | %s | %s", code, sheet, rows, status, treatment)

    def to_frame(self) -> pd.DataFrame:
        return pd.DataFrame([i.__dict__ for i in self.issues]).rename(columns={
            "code": "ID", "sheet": "Sheet", "issue": "Issue", "rows": "Rows", "status": "Status",
            "treatment": "What was done", "assumption": "Assumption to confirm"})

    def to_markdown(self) -> str:
        lines = ["# Data quality report", ""]
        m = self.meta
        if m:
            lines += ["| Sheet | Rows in | Rows used |", "|---|---|---|"]
            for sheet, (a, b) in m.get("rows", {}).items():
                lines.append(f"| {sheet} | {a:,} | {b:,} |")
            lines.append("")
        lines += ["| ID | Sheet | Issue | Rows | Status | What was done |", "|---|---|---|---|---|---|"]
        for i in self.issues:
            lines.append(f"| {i.code} | {i.sheet} | {i.issue} | {i.rows:,} | {i.status} | {i.treatment} |")
        asm = [i for i in self.issues if i.assumption]
        if asm:
            lines += ["", "## Assumptions to confirm", ""]
            lines += [f"- **{i.code}** - {i.assumption}" for i in asm]
        return "\n".join(lines)

    def to_excel(self, path: str) -> str:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with pd.ExcelWriter(path, engine="openpyxl", date_format="YYYY-MM-DD", datetime_format="YYYY-MM-DD") as xw:
            self.to_frame().to_excel(xw, sheet_name="Summary", index=False)
            rows = self.meta.get("rows", {})
            if rows:
                pd.DataFrame([(k, a, b) for k, (a, b) in rows.items()],
                             columns=["Sheet", "Rows in", "Rows used"]).to_excel(xw, sheet_name="Row counts", index=False)
            for code, df in self.details.items():
                df.to_excel(xw, sheet_name=f"{code}"[:31], index=False)
            for ws in xw.book.worksheets:
                ws.freeze_panes = "A2"
                for col in ws.columns:
                    width = max(len(str(c.value)) if c.value is not None else 0 for c in list(col)[:200])
                    ws.column_dimensions[col[0].column_letter].width = min(70, max(10, width + 2))
        return path

    def summary_line(self) -> str:
        fixed = sum(1 for i in self.issues if i.status == FIXED)
        return f"{len(self.issues)} checks - {fixed} fixed, {sum(1 for i in self.issues if i.status == OK)} passed"
