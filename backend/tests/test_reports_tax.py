"""Tax reports: fiscal year picture (paid months, projected months, slab tax), yearly/monthly tables, certificate, liability and reconciliation documents."""

import json
from datetime import date
from decimal import Decimal

from app.models import Employee, EmployeeSalary, Payslip, SettingValue
from app.services import reports as engine
from app.services import reports_tax as tax

SLABS = [
    {"from": "0", "to": "600000", "tax": "0", "exempted": "0", "additional": "0"},
    {"from": "600001", "to": "1200000", "tax": "5", "exempted": "600000", "additional": "0"},
    {"from": "1200001", "to": "0", "tax": "10", "exempted": "1200000", "additional": "30000"},
]
TODAY = date(2026, 10, 26)


def setup(db, slabs=True, status="Active"):
    """One employee on a setup with (or without) slabs, paid 100,000 for July to September (tax 1,000 each), plus a pending October payslip."""
    e = Employee(code="T-1", name="Tax Payer", cnic="42101-1111111-1", joining_date="2025-01-01", account_status=status, designation="Engineer", city="Karachi", country="Pakistan",
                 profile={"NTNNo": "1234567-8", "Address": "House 1"})
    db.add(e)
    db.flush()
    db.add(EmployeeSalary(employee_id=e.id, payroll_setup="Test Setup", monthly_gross=Decimal("100000")))
    if slabs:
        db.add(SettingValue(screen="payroll-setup:Test Setup", field="taxSlabs", value=json.dumps(SLABS)))
    for month, status_, tax_ in ((7, "Approved", 1000), (8, "Approved", 1000), (9, "Approved", 1000), (10, "Pending", 0)):
        db.add(Payslip(employee_id=e.id, year=2026, month=month, payroll_setup="Test Setup", gross=Decimal("100000"), tax=Decimal(tax_), net=Decimal("99000"), status=status_,
                       lines={"earnings": [["Basic Salary", "60000.00"], ["Transport Allowance", "40000.00"]], "additions": [], "deductions": []}))
    db.commit()
    return e


def run(db, report_id, employees, today=TODAY, **p):
    toggles = {key[2:]: value == "ON" for key, value in p.items() if key.startswith("t_")}
    params = {"fiscal_year": "2026", **{k: v for k, v in p.items() if not k.startswith("t_")}}
    return engine.run(report_id, engine.Ctx(db=db, employees=employees, p=params, toggles=toggles, extras=set(), today=today))


def test_fiscal_year_choice():
    ctx = lambda today, **p: engine.Ctx(db=None, employees=[], p=p, today=today)  # noqa: E731
    assert tax.fiscal_start(ctx(date(2026, 10, 26))) == 2026
    assert tax.fiscal_start(ctx(date(2027, 2, 1))) == 2026
    assert tax.fiscal_start(ctx(date(2027, 2, 1), fiscal_year="2024")) == 2024
    assert tax.fiscal_start(ctx(date(2027, 2, 1), fiscal_year="2025-2026")) == 2025
    assert tax.fiscal_months(2026)[0] == (2026, 7) and tax.fiscal_months(2026)[-1] == (2027, 6)


def test_amount_in_words():
    assert tax.rupees(Decimal(0)) == "Rs.0 (Zero)"
    assert tax.rupees(Decimal(1550)) == "Rs.1,550 (One Thousand Five Hundred Fifty)"
    assert tax.words(1389240) == "Thirteen Lakh Eighty-Nine Thousand Two Hundred Forty"


def test_yearly_computation_projects_the_rest_of_the_year(db):
    e = setup(db)
    result = run(db, "YearlyTaxComputation", [e])
    assert result.columns == ["S#", "Employee Code", "Employee", "Basic Salary", "Total Gross Salary", "Post Leaving Deduction", "Taxable Income", "Opening Tax", "Tax Liability", "Paid Tax", "Remaining Tax"]
    assert result.spans == [("", 3), ("Gross Salary", 2), ("", 6)] and sum(n for _, n in result.spans) == len(result.columns)
    # 3 paid months + 9 projected at 100,000: 1,200,000 gross, 5% over 600,000 = 30,000 tax; 3,000 paid (the pending October payslip is not counted).
    assert result.rows[0] == ["1", "T-1", "Tax Payer", "720000.00", "1200000.00", "0.00", "1200000.00", "0.00", "30000.00", "3000.00", "27000.00"]
    assert result.rows[-1][2] == "Total" and result.rows[-1][-1] == "27000.00"


