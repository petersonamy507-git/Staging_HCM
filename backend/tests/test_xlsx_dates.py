"""Day columns in the workbooks use two-digit years; they are stored as YYYY-MM-DD."""

from datetime import date

from app.services.leave import parse_day
from app.services.xlsx_import import iso_date


def test_workbook_days_become_iso_dates():
    assert iso_date("19-Oct-26") == "2026-10-19"
    assert iso_date("05-January-2024") == "2024-01-05"
    assert iso_date("--") == "" and iso_date(None) == ""
    assert iso_date("not a day") == "not a day"


def test_two_digit_birth_years_never_land_in_the_future():
    future = date.today().replace(year=date.today().year + 1)
    stamp = future.strftime("%d-%b-%y")
    assert parse_day(iso_date(stamp, past=True)) < date.today()


def test_leave_parser_reads_two_digit_years():
    assert parse_day("08-Jul-06") == date(2006, 7, 8)


def test_exported_reports_to_is_the_managers_code():
    from app.services.xlsx_import import manager_code

    assert manager_code("Sara Tester (E-1)", {}) == "E-1"
    assert manager_code("Bare Name", {"Bare Name": "B-1"}) == "B-1"
    assert manager_code("", {}) == ""
