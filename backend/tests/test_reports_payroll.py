"""Payroll reports: payslip documents, payroll analysis, salary payout / report / sheet, social security, short and excess time, overtime."""

from decimal import Decimal

from app.models import SettingValue
from app.services.reports_payroll import amount_in_words
from tests.test_attendance import add_shift, schedule
from tests.test_payroll import SETUP, approve, configure, salary
from tests.test_reports import get


def run_march(client, hr, db, people, cycle_start=None):
    """Two employees on a 50,000 gross: E-1 banks with UBL and has a 7,000 advance; E-2 has no bank."""
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    if cycle_start:
        db.add(SettingValue(screen=f"payroll-setup:{SETUP}", field="monthStartDay", value=str(cycle_start)))
        db.commit()
    salary(client, hr, people["staff"].id, gross="50000", bank="UBL", accountNo="123", accountTitle="Test Employee", paymentMethod="Bank")
    salary(client, hr, people["other"].id, gross="30000")
    approve(client, hr, "advance-salary", people["staff"].id, {"Title": "Adv", "Date": "2026-03-05", "Amount": "7000"})
    run = client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr).json()
    assert run["payslips"] == 2, run


def test_amount_in_words_follows_the_original_wording():
    assert amount_in_words(Decimal("61880")) == "Sixty-One thousand Eight hundred and Eighty only."
    assert amount_in_words(Decimal("0")) == "Zero only."
    assert amount_in_words(Decimal("100")) == "One hundred only."
    assert amount_in_words(Decimal("1005")) == "One thousand and Five only."
    assert amount_in_words(Decimal("1250000")) == "One million Two hundred and Fifty thousand only."
    assert amount_in_words(Decimal("12.50")) == "Twelve and Fifty paisa only."


def test_payslip_is_one_document_per_employee_with_net_payment_in_words(client, auth, db, people):
    hr = auth("super_admin")
    run_march(client, hr, db, people)
    body = get(client, hr, "payslip", payslip_month="March", year="2026").json()
    assert body["supported"] and [d["title"] for d in body["documents"]] == ["Payslip For the Month of March 2026"] * 2
    doc = next(d for d in body["documents"] if d["sections"][0]["pairs"][0][1] == "E-1")
    assert doc["subtitle"] == "From 01-March-2026 to 31-March-2026" and doc["setup"] == SETUP  # the page prints the logo of this payroll setup
    kv, split, lines = doc["sections"]  # no "Footer." or "automatically generated" lines, and no payslip count under the title
    assert [label for label, _ in kv["pairs"]] == ["Employee Code", "Employee Name", "Station", "Department", "Sub Department", "Employee Group", "Designation", "Cnic No", "", "Employee Status", "Joining Date", "Paid Days", "Vendor"]
    assert kv["columns"] == 3 and kv["style"] == "grid"
    earning, deduction, to_date = split["columns"]
    assert (earning["title"], earning["total"]) == ("Earning", ["Total Earning", "50,000"])
    assert deduction["rows"] == [["Advance Salary: Adv", "7,000"], ["Income Tax", "0"]] and deduction["total"] == ["Total Deduction", "7,000"]
    assert to_date["title"] == "Total Years To Date" and to_date["heading"] == "Loan Balances" and to_date["rows"] == [] and to_date["total"] == ["-", "-"]
    assert lines["rows"] == [["Net Payment", "Rs 43,000/-"], ["Amount In Words", "Forty-Three thousand only"]]
    assert body["subtitle"] == ""
    assert get(client, hr, "payslip", payslip_month="March", year="2026", code="E-2").json()["documents"][0]["sections"][2]["rows"][0][1] == "Rs 30,000/-"


def test_payslip_filter_shows_and_downloads_only_selected_employees(client, auth, db, people):
    """Active Employees / In-Active Employees picks restrict the pages (and the same query for Excel/PDF)."""
    hr = auth("super_admin")
    run_march(client, hr, db, people)
    people["other"].account_status = "Inactive"
    db.commit()
    one = get(client, hr, "payslip", payslip_month="March", year="2026", employee="Test Employee").json()
    assert len(one["documents"]) == 1 and one["documents"][0]["sections"][0]["pairs"][0][1] == "E-1"
    left = get(client, hr, "payslip", payslip_month="March", year="2026", inactive_employees="Other Employee").json()
    assert len(left["documents"]) == 1 and left["documents"][0]["sections"][0]["pairs"][0][1] == "E-2"
    both = get(client, hr, "payslip", payslip_month="March", year="2026", employee="Test Employee", inactive_employees="Other Employee").json()
    assert {doc["sections"][0]["pairs"][0][1] for doc in both["documents"]} == {"E-1", "E-2"}


