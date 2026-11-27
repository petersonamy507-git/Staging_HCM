"""Upload Payroll: payslips loaded from a workbook on the Payroll screen."""

from io import BytesIO

import openpyxl
from sqlalchemy import select

from app.models import Payslip

URL = "/api/v1/payroll/upload"
XLSX = ("sheet.xlsx", None, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def workbook(rows):
    book = openpyxl.Workbook()
    for row in rows:
        book.active.append(row)
    out = BytesIO()
    book.save(out)
    return {"file": ("sheet.xlsx", out.getvalue(), XLSX[2])}


def summary_rows(code="E-1", period="September 2026"):
    return [[None, None, "Payroll Summary"], [], ["S#", "Salary Period", "EmployeeCode", "TotalAllowances", "IncomeTax", "Loans", "Total"], [1, period, code, 80000, 4000, 6000, 70000]]


def test_the_template_is_a_workbook_the_upload_accepts(client, auth, db, people):
    hr = auth("hr_admin")
    template = client.get(f"{URL}/template", headers=hr)
    assert template.status_code == 200
    sheet = openpyxl.load_workbook(BytesIO(template.content)).active
    header = [c.value for c in sheet[4]]
    assert header[:3] == ["S#", "Salary Period", "EmployeeCode"]
    sheet["C5"] = "E-1"
    out = BytesIO()
    sheet.parent.save(out)
    done = client.post(URL, files={"file": ("t.xlsx", out.getvalue(), XLSX[2])}, headers=hr)
    assert done.status_code == 200, done.text
    assert done.json()["kind"] == "Payroll Summary" and done.json()["summary"]["payslips created"] == 1


def test_an_uploaded_summary_becomes_payslips_paid_or_pending(client, auth, db, people):
    hr = auth("hr_admin")
    done = client.post(URL, files=workbook(summary_rows()), headers=hr).json()
    assert done["summary"]["payslips created"] == 1
    slip = db.scalar(select(Payslip).where(Payslip.employee_id == people["staff"].id))
    assert (slip.gross, slip.tax, slip.deductions, slip.net, slip.status, slip.disbursed) == (80000, 4000, 6000, 70000, "Approved", True)
    db.expire_all()
    pending = client.post(URL, params={"pending": "true"}, files=workbook(summary_rows(period="October 2026")), headers=hr)
    assert pending.status_code == 200
    october = db.scalar(select(Payslip).where(Payslip.employee_id == people["staff"].id, Payslip.month == 10))
    assert (october.status, october.disbursed, october.approvals) == ("Pending", False, [])


def test_bad_uploads_are_refused_with_a_reason(client, auth, db, people):
    hr = auth("hr_admin")
    assert client.post(URL, files={"file": ("x.xlsx", b"not a workbook", XLSX[2])}, headers=hr).status_code == 422
    assert client.post(URL, files=workbook([["Leave Quota Report"], ["S#"]]), headers=hr).status_code == 422
    missing = client.post(URL, files=workbook([[None, None, "Payroll Summary"], [], ["S#", "Salary Period", "EmployeeCode"], [1, "September 2026", "E-1"]]), headers=hr)
    assert missing.status_code == 422 and "TotalAllowances" in missing.json()["detail"]
    assert client.post(URL, files=workbook(summary_rows()), headers=auth("employee")).status_code == 403
    assert client.get(f"{URL}/template", headers=auth("employee")).status_code == 403
    unknown = client.post(URL, files=workbook(summary_rows(code="NOPE")), headers=hr).json()
    assert unknown["summary"]["rows without an employee record"] == 1 and unknown["summary"]["payslips created"] == 0