def test_slab_tax_follows_the_setup_and_credits(db):
    e = setup(db)
    year = tax.fiscal_years(engine.Ctx(db=db, employees=[e], p={"fiscal_year": "2026"}, today=TODAY))[1][0]
    assert year.months_projected == 9 and year.paid == Decimal("3000") and year.taxable_income == Decimal("1200000")
    assert year.gross_tax == Decimal("30000") and year.slab_row["tax"] == "5"


def test_without_slabs_the_liability_is_paid_plus_latest_tax_per_remaining_month(db):
    e = setup(db, slabs=False)
    result = run(db, "YearlyTaxComputation", [e])
    assert result.rows[0][8:] == ["12000.00", "3000.00", "9000.00"]
    assert "no tax slabs" in result.note


def test_yearly_tax_report_months_add_up(db):
    e = setup(db)
    result = run(db, "yearlytaxreport", [e])
    assert result.columns == ["S#", "Code", "Name", "Details", "July", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "March", "April", "May", "June", "Total"]
    assert result.subtitle == "Yearly Tax For The Fiscal Year 2026-2027"
    row = result.rows[0]
    assert row[3].startswith("Station : ") and "Designation : Engineer" in row[3]
    assert row[4:7] == ["1,000.00"] * 3 and row[7:16] == ["0.00"] * 9 and row[16] == "3,000.00"
    assert sum(Decimal(v.replace(",", "")) for v in row[4:16]) == Decimal(row[16].replace(",", ""))


def test_past_fiscal_year_is_not_projected_and_empty_year_says_so(db):
    e = setup(db)
    past = run(db, "YearlyTaxComputation", [e], today=date(2028, 1, 1))
    assert past.rows[0][4] == "300000.00"  # 3 paid months only
    empty = run(db, "taxliabilityreport", [e], fiscal_year="2024")
    assert empty.documents == [] and "No employee has an approved payslip" in empty.note


def test_monthly_tax_report_block(db):
    e = setup(db)
    rows = run(db, "MonthlyTaxReport", [e]).rows
    assert [r[3] for r in rows[:4]] == ["July 2026", "August 2026", "September 2026", "Projected"]
    assert rows[0] == ["1", "T-1", "Tax Payer", "July 2026", "60,000.00", "0.00", "40,000.00", "1,000.00"]
    assert rows[3][3:] == ["Projected", "540,000.00", "0.00", "360,000.00", "27,000.00"]
    assert rows[4][2:] == ["Taxable Income : 1,200,000.00", "Tax Adjustment : 0.00", "Net Taxable Income : 1,200,000.00", "Income Tax : 30,000.00", "WithHolding Tax : 0.00", "Net Income Tax : 30,000.00"]


def test_certificate(db):
    e = setup(db)
    result = run(db, "taxcertificate", [e])
    doc = result.documents[0]
    assert [s["type"] for s in doc["sections"]] == ["title", "text", "text", "kv", "text", "kv"]
    pairs = dict(map(tuple, doc["sections"][3]["pairs"]))
    assert doc["sections"][3]["style"] == "certificate" and doc["sections"][3]["title"].startswith("Certificate of Collection or Deduction of Income Tax")
    assert pairs["Serial No"] == "20260001" and pairs["Certified that a sum of Rs."] == "Rs.3,000 (Three Thousand)"
    assert pairs["Holding NTN Number"] == "1234567-8" and pairs["During the Period"] == "01-Jul-26 To 30-Jun-27" and pairs["Under Section"] == "149"
    assert pairs["On the Value/ Amount of Rupee"] == "300,000.00" and pairs["Date Issued"] == "26-Oct-26"
    breakup = run(db, "taxcertificate", [e], t_show_monthly_tax_breakup="ON").documents[0]["sections"][5]
    assert breakup["type"] == "table" and breakup["columns"] == ["Month", "Gross Salary Rs.", "Tax Collected Rs."] and breakup["rows"][-1][0] == "Total" and breakup["rows"][-1][2] == "3,000.00"
    assert breakup["rows"][0][0].split()[-1] == "2026" or breakup["rows"][0][0].split()[-1] == "2027"  # "<Month> <Year>" as FlowHCM writes it