def test_payroll_summary_has_the_columns_and_bands_of_the_flowhcm_workbook(client, auth, db, people):
    import io

    import openpyxl

    hr = auth("super_admin")
    run_march(client, hr, db, people)
    body = get(client, hr, "payrollsummary", month="March", year="2026").json()
    assert body["columns"] == ["S#", "Salary Period", "EmployeeCode", "EmployeeName", "Status", "StationName", "DepartmentName", "EmployeeGroup", "Designation", "EmployeeStatus", "SubDepName",
                               "PaymentMethod", "Employee Bank Name", "Employee Branch Code", "Employee Ac #", "Employee Ac Title", "Employer Bank Name", "Employer Branch Name", "Employer Ac #",
                               "Employer Ac Title", "JoiningDate", "CnicNo", "BasicSalary", "TotalAllowances", "TotalEarnings", "CarDep", "IncomeTax", "LWPDeduction", "WorkFromHome",
                               "Deductions", "AbsenseDeduction", "MissingDeduction", "PreJoiningDeduction", "Loans", "Tax", "TotalDeductions", "Net Salary"]
    assert [(band["label"], band["span"]) for band in body["spans"]] == [("", 11), ("Others", 11), ("Total Earnings", 3), ("Total Deductions", 10), ("", 2)]
    assert body["subtitle"] == "From March 2026  To March 2026" and body["excel"] is True
    mine = dict(zip(body["columns"], next(row for row in body["rows"] if row[2] == "E-1")))
    assert (mine["Salary Period"], mine["PaymentMethod"], mine["Employee Bank Name"], mine["Employee Ac #"], mine["Employer Bank Name"]) == ("March 2026", "Bank", "UBL", "123", "-")
    assert (mine["TotalAllowances"], mine["TotalEarnings"], mine["Deductions"], mine["TotalDeductions"], mine["Net Salary"]) == ("50,000", "50,000", "7,000", "7,000", "43,000")  # the advance is in Deductions
    assert body["rows"][-1][1] == "Total" and body["rows"][-1][-1] == "73,000"  # 43,000 + 30,000

    sheet = openpyxl.load_workbook(io.BytesIO(client.get("/api/v1/reports/payrollsummary/xlsx", params={"month": "March", "year": "2026"}, headers=hr).content)).active
    assert sheet["C2"].value == "Payroll Summary" and sheet["C3"].value == "From March 2026  To March 2026"
    assert (sheet["L6"].value, sheet["W6"].value, sheet["Z6"].value) == ("Others", "Total Earnings", "Total Deductions")
    assert [cell.value for cell in sheet[7]][:4] == ["S#", "Salary Period", "EmployeeCode", "EmployeeName"] and sheet["AK7"].value == "Net Salary"
    lines = [{sheet.cell(7, at).value: sheet.cell(row, at).value for at in range(1, 38)} for row in (8, 9)]
    line = next(item for item in lines if item["EmployeeCode"] == "E-1")
    assert (line["BasicSalary"], line["Deductions"], line["TotalDeductions"], line["Net Salary"]) == (50000, 7000, 7000, 43000)
    assert sheet["AK11"].value == "=SUBTOTAL(9,AK8:AK9)" and sheet["A11"].value == "Total"  # a blank line, then the total that follows the filter
    assert sheet.auto_filter.ref == "A7:AK9" and sheet.freeze_panes == "E8"


