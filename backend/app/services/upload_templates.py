"""Excel upload templates and reading uploaded sheets.

``app/data/upload_templates.json`` lists, for every "Upload Excel" screen, the exact columns of its sample workbook, its
dropdown choices and a neutral sample row. Templates are built from that list on request; uploads (``.xlsx`` or ``.csv``)
come back as a plain table (header row first) that the screens map onto their own records.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime, time
from functools import lru_cache
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from app.services import safe_zip

REGISTRY = Path(__file__).resolve().parents[1] / "data" / "upload_templates.json"
MAX_BYTES = 8 * 1024 * 1024
MAX_ROWS = 5000
MAX_COLUMNS = 120
MAX_GRID_DAYS = 62


class UploadError(ValueError):
    """The file cannot be read or is too large; the message is meant for the person who uploaded it."""


@lru_cache(maxsize=1)
def registry() -> dict[str, Any]:
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def template_keys() -> list[str]:
    return [key for key in registry() if not key.startswith("_")]


def _style(sheet: Any, width: int) -> None:
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="2F6FDB")
    for index in range(1, width + 1):
        sheet.column_dimensions[get_column_letter(index)].width = 18
    sheet.freeze_panes = "A2"


def build_template(key: str, fields: list[str] | None = None) -> tuple[bytes, str]:
    """(workbook bytes, file name) of one template: header row, one sample row and the dropdown lists.

    ``fields`` (Employee Specific: the Employee Fields that were ticked) keeps the first column, which finds the row, and only the
    named columns after it, with no sample row (a sample left in the sheet would be uploaded as data); an empty list keeps every column."""
    spec = registry().get(key)
    if not spec or key.startswith("_"):
        raise UploadError("Unknown template.")
    columns, sample = spec["columns"], spec["sample"]
    if fields:
        keep = [index for index, column in enumerate(columns) if index == 0 or column in fields]
        columns, sample = [columns[i] for i in keep], [sample[i] for i in keep]
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    sheet.append(columns)
    if not fields:
        sheet.append(sample)
    _style(sheet, len(columns))
    for column, choices in spec["options"].items():
        if column not in columns:
            continue
        letter = get_column_letter(columns.index(column) + 1)
        rule = DataValidation(type="list", formula1='"' + ",".join(choices) + '"', allow_blank=True)
        sheet.add_data_validation(rule)
        rule.add(f"{letter}2:{letter}1000")
    return _save(workbook), f"{spec['file']}.xlsx"


def build_grid(key: str, start: date, end: date, rows: list[tuple[str, str, str]] | None = None) -> tuple[bytes, str]:
    """A register-style template: EmployeeCode, EmployeeName, then one column per day (dd-Mon-yy) between ``start`` and ``end``.

    ``rows`` pre-fills (code, name, value) lines, for example the unscheduled employees."""
    grid = registry().get("_grids", {}).get(key)
    if not grid:
        raise UploadError("Unknown template.")
    if end < start:
        raise UploadError("To Date cannot be before From Date.")
    if (end - start).days >= MAX_GRID_DAYS:
        raise UploadError(f"Choose at most {MAX_GRID_DAYS} days.")
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = grid["title"][:31]
    if key == "unschedule-employee":
        sheet.append(["EmployeeCode", "EmployeeName", "ScheduleName"])
        for code, name, value in rows or [("1001", "Sample Employee", "")]:
            sheet.append([code, name, value])
        safe_zip.no_formulas(sheet)
        _style(sheet, 3)
        return _save(workbook), f"{grid['file']}.xlsx"
    days = [start.toordinal() + offset for offset in range((end - start).days + 1)]
    sheet.append(["EmployeeCode", "EmployeeName", *[date.fromordinal(day).strftime("%d-%b-%y") for day in days]])
    for code, name, value in rows or [("1001", "Sample Employee", grid["cell"])]:
        sheet.append([code, name, *([value or grid["cell"]] * len(days))])
    _style(sheet, 2 + len(days))
    return _save(workbook), f"{grid['file']}.xlsx"


def _save(workbook: openpyxl.Workbook) -> bytes:
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _cell(value: Any) -> str:
    """One cell as the text a screen expects: days as yyyy-mm-dd, times as HH:MM, whole numbers without ".0"."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == time(0, 0) else value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.strftime("%H:%M")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = str(value).replace("‪", "").replace("‬", "").strip()
    return "" if text.lower() in ("none", "nan") else text


def text_of(content: bytes) -> str:
    """The text of an uploaded .csv / .txt / .dat file. A file that is really something else (a workbook, a program, an image: it has zero bytes or a zip header) is refused."""
    if content.startswith(b"PK\x03\x04") or b"\x00" in content[:4096]:
        raise UploadError("The file is not a text file. Upload a .csv file, or an Excel workbook saved as .xlsx.")
    return content.decode("utf-8-sig", errors="replace")


def read_table(name: str, content: bytes) -> list[list[str]]:
    """The first sheet of an ``.xlsx`` (or a ``.csv``) as rows of text, header row first, trailing blank rows dropped."""
    if len(content) > MAX_BYTES:
        raise UploadError(f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB.")
    lower = name.lower()
    if lower.endswith(".csv"):
        rows = [[value.strip() for value in row] for row in csv.reader(io.StringIO(text_of(content)))]
    elif lower.endswith((".xlsx", ".xlsm")):
        if not safe_zip.is_workbook(content):  # the name says Excel; the content must be a workbook too
            raise UploadError("The file is not an Excel workbook. Save it from Excel as .xlsx and upload that file.")
        try:
            safe_zip.check_workbook(content)
            sheet = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True).worksheets[0]
            rows = [[_cell(value) for value in row[:MAX_COLUMNS]] for row in sheet.iter_rows(max_row=MAX_ROWS + 2, values_only=True)]
        except safe_zip.UnsafeWorkbook as problem:
            raise UploadError(str(problem)) from None
        except Exception as problem:  # a corrupt or password-protected workbook
            raise UploadError("The file could not be read as an Excel workbook.") from problem
    else:
        raise UploadError("Upload an .xlsx or .csv file.")
    while rows and not any(rows[-1]):
        rows.pop()
    if not rows:
        raise UploadError("The file has no rows.")
    if len(rows) > MAX_ROWS + 1:
        raise UploadError(f"The file has more than {MAX_ROWS} rows. Split it and upload the parts.")
    width = max(len(row) for row in rows)
    return [row + [""] * (width - len(row)) for row in rows]