def test_liability_document(db):
    e = setup(db)
    doc = run(db, "taxliabilityreport", [e]).documents[0]
    assert doc["subtitle"] == "For The Fiscal Year : 2026-2027"
    tables = [s for s in doc["sections"] if s["type"] == "table"]
    assert tables[0]["columns"] == ["Employee Code", "Employee Name", "Department Name", "Designation Name", "CNIC", "Payroll Setup", "Joining Date", "Leaving Date"]
    assert tables[1]["columns"] == ["Title", "Actual", "Projected", "Total", "Exempted %", "Exempt Amount", "Taxable"]
    assert [r[0] for r in tables[1]["rows"]][:2] == ["Absense Deduction", "Basic Salary"] and "Post Leaving Deduction" in [r[0] for r in tables[1]["rows"]]
    basic = next(r for r in tables[1]["rows"] if r[0] == "Basic Salary")
    assert basic[1:4] == ["180,000.00", "540,000.00", "720,000.00"]
    assert tables[4]["columns"] == ["Tax Slab", "Taxable Income", "Exceeding", "Not Exceeding", "Tax On Lower Amount", "Rate On Excess", "Fix Tax Amount", "Regular Amount"]
    assert tables[4]["rows"][0][-1] == "30,000.00" and tables[4]["rows"][0][5] == "5%"
    assert doc["sections"][-1] == {"type": "lines", "rows": [["Gross Tax", "30,000.00"], ["Tax Credit/ Tax Adjustment", "0.00"], ["Tax Liability", "30,000.00"]]}


def test_reconciliation_document(db):
    e = setup(db)
    doc = run(db, "taxreconciliationreport", [e]).documents[0]
    titles = [s["text"] for s in doc["sections"] if s["type"] == "title"]
    assert titles == ["Employee Detail", "Tax Summary", "Paid Tax"]
    summary = doc["sections"][3]
    assert summary["columns"] == ["Tax Summary", "Impact", "Amount"]
    labels = [r[0] for r in summary["rows"]]
    assert labels[:3] == ["Total Income", "Annual Gross Salary", "Allowances"] and labels[-5:] == ["Tax Adjustments", "Tax Credit", "Tax Already Paid / Deducted To Date", "Opening Tax", "Paid Tax"]
    assert summary["rows"][1][2] == "1,200,000.00" and summary["rows"][-1] == ["Paid Tax", "Less", "3,000.00"]
    paid = doc["sections"][-1]
    assert paid["columns"] == ["S#", "Month", "Year", "Tax Deducted"] and paid["rows"][0] == ["1", "July", "2026", "1,000.00"]
    assert "Extra Tax" not in labels and "Extra Tax" in [r[0] for r in run(db, "taxreconciliationreport", [e], t_show_extra_tax="ON").documents[0]["sections"][3]["rows"]]


def test_employee_without_payslips_in_a_finished_year_has_no_paid_tax_rows(db):
    e = setup(db, status="Inactive")
    result = run(db, "taxreconciliationreport", [e], fiscal_year="2026", today=date(2028, 1, 1))
    assert result.documents[0]["sections"][-1]["rows"][0][1] == "July"
    other = Employee(code="T-2", name="No Slips", account_status="Active")
    db.add(other)
    db.commit()
    assert run(db, "taxreconciliationreport", [other], fiscal_year="2024").documents == []


def test_reports_need_the_payroll_permission(client, auth, db, people):
    assert client.get("/api/v1/reports/yearlytaxreport", params={"fiscal_year": "2026"}, headers=auth("developer")).status_code == 403
    response = client.get("/api/v1/reports/yearlytaxreport", params={"fiscal_year": "2026"}, headers=auth("hr_admin"))
    assert response.status_code == 200 and response.json()["supported"] is True
    assert "taxcertificate" in engine.PAYROLL_IDS