def test_payroll_summary_deduction_columns_add_up_to_total_deductions():
    from app.models import Payslip
    from app.services.reports import summary_amounts, summary_deduction_column

    assert [summary_deduction_column(label) for label in ("Car Dep", "LWP Deduction", "Work From Home", "Absent / LWOP / Penalty (2.0 days)", "Missing Attendance Deduction", "Pre Joining Date Deduction",
                                                          "Deduction: Income Tax Oct 26", "Loan: Bike", "Loan Installment", "EOBI", "Advance Salary: Adv", "PF Loan", "Extra Tax")] == [
        "CarDep", "LWPDeduction", "WorkFromHome", "AbsenseDeduction", "MissingDeduction", "PreJoiningDeduction", "IncomeTax", "Loans", "Loans", "Deductions", "Deductions", "Deductions", "Tax"]
    slip = Payslip(gross=Decimal("100000"), additions=Decimal("20000"), deductions=Decimal("9000"), tax=Decimal("5000"), net=Decimal("106000"),
                   lines={"earnings": [["Basic Salary", "60000"]], "additions": [["Allowance: Car", "5000"], ["Bonus: Eid", "15000"]],
                          "deductions": [["EOBI", "370"], ["Loan: Bike", "8000"], ["Pre Joining Date Deduction", "630"]]})
    cells = summary_amounts(slip)
    assert (cells["BasicSalary"], cells["TotalAllowances"], cells["TotalEarnings"]) == (100000, 105000, 120000)  # FlowHCM prints the gross under BasicSalary; allowances are the gross plus allowance requests; the bonus is only in the earnings
    columns = ("CarDep", "IncomeTax", "LWPDeduction", "WorkFromHome", "Deductions", "AbsenseDeduction", "MissingDeduction", "PreJoiningDeduction", "Loans", "Tax")
    assert sum(cells[name] for name in columns) == cells["TotalDeductions"] == 14000 and cells["TotalEarnings"] - cells["TotalDeductions"] == cells["Net Salary"] == 106000

def test_a_deduction_request_shows_under_its_own_title_on_the_payslip(client, auth, db, people):
    """The payroll keeps "Deduction: <title>" as a tag for its reports; the payslip shows the title as typed."""
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="50000")
    approve(client, hr, "deduction", people["staff"].id, {"Title": "Income Tax Oct-26", "DeductionType": "Income Tax", "Date": "2026-03-10", "Amount": "500", "IsTaxable": "No"})
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr)
    stored = client.get("/api/v1/payroll/payslips", headers=hr).json()["items"][0]["lines"]["deductions"]
    assert ["Deduction: Income Tax Oct-26", "500.00"] in stored  # the tag the reports rely on is still stored
    doc = get(client, hr, "payslip", payslip_month="March", year="2026", code="E-1").json()["documents"][0]
    deduction = doc["sections"][1]["columns"][1]
    assert ["Income Tax Oct-26", "500"] in deduction["rows"] and not any(label.startswith("Deduction") for label, _ in deduction["rows"])


def test_payslip_shows_income_tax_only_once_when_a_deduction_request_uses_that_title(client, auth, db, people):
    """A Deduction titled Income Tax must not sit next to a second Income Tax 0 from slip.tax."""
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="50000")
    approve(client, hr, "deduction", people["staff"].id, {"Title": "Income Tax", "DeductionType": "Income Tax", "Date": "2026-03-10", "Amount": "521", "IsTaxable": "No"})
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr)
    deduction = get(client, hr, "payslip", payslip_month="March", year="2026", code="E-1").json()["documents"][0]["sections"][1]["columns"][1]
    tax_lines = [row for row in deduction["rows"] if row[0].lower() == "income tax"]
    assert tax_lines == [["Income Tax", "521"]]


def test_a_deduction_titled_tax_deduction_is_the_payslips_one_income_tax_line(client, auth, db, people):
    """"Tax Deduction 300" beside "Income Tax 0" was tax printed twice: it is one Income Tax line with the amount."""
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="80000")
    approve(client, hr, "deduction", people["staff"].id, {"Title": "Tax Deduction", "DeductionType": "Income Tax", "Date": "2026-03-10", "Amount": "300", "IsTaxable": "No"})
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr)
    deduction = get(client, hr, "payslip", payslip_month="March", year="2026", code="E-1").json()["documents"][0]["sections"][1]["columns"][1]
    assert [row for row in deduction["rows"] if "tax" in row[0].lower()] == [["Income Tax", "300"]]


