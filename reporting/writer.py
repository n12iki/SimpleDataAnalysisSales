"""Writes Sections to disk:  <root>/<run>/<tab>/<option>/<name>.xlsx (+ charts embedded) and <name> - <chart>.png."""
from __future__ import annotations

import io
import json
import logging
import os
import re
from datetime import datetime

import pandas as pd
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import settings as S
from reporting.charts import new_fig

log = logging.getLogger("export")
_BAD = re.compile(r'[\\/:*?"<>|\[\]]')


def safe(name: str, n: int = 120) -> str:
    return _BAD.sub("-", str(name)).strip(" .")[:n] or "item"


def run_folder(results: dict, root: str | None = None) -> str:
    wk = results["weeks"]["current_start"]
    return os.path.join(root or S.EXPORT_DIR, f"week_{pd.Timestamp(wk):%Y-%m-%d}")


def _sheet_name(name: str, used: set) -> str:
    base = _BAD.sub("-", name)[:31] or "Sheet"
    n, i = base, 2
    while n.lower() in used:
        n = f"{base[:28]}_{i}"
        i += 1
    used.add(n.lower())
    return n


def _prep(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    for c in d.columns:
        if pd.api.types.is_float_dtype(d[c]):
            d[c] = d[c].round(3)
        elif pd.api.types.is_datetime64_any_dtype(d[c]):
            d[c] = pd.to_datetime(d[c]).dt.tz_localize(None)
        elif d[c].dtype == object:
            d[c] = d[c].map(lambda x: x.strftime("%Y-%m-%d") if hasattr(x, "strftime") else x)
    return d


def _png(fig_spec) -> bytes:
    fig = new_fig(*fig_spec.size)
    fig_spec.draw(fig)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, bbox_inches="tight", facecolor="white")
    return buf.getvalue()


def write_section(sec, root: str) -> list[str]:
    folder = os.path.join(root, safe(sec.tab), safe(sec.option))
    os.makedirs(folder, exist_ok=True)
    xlsx = os.path.join(folder, f"{safe(sec.name)}.xlsx")
    written = [xlsx]
    pngs = {}
    for cname, spec in sec.figures.items():
        try:
            pngs[cname] = _png(spec)
        except Exception as exc:                      # a broken chart must not lose the tables
            log.exception("chart %s failed", cname)
            pngs[cname] = None
            sec.note += f"  [chart '{cname}' failed: {exc}]"
    for cname, data in pngs.items():
        if data:
            p = os.path.join(folder, f"{safe(sec.name)} - {safe(cname)}.png")
            with open(p, "wb") as fh:
                fh.write(data)
            written.append(p)

    used: set = set()
    with pd.ExcelWriter(xlsx, engine="openpyxl") as xw:
        info = pd.DataFrame({"": [f"Tab: {sec.tab}", f"Option: {sec.option}", f"Created: {datetime.now():%d-%m-%Y %H:%M}",
                                  "", sec.note or ""]})
        info.to_excel(xw, sheet_name=_sheet_name("Info", used), index=False, header=False)
        for sname, df in sec.tables.items():
            if df is None:
                continue
            _prep(pd.DataFrame(df)).to_excel(xw, sheet_name=_sheet_name(sname, used), index=False)
        wb = xw.book
        head_fill = PatternFill("solid", fgColor="2B5C8F")
        for ws in wb.worksheets:
            if ws.title == "Info":
                ws.column_dimensions["A"].width = 120
                ws["A5"].alignment = Alignment(wrap_text=True, vertical="top")
                continue
            ws.freeze_panes = "A2"
            for cell in ws[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = head_fill
                cell.alignment = Alignment(wrap_text=True, vertical="center")
            for col in ws.columns:
                vals = [len(str(c.value)) for c in list(col)[:300] if c.value is not None]
                ws.column_dimensions[get_column_letter(col[0].column)].width = min(48, max(9, (max(vals) if vals else 8) + 2))
        if any(pngs.values()):
            ws = wb.create_sheet("Charts")
            row = 1
            for cname, data in pngs.items():
                if not data:
                    continue
                ws.cell(row=row, column=1, value=cname).font = Font(bold=True, size=12)
                img = XLImage(io.BytesIO(data))
                scale = min(1.0, 1100 / img.width)
                img.width, img.height = img.width * scale, img.height * scale
                ws.add_image(img, f"A{row + 1}")
                row += int(img.height / 20) + 4
    return written


def write_sections(sections, root: str, progress=None) -> list[str]:
    os.makedirs(root, exist_ok=True)
    files = []
    for i, sec in enumerate(sections, 1):
        if progress:
            progress(i, len(sections), f"{sec.tab} / {sec.option}")
        try:
            files += write_section(sec, root)
        except Exception:
            log.exception("export of %s / %s failed", sec.tab, sec.option)
    return files


def write_run_info(results: dict, root: str, files: list[str], label: str) -> str:
    cfg = {k: getattr(S, k) for k in dir(S) if k.isupper() and not k.startswith("ALERT") and isinstance(getattr(S, k), (int, float, str, bool, list, tuple, dict))}
    info = {"export": label, "created": datetime.now().isoformat(timespec="seconds"), "target_week": f"{results['weeks']['current_start']:%d-%m-%Y} - {results['weeks']['current_end']:%d-%m-%Y}",
            "files": len(files), "settings": cfg}
    p = os.path.join(root, "_run_info.json")
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(info, fh, indent=2, default=str, ensure_ascii=False)
    return p


def export_sections(results: dict, sections, label: str, root: str | None = None, progress=None) -> dict:
    """Write sections under exports/week_<monday>/ and return {'folder', 'files'}."""
    base = run_folder(results, root)
    files = write_sections(sections, base, progress)
    files.append(write_run_info(results, base, files, label))
    return {"folder": base, "files": files}
