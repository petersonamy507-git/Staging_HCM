"""Excel download of a report in the layout of FlowHCM's workbook (company and report title on top, an optional line of dates, group bands, the column row with a filter, the lines, a blank line, a total).

A report opts in by filling `Result.export`: {"columns", "rows", "total", "widths", "money"} and optionally "header_row" (default 6), "bands" ([label, first column, columns] groups drawn
on the row above the column row), "subtitle" (the line under the report title, such as "From September 2026  To September 2026") and "freeze" (the first scrolling column, default 4).
The rows keep their numbers as numbers so Excel can sort, filter and add them up; a total cell may be a formula such as "=SUBTOTAL(9,Y8:Y32)" (it follows the filter, as in FlowHCM).
Reports without `export` download the table as it is shown through `plain`: a real workbook with every cell written as text, so Excel keeps account numbers, codes and
CNICs exactly as typed (a CSV makes Excel turn 213334000123 into 2.13334E+11 and drop leading zeros). Only report pages (`documents`) still download as CSV from the browser.
"""

from __future__ import annotations

from io import BytesIO
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

HEADER_ROW = 6
MONEY_FORMAT = "#,##0"
LEFT = {"EmployeeName", "Designation", "Department", "DepartmentName", "SubDepName", "Description", "Title"}
FILL = PatternFill("solid", fgColor="DCE6F5")


def plain(title: str, columns: list[str], rows: list[list[Any]], headers: dict[int, str] | None = None, spans: list[tuple[str, int]] | None = None) -> bytes:
    """The table of a report as the screen shows it, every cell text: the group band (if any), the column row with a filter, each line, and a section line above the row it introduces."""
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = (title or "Report")[:31].translate({ord(char): " " for char in "[]:*?/\\"})
    widths = [len(str(name)) for name in columns]
    line = 1

    def put(values: list[Any], bold: bool = False) -> None:
        nonlocal line
        for at, value in enumerate(values, start=1):
            text = "" if value is None else str(value)
            cell = sheet.cell(line, at, text)
            cell.data_type, cell.number_format = "s", "@"  # text, even when it looks like a number, a date or a formula
            if bold:
                cell.font = Font(bold=True)
            if at <= len(widths) and not bold:
                widths[at - 1] = max(widths[at - 1], min(len(text), 40))
        line += 1

    if spans:
        put([cell for label, span in spans for cell in (label, *[""] * (span - 1))], bold=True)
    header = line
    put(list(columns), bold=True)
    for index, values in enumerate(rows):
        if headers and headers.get(index):
            put([headers[index]], bold=True)
        put(list(values))
    for at, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(at)].width = min(max(width + 2, 8), 42)
    sheet.freeze_panes = sheet.cell(header + 1, 1)
    sheet.auto_filter.ref = f"A{header}:{get_column_letter(max(len(columns), 1))}{max(line - 1, header + 1)}"
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def build(company: str, title: str, export: dict[str, Any]) -> bytes:
    """The workbook as bytes: `export["columns"]` as the heading row with a filter, then `export["rows"]`, then `export["total"]` under a blank line."""
    columns: list[str] = export["columns"]
    rows: list[list[Any]] = export["rows"]
    money = set(export.get("money") or [])
    header = int(export.get("header_row") or HEADER_ROW)
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = title[:31]
    thin = Side(style="thin", color="999999")
    frame = Border(left=thin, right=thin, top=thin, bottom=thin)
    centre = Alignment(horizontal="center", vertical="center")
    span = min(len(columns), 12)
    for row, text in enumerate((company, title, export.get("subtitle") or ""), start=1):
        sheet.cell(row, 3, text or None).alignment = centre
        sheet.merge_cells(start_row=row, start_column=3, end_row=row, end_column=span)
    sheet.cell(1, 3).font = Font(bold=True, size=13)
    sheet.cell(2, 3).font = Font(bold=True)
    for label, first, width in export.get("bands") or []:
        if not label:
            continue
        cell = sheet.cell(header - 1, first, label)
        cell.font, cell.fill, cell.alignment = Font(bold=True), FILL, centre
        if width > 1:
            sheet.merge_cells(start_row=header - 1, start_column=first, end_row=header - 1, end_column=first + width - 1)
        for at in range(first, first + width):
            sheet.cell(header - 1, at).border = frame
    for at, name in enumerate(columns, start=1):
        cell = sheet.cell(header, at, name)
        cell.font, cell.border, cell.fill = Font(bold=True), frame, FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for line, values in enumerate(rows, start=header + 1):
        for at, value in enumerate(values, start=1):
            cell = sheet.cell(line, at, value)
            cell.border = frame
            cell.alignment = Alignment(horizontal="left" if columns[at - 1] in LEFT else "center", vertical="center")
            if columns[at - 1] in money:
                cell.number_format = MONEY_FORMAT
    last = header + len(rows)
    total = export.get("total")
    if total and rows:
        line = last + 2
        sheet.merge_cells(start_row=line, start_column=1, end_row=line, end_column=2)
        for at, value in enumerate(total, start=1):
            cell = sheet.cell(line, at, value)
            cell.font, cell.border, cell.alignment = Font(bold=True), Border(top=thin, bottom=thin), centre
            if columns[at - 1] in money:
                cell.number_format = MONEY_FORMAT
        sheet.cell(line, 2).border = Border(top=thin, bottom=thin)
    for at, width in enumerate(export.get("widths") or [], start=1):
        sheet.column_dimensions[get_column_letter(at)].width = width
    sheet.freeze_panes = sheet.cell(header + 1, int(export.get("freeze") or 4))
    sheet.auto_filter.ref = f"A{header}:{get_column_letter(len(columns))}{max(last, header + 1)}"
    sheet.sheet_view.zoomScale = 80
    out = BytesIO()
    book.save(out)
    return out.getvalue()