def test_no_empty_income_tax_line_beside_another_tax_that_has_an_amount(client, auth, db, people):
    """Any kind of tax with an amount: "Income Tax 0" is not printed next to it. With no tax at all the line stays, showing 0."""
    from app.models import Employee, Payslip
    from app.services.reports_payroll import payslip_document
    from datetime import date

    def rows(lines, tax="0"):
        slip = Payslip(year=2026, month=3, gross=Decimal("80000"), additions=Decimal("0"), deductions=Decimal("0"), tax=Decimal(tax), net=Decimal("80000"),
                       lines={"earnings": [["Basic Salary", "80000"]], "additions": [], "deductions": lines})
        doc = payslip_document(slip, db.get(Employee, people["staff"].id), date(2026, 3, 1), date(2026, 3, 31))
        return [row for row in doc["sections"][1]["columns"][1]["rows"] if "tax" in row[0].lower()]

    assert rows([["Deduction: Extra Tax", "300"]]) == [["Extra Tax", "300"]]
    assert rows([["Deduction: Income Tax Oct-26", "500"]]) == [["Income Tax Oct-26", "500"]]
    assert rows([["Deduction: Extra Tax", "300"]], tax="100") == [["Extra Tax", "300"], ["Income Tax", "100"]]
    assert rows([["EOBI", "370"]]) == [["Income Tax", "0"]]


def test_paid_days_of_a_payslip_without_stored_attendance_are_not_zero():
    """A payslip imported from FlowHCM has no attendance; the cycle's employed days show instead of 0 next to a full salary."""
    from datetime import date

    from app.models import Employee, Payslip
    from app.services.reports_payroll import paid_days

    first, last = date(2026, 7, 26), date(2026, 8, 25)
    old_hand = Employee(code="E-1", name="Old Hand", joining_date="2025-08-22")
    full = Payslip(gross=Decimal("262000"), lines={"earnings": [["Total Allowances", "262000.00"]], "attendance": {}})
    assert paid_days(full, old_hand, first, last) == 30  # a month is always 30 paid days, whatever the cycle has
    new_joiner = Employee(code="E-2", name="New Joiner", joining_date="2026-08-16")
    assert paid_days(full, new_joiner, first, last) == 10  # 16 to 25 August
    lwp = Payslip(gross=Decimal("80000"), lines={"deductions": [["LWP Deduction", "8000.00"]], "attendance": {}})
    assert paid_days(lwp, old_hand, first, last) == 27  # 30 less 3 days of LWP at a thirtieth of the gross
    left = Payslip(gross=Decimal("80000"), lines={"deductions": [["Post Leaving Deduction", "20000.00"]], "attendance": {}})
    assert paid_days(left, old_hand, first, last) is None
    run = Payslip(gross=Decimal("250000"), lines={"attendance": {"paid_days": "23"}})
    assert paid_days(run, old_hand, first, last) == 23  # what Run Payroll stored wins
    zero = Payslip(gross=Decimal("250000"), lines={"attendance": {"paid_days": "0", "absent": 30}})
    assert paid_days(zero, old_hand, first, last) == 0  # real attendance that says zero stays zero


def test_payslip_dates_follow_the_pay_cycle_start_day(client, auth, db, people):
    hr = auth("super_admin")
    run_march(client, hr, db, people, cycle_start=26)
    doc = get(client, hr, "payslip", payslip_month="March", year="2026", code="E-1").json()["documents"][0]
    assert doc["subtitle"] == "From 26-February-2026 to 25-March-2026"


def test_payroll_reports_need_payroll_but_short_time_does_not(client, auth):
    for report in ("payslip", "payrollanalysis", "salarypayoutreport", "salaryreport", "salarysheet", "socialsecurityreport", "manualovertimeanalysis", "overtimepayoutreport", "dailywagesbyattendance", "dailywagessummary", "salaryAdvice"):
        assert get(client, auth("developer"), report).status_code == 403, report
        assert get(client, auth("hr_admin"), report, month="March", year="2026").status_code == 200, report
    assert get(client, auth("developer"), "shortTimededReport").status_code == 403  # developers have neither permission
    assert get(client, auth("hr_admin"), "shortTimededReport").status_code == 200


def test_payroll_analysis_has_a_band_per_month(client, auth, db, people):
    hr = auth("super_admin")
    run_march(client, hr, db, people)
    body = get(client, hr, "payrollanalysis", month_from="March", year_from="2026", month_to="April", year_to="2026").json()
    assert body["subtitle"] == "Payroll Analysis From March 2026 - April 2026"
    assert body["spans"] == [{"label": "", "span": 6}, {"label": "March|2026", "span": 3}, {"label": "April|2026", "span": 3}, {"label": "Total", "span": 1}]
    assert sum(item["span"] for item in body["spans"]) == len(body["columns"])
    assert body["columns"][:6] == ["S#", "Code", "Name", "Details", "Payment Method", "Status"] and body["columns"][6:9] == ["Allowance", "Deduction", "NetSalary"]
    first = body["rows"][0]
    assert first[1] == "E-1" and first[4] == "Bank" and first[3].startswith("Station :") and first[6:13] == ["50,000.00", "7,000.00", "43,000.00", "0.00", "0.00", "0.00", "43,000.00"]
    assert body["rows"][-1][1] == "Grand Total" and body["rows"][-1][8] == "73,000.00"
    only_cash = get(client, hr, "payrollanalysis", month_from="March", year_from="2026", month_to="March", year_to="2026", payment_method="Cash").json()
    assert only_cash["rows"] == []


def test_salary_payout_lists_banks_unmapped_and_total(client, auth, db, people):
    hr = auth("super_admin")
    run_march(client, hr, db, people)
    body = get(client, hr, "salarypayoutreport", month="March", year="2026").json()
    assert body["title"] == "Salary Payout Report For The Month Of March 2026" and body["columns"] == ["Mode of Payment", "Amount"]
    assert body["rows"] == [["UBL", "43,000.00"], ["Un mapped", "30,000.00"], ["Total", "73,000.00"]]
    assert body["footer"] == ["Prepared By:______________________", "Approved by:______________________"]
    counted = get(client, hr, "salarypayoutreport", month="March", year="2026", extras="No: Of Employees").json()
    assert counted["rows"][-1] == ["Total", "73,000.00", "2"]


def test_salary_report_and_sheet_columns(client, auth, db, people):
    hr = auth("super_admin")
    run_march(client, hr, db, people)
    report = get(client, hr, "salaryreport", month="March", year="2026").json()
    assert report["columns"][:3] == ["S#", "Employee Code", "Employee Name"] and report["columns"][-5:] == ["Gross Pay", "Loan", "Other Deduction", "Total Deduction", "Net Pay"]
    row = dict(zip(report["columns"], report["rows"][0]))
    assert (row["Employee Code"], row["Employee Bank"], row["Account No"], row["Payment Method"], row["Monthly Salary"], row["Earned Basic"], row["Gross Pay"], row["Total Deduction"], row["Net Pay"]) == (
        "E-1", "UBL", "123", "Bank", "50,000.00", "50,000.00", "50,000.00", "7,000.00", "43,000.00")
    total = dict(zip(report["columns"], report["rows"][-1]))
    assert total["Employee Code"] == "Total" and total["Net Pay"] == "73,000.00" and total["Gross Pay"] == "80,000.00"

    sheet = get(client, hr, "salarysheet", month="March", year="2026").json()
    assert sheet["columns"] == ["S#", "Employee Code", "Employee Name", "Payment Method", "Pre Increment Arrears", "Other Allowance", "Loan", "Other Deduction", "Total Deduction", "Net Pay"]
    assert [(item["label"], item["span"]) for item in sheet["spans"]][:3] == [("BASIC DATA", 4), ("ALLOWANCES", 2), ("DEDUCTIONS", 3)]
    assert sum(item["span"] for item in sheet["spans"]) == len(sheet["columns"])
    assert sheet["subtitle"] == "The Apex Solutions | For Month Of March 2026"
    assert sheet["rows"][0] == ["1", "E-1", "Test Employee", "Bank", "0.00", "0.00", "0.00", "7,000.00", "7,000.00", "43,000.00"]
    assert sheet["rows"][-1][1] == "Total" and sheet["rows"][-1][-1] == "73,000.00"


def test_social_security_lists_only_employees_with_a_number(client, auth, db, people):
    hr = auth("super_admin")
    empty = get(client, hr, "socialsecurityreport").json()
    assert empty["supported"] is False and "Social Security number" in empty["note"]
    people["staff"].profile = {"SocialSecurityNo": "SS-77", "SocialSecurityEntryDate": "2026-01-05"}
    people["staff"].cnic = "42101-1234567-1"
    db.commit()
    body = get(client, hr, "socialsecurityreport").json()
    assert body["columns"] == ["S#", "Employee Code", "Employee Name", "Designation", "CNIC", "Social Security No", "Entry Date", "Gross Salary"]
    assert body["rows"] == [["1", "E-1", "Test Employee", "", "42101-1234567-1", "SS-77", "05-Jan-2026", "0.00"]] and body["note"].startswith("1 of 2 employees")
    everyone = get(client, hr, "socialsecurityreport", extras="Include Employees Without Number").json()
    assert [row[1] for row in everyone["rows"]] == ["E-1", "E-2"] and everyone["rows"][1][5] == "--"


def test_short_and_excess_time_per_day_with_employee_totals(client, auth, db, people):
    hr = auth("hr_admin")
    add_shift(db)
    schedule(client, hr, people, {"2": "Day", "3": "Day", "4": "Day"})
    client.put("/api/v1/attendance/days", json={"rows": [
        {"employee_id": people["staff"].id, "day": "2026-03-02", "time_in": "09:00", "time_out": "17:15"},  # 8:15 against 9:00 -> short 0:45
        {"employee_id": people["staff"].id, "day": "2026-03-03", "time_in": "09:00", "time_out": "19:00"},  # 10:00 -> excess 1:00
        {"employee_id": people["staff"].id, "day": "2026-03-04", "time_in": "09:00", "time_out": "18:00"},  # exactly as scheduled: not listed
    ]}, headers=hr)
    body = get(client, hr, "shortTimededReport", from_date="2026-03-02", to_date="2026-03-04").json()
    assert body["columns"] == ["S#", "Employee Code", "Employee Name", "Date", "Scheduled", "Worked", "Short Time", "Excess Time", "Adjusted"]
    assert body["rows"] == [
        ["1", "E-1", "Test Employee", "02-Mar-2026", "09:00", "08:15", "00:45", "00:00", "-00:45"],
        ["2", "E-1", "Test Employee", "03-Mar-2026", "09:00", "10:00", "00:00", "01:00", "01:00"],
        ["", "Total", "Test Employee", "", "18:00", "18:15", "00:45", "01:00", "00:15"],
    ]


def test_overtime_analysis_and_payout_from_approved_requests(client, auth, db, people):
    hr = auth("super_admin")
    run_march(client, hr, db, people)
    approve(client, hr, "overtime-request", people["staff"].id, {"Title": "Release", "Date": "2026-03-10", "WeekdayHours": "2", "HolidayHours": "1", "Description": "Release night"})
    window = {"from_date": "2026-03-01", "to_date": "2026-03-31", "type": "Approved"}
    analysis = get(client, hr, "manualovertimeanalysis", **window).json()
    assert analysis["columns"] == ["S#", "Employee Code", "Employee Name", "Date", "Weekday Hours", "Holiday Hours", "Gazetted Hours", "Special Hours", "Total Hours", "Description"]
    assert analysis["rows"][0] == ["1", "E-1", "Test Employee", "10-Mar-2026", "2.00", "1.00", "0.00", "0.00", "3.00", "Release night"] and analysis["rows"][-1][1] == "Total"
    assert get(client, hr, "manualovertimeanalysis", **window, t_hh_mm_ss="ON").json()["rows"][0][4:9] == ["02:00:00", "01:00:00", "00:00:00", "00:00:00", "03:00:00"]
    assert get(client, hr, "manualovertimeanalysis", from_date="2026-04-01", to_date="2026-04-30", type="Approved").json()["rows"] == []

    # Process Payroll again with the approved overtime: 50,000 / 30 days / 8 hours x 3 hours = 625.00 (the payroll engine's rule).
    client.post("/api/v1/payroll/unsave", json={"year": 2026, "month": 3}, headers=hr)  # March was saved by run_march: a saved payslip is final until it is unsaved
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr)
    payout = get(client, hr, "overtimepayoutreport", month="March", year="2026").json()
    assert payout["columns"] == ["S#", "Employee Code", "Employee Name", "Monthly Salary", "Hourly Rate", "Times Per Hour Salary", "OT Hours", "OT Amount", "Paid In Payslip"]
    assert payout["rows"][0] == ["1", "E-1", "Test Employee", "50,000.00", "208.33", "1", "3.00", "625.00", "625.00"]
    assert payout["rows"][-1][1] == "Total" and payout["rows"][-1][-3:] == ["3.00", "625.00", "625.00"]
    detailed = get(client, hr, "overtimepayoutreport", month="March", year="2026", t_ot_breakup="ON", extras="Station|Department").json()
    assert detailed["columns"][3:5] == ["Station", "Department"] and detailed["columns"][-6:-2] == ["Weekday Hours", "Holiday Hours", "Gazetted Hours", "Special Hours"]
    assert get(client, hr, "overtimepayoutreport", month="April", year="2026").json()["rows"] == []


def test_daily_wages_reports_use_attendance_hours(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="30000")
    add_shift(db)
    schedule(client, hr, people, {"2": "Day"})
    client.put("/api/v1/attendance/days", json={"rows": [{"employee_id": people["staff"].id, "day": "2026-03-02", "time_in": "09:00", "time_out": "18:00"}]}, headers=hr)
    window = {"payslip_period_start_date": "2026-03-02", "payslip_period_end_date": "2026-03-02"}
    body = get(client, hr, "dailywagesbyattendance", **window).json()
    assert body["supported"] and body["columns"][:5] == ["S#", "Code", "Name", "Details", "Daily Wage Amount"]
    row = dict(zip(body["columns"], body["rows"][0]))
    assert row["Code"] == "E-1" and row["Daily Wage Amount"] == "1,000.00" and row["Daily Hourly Rate"] == "125.00"
    assert row["WeekDay OT Hours"] == "9.00" and row["Total Daily Wage Amount"] == "1,125.00"
    summary = get(client, hr, "dailywagessummary", **window, extras="Details|Daily Wage Amount|Daily Hourly Rate").json()
    assert "Overtime Rates" not in summary["columns"] and summary["rows"][0][1] == "E-1"


def test_salary_advice_lists_people_with_a_bank_account(client, auth, db, people):
    hr = auth("super_admin")
    run_march(client, hr, db, people)
    body = get(client, hr, "salaryAdvice", month="March", year="2026", payment_method="Bank", extras="Station|Department|Group", t_include_final_settlement="ON").json()
    assert body["title"] == "Salary Advice" and body["columns"][:6] == ["S#", "Employee Code", "Employee Name", "Station", "Department", "Group"]
    assert [row[1] for row in body["rows"]] == ["E-1"]
    cash = get(client, hr, "salaryAdvice", month="March", year="2026", payment_method="Cash").json()
    assert cash["rows"] == []


def test_payroll_comparison_shows_joiners_and_leavers(client, auth, db, people):
    hr = auth("super_admin")
    run_march(client, hr, db, people)
    people["staff"].joining_date = "2026-03-10"
    people["other"].profile = {"LeavingDate": "2026-03-20"}
    db.commit()
    body = get(client, hr, "payrollcomparison", month="March", year="2026").json()
    assert "New Employee's Joining" in body["headers"].values() and "Old Employee's Exit" in body["headers"].values()
    text = " ".join(" ".join(row) for row in body["rows"])
    assert "Joining" in text and "Leaving" in text


def test_the_payslip_dialog_page_is_the_report_page_and_follows_the_payslip_access_rules(client, auth, db, people):
    hr = auth("super_admin")
    run_march(client, hr, db, people)
    slip = client.get("/api/v1/payroll/payslips", params={"month": 3, "year": 2026, "code": "E-1"}, headers=hr).json()["items"][0]
    page = client.get(f"/api/v1/payroll/payslips/{slip['id']}/document", headers=hr)
    assert page.status_code == 200
    report = get(client, hr, "payslip", payslip_month="March", year="2026", code="E-1").json()["documents"][0]
    assert {key: value for key, value in page.json().items() if key != "logo"} == report  # one layout for the report, the dialog and the print; the logo travels with the dialog's page
    assert "logo" in page.json()
    assert client.get(f"/api/v1/payroll/payslips/{slip['id']}/document", headers=auth("developer")).status_code == 404  # no payroll access
    assert client.get("/api/v1/payroll/payslips/999999/document", headers=hr).status_code == 404
