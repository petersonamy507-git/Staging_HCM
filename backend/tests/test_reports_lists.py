"""Payroll list reports: allowance, deduction, advance, reimbursement, overtime, loans, provident fund, voluntary pension, salary distribution."""

from datetime import date
from decimal import Decimal

from app.models import Employee, ListRecord, Payslip
from tests.test_payroll import SETUP, approve, configure, salary

IMPORTED = "Legacy import"


def get(client, headers, report_id, **params):
    response = client.get(f"/api/v1/reports/{report_id}", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def loaded_slip(db, employee, year, month, *, lines=None, gross="50000", additions="0", deductions="0", status="Approved", net=None):
    """A payslip as the importer of the previous system's Payroll Summary leaves it."""
    db.add(Payslip(employee_id=employee.id, year=year, month=month, payroll_setup=SETUP, payslip_type="Salary", gross=Decimal(gross), additions=Decimal(additions), deductions=Decimal(deductions),
                   tax=Decimal(0), net=Decimal(net or gross), status=status, created_by=IMPORTED, lines={"earnings": [["Total Allowances", gross]], "additions": [], "deductions": [], "employer": [], **(lines or {})}))
    db.commit()


def column(body, name):
    at = body["columns"].index(name)
    return [row[at] for row in body["rows"]]


# ---- dates --------------------------------------------------------------------------------------------------------------


def test_untouched_default_dates_do_not_hide_requests(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="50000")
    approve(client, hr, "advance-salary", people["staff"].id, {"Title": "Adv", "Date": "2026-03-05", "Amount": "7000"})
    today = date.today().isoformat()
    body = get(client, hr, "advancesalaryreport", from_date=today, to_date=today)  # what the form sends when nobody touches the dates
    assert column(body, "Title")[0] == "Adv" and body["rows"][-1][1] == "Total" and body["rows"][-1][body["columns"].index("Amount")] == "7,000.00"
    assert get(client, hr, "advancesalaryreport", from_date="2026-04-01", to_date="2026-04-30")["rows"] == []
    assert len(get(client, hr, "advancesalaryreport", from_date="2026-03-01", to_date="2026-03-31")["rows"]) == 2  # the request and the Total line
    assert get(client, hr, "advancesalaryreport")["supported"] is True


def test_empty_report_says_where_the_data_would_come_from(client, auth, people):
    body = get(client, auth("super_admin"), "reimbursement")
    assert body["rows"] == [] and body["supported"] is True and "export from FlowHCM" in body["note"] and "Reimbursement" in body["note"]


def test_payroll_lists_need_the_payroll_permission(client, auth, people):
    for report_id in ("allowancereport", "loanreport", "pfledger", "OverTimeRequestForAllEmployeesReport", "salaryDistributionReport"):
        assert client.get(f"/api/v1/reports/{report_id}", headers=auth("developer")).status_code == 403
        assert client.get(f"/api/v1/reports/{report_id}", headers=auth("super_admin")).status_code == 200


# ---- allowance and deduction ----------------------------------------------------------------------------------------------


def test_allowance_report_lists_requests_recurring_lines_and_loaded_payslips(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    staff, other = people["staff"], people["other"]
    approve(client, hr, "allowance", staff.id, {"Title": "Fuel", "AllowanceType": "Car Allowance", "Date": "2026-03-10", "Amount": "4000", "IsTaxable": "Yes"})
    db.add(ListRecord(screen="payroll-recurring-allowance", cells=["Test Employee (E-1)", "Housing", "House Allowance", "9000", "Yes", "None", "No", "0", "February", "2026", ""], status=""))
    db.commit()
    loaded_slip(db, other, 2026, 3, lines={"earnings": [["Basic Salary", "40000"], ["Other Allowance", "6000"], ["Total Allowances", "46000"]], "additions": [["Pre Increment Arrears", "500"]]})
    window = dict(month_from="March", year_from="2026", month_to="March", year_to="2026")

    default = get(client, hr, "allowancereport", **window)  # no toggle: both kinds
    assert sorted(zip(column(default, "Title")[:-1], column(default, "Source")[:-1])) == [("Fuel", "Request"), ("Housing", "Recurring setup"), ("Other Allowance", "Payslip")]
    assert default["rows"][-1][1] == "Total" and default["rows"][-1][default["columns"].index("Amount")] == "19,000.00"
    only_one_off = get(client, hr, "allowancereport", t_non_recurring_allowance="ON", **window)
    assert column(only_one_off, "Title")[:-1] == ["Fuel"]
    recurring = get(client, hr, "allowancereport", t_is_recurring_allowance="ON", **window)
    assert column(recurring, "Title")[:-1] == ["Other Allowance", "Housing"]  # in employee name order
    assert column(get(client, hr, "allowancereport", taxable="Yes", **window), "Title")[:-1] == ["Fuel"]  # lines with no taxable flag are not claimed to be taxable
    february = get(client, hr, "allowancereport", month_from="January", year_from="2026", month_to="January", year_to="2026")
    assert february["rows"] == []  # the recurring allowance starts in February
    spread = get(client, hr, "allowancereport", month_from="January", year_from="2026", month_to="April", year_to="2026", t_is_recurring_allowance="ON")
    assert [d for t, d in zip(column(spread, "Title"), column(spread, "Date")) if t == "Housing"] == ["February 2026", "March 2026", "April 2026"]


def test_deduction_report_skips_attendance_loan_and_tax_lines_and_does_not_repeat_payroll_requests(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    staff, other = people["staff"], people["other"]
    salary(client, hr, staff.id, gross="50000")
    approve(client, hr, "deduction", staff.id, {"Title": "Damage", "DeductionType": "Penalty", "Date": "2026-03-10", "Amount": "300", "IsTaxable": "No"})
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr)  # its payslip carries "Deduction: Damage" built from the request
    loaded_slip(db, other, 2026, 3, deductions="9000", lines={"deductions": [["Car Dep", "5000"], ["LWP Deduction", "1000"], ["Loan", "2000"], ["Absent Deduction", "500"], ["Tax", "400"], ["Other Deductions", "100"]]})
    body = get(client, hr, "deduction", month_from="March", year_from="2026", month_to="March", year_to="2026")
    assert sorted(zip(column(body, "Title")[:-1], column(body, "Source")[:-1], column(body, "Amount")[:-1])) == [("Car Dep", "Payslip", "5,000.00"), ("Damage", "Request", "300.00")]
    assert body["rows"][-1][body["columns"].index("Amount")] == "5,300.00"


# ---- advance salary and reimbursement -----------------------------------------------------------------------------------


def test_advance_and_reimbursement_come_from_requests_and_loaded_payslips(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    staff, other = people["staff"], people["other"]
    approve(client, hr, "reimbursement", staff.id, {"Title": "Taxi", "Date": "2026-03-10", "Amount": "1500", "IncludeInPayslip": "No", "Category": "Travel", "Item": "Cab", "ReceiptNo": "R1"})
    loaded_slip(db, other, 2026, 3, lines={"additions": [["Reimbursement", "800"]], "deductions": [["Advance Salary", "2500"]]})
    advance = get(client, hr, "advancesalaryreport")
    assert column(advance, "Employee Code")[:-1] == ["E-2"] and column(advance, "Source")[:-1] == ["Payslip"] and column(advance, "Date")[0] == "March 2026"
    paid = get(client, hr, "reimbursement", t_show_grouping_employee_wise_on_by_default="ON")
    assert sorted(zip(column(paid, "Title")[:-1], column(paid, "Amount")[:-1])) == [("Reimbursement", "800.00"), ("Taxi", "1,500.00")]
    assert paid["headers"] == {"0": "Employee : Other Employee (E-2)", "1": "Employee : Test Employee (E-1)"}
    assert get(client, hr, "reimbursement")["headers"] == {}
    assert paid["rows"][-1][paid["columns"].index("Amount")] == "2,300.00"


# ---- overtime -------------------------------------------------------------------------------------------------------------


def overtime(client, hr, staff, day, **hours):
    return approve(client, hr, "overtime-request", staff.id, {"Title": "Release", "Date": day, "OvertimeType": "WeekDay Overtime", **hours})


def test_overtime_request_report_filters_by_request_status_not_employee_status(client, auth, db, people):
    hr = auth("super_admin")
    staff = people["staff"]
    overtime(client, hr, staff, "2026-03-04", WeekdayHours="2", HolidayHours="0", GazettedHours="0", SpecialHours="0")
    client.post("/api/v1/requests/overtime-request", json={"data": {"employeeId": staff.id, "values": {"Title": "Later", "Date": "2026-03-05", "WeekdayHours": "1"}}}, headers=hr)
    everything = get(client, hr, "OverTimeRequestForAllEmployeesReport")
    assert sorted(column(everything, "Status")[:-1]) == ["Approved", "Pending"] and everything["rows"][-1][1] == "Total"
    approved = get(client, hr, "OverTimeRequestForAllEmployeesReport", request_status="Approved")
    assert column(approved, "Title")[:-1] == ["Release"] and column(approved, "Weekday Hrs")[0] == "2.00"
    summary = get(client, hr, "OverTimeRequestForAllEmployeesReport", t_show_summarize_view="ON")
    assert summary["rows"][0][summary["columns"].index("Requests")] == "2" and summary["rows"][0][summary["columns"].index("Total Hrs")] == "3.00"


def test_overtime_register_formats_hours_and_groups(client, auth, db, people):
    hr = auth("super_admin")
    staff = people["staff"]
    overtime(client, hr, staff, "2026-03-04", WeekdayHours="1.5", HolidayHours="0.25", GazettedHours="0", SpecialHours="0")
    plain = get(client, hr, "manualovertimereport")
    assert plain["columns"][:5] == ["S#", "Employee Code", "Employee Name", "Date", "Overtime Type"] and column(plain, "Total Hrs") == ["1.75", "1.75"]
    clock = get(client, hr, "manualovertimereport", t_hh_mm_ss="ON")
    assert column(clock, "Total Hrs") == ["01:45:00", "01:45:00"]
    rounded = get(client, hr, "manualovertimereport", t_round_off_ot_hours="ON", extras="Station|Department")
    assert column(rounded, "Total Hrs") == ["2.00", "2.00"] and "Station" in rounded["columns"]
    grouped = get(client, hr, "manualovertimereport", t_grouping_station_wise="ON")
    assert grouped["headers"] == {"0": "Station : --"}


def test_overtime_summary_and_detail_use_the_payroll_rate(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    staff = people["staff"]
    salary(client, hr, staff.id, gross="90000")  # 90,000 / 30 days / 8 hours = 375 an hour
    overtime(client, hr, staff, "2026-03-04", WeekdayHours="3", HolidayHours="0", GazettedHours="0", SpecialHours="0")
    summary = get(client, hr, "overtimereport", month="March", year="2026", t_ot_breakup="ON")
    row = dict(zip(summary["columns"], summary["rows"][0]))
    assert (row["Employee Code"], row["Salary Period"], row["Gross Salary"], row["OT Rate / Hour"], row["OT Hours"], row["OT Amount"]) == ("E-1", "March 2026", "90,000.00", "375.00", "3.00", "1,125.00")
    assert row["Weekday Hrs"] == "3.00" and summary["rows"][-1][1] == "Total"
    assert get(client, hr, "overtimereport", month="April", year="2026")["rows"] == []
    detail = dict(zip((c := get(client, hr, "OvertimeDetailReport"))["columns"], c["rows"][0]))
    assert (detail["Date"], detail["Total Hrs"], detail["Amount"], detail["Source"]) == ("04-Mar-2026", "3.00", "1,125.00", "Request")


def test_overtime_of_a_loaded_salary_sheet_is_listed_by_month(client, auth, db, people):
    hr = auth("super_admin")
    loaded_slip(db, people["other"], 2026, 9, lines={"additions": [["Overtime", "4000"]], "attendance": {"overtime_hours": "8.00"}})
    summary = get(client, hr, "overtimereport", month="September", year="2026")
    row = dict(zip(summary["columns"], summary["rows"][0]))
    assert (row["Employee Code"], row["OT Hours"], row["OT Amount"]) == ("E-2", "8.00", "4,000.00")
    detail = get(client, hr, "OvertimeDetailReport")
    assert detail["rows"][0][detail["columns"].index("Source")] == "Payslip" and detail["rows"][0][detail["columns"].index("Amount")] == "4,000.00"


# ---- loans ----------------------------------------------------------------------------------------------------------------


def loaded_loan(db, employee, year, month, requested, installment, balance):
    loaded_slip(db, employee, year, month, lines={"loan": {"requested": requested, "installment": installment, "balance": balance}, "deductions": [["Loan", installment]]}, deductions=installment)


def test_loans_of_loaded_payslips_become_loan_balance_ledger_and_schedule(client, auth, db, people):
    hr = auth("super_admin")
    other = people["other"]
    loaded_loan(db, other, 2026, 4, "90000", "30000", "60000")
    loaded_loan(db, other, 2026, 5, "0", "30000", "30000")
    balance = get(client, hr, "loanreport")
    row = dict(zip(balance["columns"], balance["rows"][0]))
    assert (row["Code"], row["Loan Date"], row["Loan Amount"], row["Amount Repaid (Employee)"], row["Amount Pending"], row["Status"]) == ("E-2", "April 2026", "90,000", "60,000", "30,000", "Pending")
    assert balance["rows"][-1][0] == "Grand Total" and balance["rows"][-1][balance["columns"].index("Amount Pending")] == "30,000"
    assert get(client, hr, "loanreport", t_employees_with_pending_dues="ON")["rows"] != [] and get(client, hr, "loanreport", t_employees_with_cleared_dues="ON")["rows"] == []
    assert get(client, hr, "loanreport", general_loan_type="Other Loans")["rows"] == []  # loaded loans have no loan type to match

    ledger = get(client, hr, "LoanLedgerReport", month_from="April", year_from="2026", month_to="May", year_to="2026")
    assert ledger["columns"][:3] == ["S#", "Code", "Name"] and ledger["columns"][-4:] == ["Month", "Loan Issued", "Instalment Recovered", "Balance"]  # the Loan Balance layout, with the month
    months = ledger["columns"].index("Month")
    assert [(row[1], row[months:]) for row in ledger["rows"][:-1]] == [("E-2", ["April 2026", "90,000", "30,000", "60,000"]), ("E-2", ["May 2026", "0", "30,000", "30,000"])]
    assert ledger["rows"][-1][0] == "Grand Total" and ledger["rows"][-1][months + 1:months + 3] == ["90,000", "60,000"]
    assert get(client, hr, "LoanLedgerReport", month_from="June", year_from="2026", month_to="June", year_to="2026")["rows"] == []

    plain = get(client, hr, "loanSchedule")
    assert plain["rows"][0][1:3] == ["E-2", "Other Employee"] and plain["rows"][0][plain["columns"].index("Instalments Paid")] == "2" and plain["rows"][0][plain["columns"].index("Status")] == "Pending"
    schedule = get(client, hr, "loanSchedule", t_show_schedule="ON")
    assert [row[1:4] for row in schedule["rows"]] == [["April 2026", "30,000.00", "Paid"], ["May 2026", "30,000.00", "Paid"], ["June 2026", "30,000.00", "Scheduled"]]
    assert schedule["rows"][-1][4] == "0.00" and "Loan Amount : 90,000.00" in schedule["headers"]["0"]
    assert get(client, hr, "loanSchedule", from_date="2026-06-01", to_date="2026-06-30")["rows"] == []  # Loan Date filter: the loan began in April


def test_a_new_requested_loan_starts_a_separate_loan_and_cleared_ones_follow_the_toggle(client, auth, db, people):
    hr = auth("super_admin")
    other = people["other"]
    loaded_loan(db, other, 2026, 1, "100000", "15000", "85000")
    loaded_loan(db, other, 2026, 9, "600000", "90000", "510000")
    loaded_loan(db, people["staff"], 2026, 4, "20000", "20000", "0")
    body = get(client, hr, "loanreport")
    assert [(r[1], r[body["columns"].index("Loan Amount")], r[body["columns"].index("Amount Pending")]) for r in body["rows"][:-1]] == [
        ("E-2", "100,000", "85,000"), ("E-2", "600,000", "510,000"), ("E-1", "20,000", "0")]
    cleared = get(client, hr, "loanreport", t_employees_with_cleared_dues="ON")
    assert [r[1] for r in cleared["rows"][:-1]] == ["E-1"]


def test_requested_loans_are_followed_through_payroll(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="90000")
    approve(client, hr, "loan-request", people["staff"].id, {"Title": "Bike", "LoanType": "Other Loans", "LoanDate": "2026-03-01", "LoanAmount": "15000", "MonthlyRepaymentAmount": "10000", "RepaymentStartDate": "2026-03-01"})
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr)
    balance = get(client, hr, "loanreport")
    row = dict(zip(balance["columns"], balance["rows"][0]))
    assert (row["Title"], row["General Loan Type"], row["Loan Date"], row["Loan Amount"], row["Amount Repaid (Employee)"], row["Amount Pending"], row["Status"]) == ("Bike", "Other Loans", "01-Mar-26", "15,000", "10,000", "5,000", "Pending")
    assert (row["Repayment Start Date"], row["Monthly Repayment Amount (Employee)"], row["Loan End Date"]) == ("01-Mar-26", "10,000", "01-Apr-26")  # 15,000 at 10,000 a month: two instalments
    assert get(client, hr, "loanreport", general_loan_type="Other Loans")["rows"] != [] and get(client, hr, "loanreport", general_loan_type="Staff loan")["rows"] == []
    ledger = get(client, hr, "LoanLedgerReport", month_from="March", year_from="2026", month_to="March", year_to="2026")
    assert ledger["rows"][0][ledger["columns"].index("Month"):] == ["March 2026", "15,000", "10,000", "5,000"]
    schedule = get(client, hr, "loanSchedule", t_show_schedule="ON")
    assert [row[1:4] for row in schedule["rows"]] == [["March 2026", "10,000.00", "Paid"], ["April 2026", "5,000.00", "Scheduled"]]


def test_loan_balance_excel_follows_the_flowhcm_workbook(client, auth, db, people):
    import io

    import openpyxl

    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="90000")
    approve(client, hr, "loan-request", people["staff"].id, {"Title": "Bike", "LoanType": "Other Loans", "LoanDate": "2026-05-26", "LoanAmount": "50000", "MonthlyRepaymentAmount": "12500", "RepaymentStartDate": "2026-05-26", "Description": "Loan"})
    body = get(client, hr, "loanreport")
    assert body["excel"] is True and body["rows"][0][body["columns"].index("Loan End Date")] == "26-Aug-26"  # four instalments from 26 May end on 26 Aug
    assert body["rows"][0][body["columns"].index("Description")] == "Loan"
    response = client.get("/api/v1/reports/loanreport/xlsx", headers=hr)
    assert response.status_code == 200 and "LoanBalanceReport.xlsx" in response.headers["content-disposition"]
    sheet = openpyxl.load_workbook(io.BytesIO(response.content)).active
    assert sheet["C2"].value == "Loan Balance Report" and sheet["C1"].value
    header = [cell.value for cell in sheet[6]]
    assert header == ["S#", "EmployeeCode", "EmployeeName", "Station", "Description", "Department", "Group", "Designation", "VendorName", "Title", "General Loan Type", "Loan Date",
                      "Repayment Start Date", "Loan Amount", "Repayment Amount (Employee)", "Loan End Date", "Repayment Amount (Employer)", "Amount Repaid (Employee)",
                      "Amount Repaid (Employer)", "Amount Pending", "Status"]
    line = dict(zip(header, [cell.value for cell in sheet[7]]))
    assert (line["EmployeeCode"], line["Title"], line["Loan Date"], line["Loan Amount"], line["Repayment Amount (Employee)"], line["Loan End Date"], line["Amount Pending"], line["Status"]) == ("E-1", "Bike", "26-May-26", 50000, 12500, "26-Aug-26", 50000, "Pending")
    assert sheet["A9"].value == "Grand Total" and sheet["N9"].value == 50000 and sheet["T9"].value == 50000  # a blank line, then the total
    assert sheet.auto_filter.ref == "A6:U7" and sheet.freeze_panes == "D7"
    assert client.get("/api/v1/reports/attendancedetail/xlsx", headers=hr).status_code == 200  # reports without a layout of their own download the table, every cell text
    assert client.get("/api/v1/reports/loanreport/xlsx", headers=auth("employee")).status_code == 403

# ---- provident fund and voluntary pension -------------------------------------------------------------------------------


def test_provident_fund_and_vps_reports_read_payslip_lines_opening_pf_and_requests(client, auth, db, people):
    hr = auth("super_admin")
    staff = people["staff"]
    db.add(ListRecord(screen="payroll-opening-pf", cells=["Test Employee (E-1)", "2026", "January", "10000", "10000"], status=""))
    db.commit()
    for month, status in ((2, "Approved"), (3, "Approved"), (4, "Pending")):
        loaded_slip(db, staff, 2026, month, status=status, lines={"deductions": [["Provident Fund (Employee Share)", "5000"], ["Voluntary Pension Scheme (Islamic) (Employee Share)", "700"], ["PF Loan", "250"]],
                                                                     "employer": [["Provident Fund (Employer Share)", "5000"], ["Voluntary Pension Scheme (Islamic) (Employer Share)", "300"]]})
    approve(client, hr, "pf-withdrawal", staff.id, {"Date": "2026-03-20", "Amount": "4000"})
    approve(client, hr, "profit-fund", staff.id, {"Title": "Profit", "Year": "2026", "Month": "March", "Amount": "1000"})
    fund = get(client, hr, "providentfundsreport", t_show_pf_loan_details="ON")
    row = dict(zip(fund["columns"], fund["rows"][0]))
    assert (row["Code"], row["Employee's Share"], row["Organization's Share"], row["Profit"], row["Withdrawals"], row["Balance"], row["PF Loan Deducted"]) == (
        "E-1", "20,000.00", "20,000.00", "1,000.00", "4,000.00", "37,000.00", "500.00")  # the pending April payslip is not counted
    ledger = get(client, hr, "pfledger", month_from="March", year_from="2026", month_to="April", year_to="2026")
    assert [r[1] for r in ledger["rows"]] == ["Opening Balance", "March 2026"] and ledger["rows"][0][-1] == "30,000.00"  # January opening + February contributions
    assert ledger["rows"][1][-1] == "37,000.00" and ledger["rows"][1][5] == "4,000.00" and ledger["headers"]["0"].startswith("Name : Test Employee (E-1)")
    vps = get(client, hr, "VoluntaryPensionSchemeReport")
    row = dict(zip(vps["columns"], vps["rows"][0]))
    assert (row["Months"], row["Employee's VPS"], row["Employer's VPS"], row["Total"]) == ("2", "1,400.00", "600.00", "2,000.00")


# ---- salary distribution --------------------------------------------------------------------------------------------------


def test_salary_distribution_splits_the_net_salary_by_station(client, auth, db, people):
    hr = auth("super_admin")
    db.add(ListRecord(screen="payroll-salary-distribution", cells=["Test Employee (E-1)", ["NTP INV : 60", "ALP INV : 40"]], status="Active"))
    db.commit()
    loaded_slip(db, people["staff"], 2026, 3, gross="50000", net="48000")
    loaded_slip(db, people["other"], 2026, 3, gross="30000")
    body = get(client, hr, "salaryDistributionReport", month="March", year="2026")
    assert [(r[1], r[4], r[5], r[6]) for r in body["rows"][:-1]] == [("E-1", "NTP INV", "60%", "28,800.00"), ("E-1", "ALP INV", "40%", "19,200.00")]
    assert body["rows"][-1][1] == "Total" and body["rows"][-1][6] == "48,000.00" and "1 payslip(s)" in body["note"]
    assert get(client, hr, "salaryDistributionReport", month="April", year="2026")["rows"] == []


def test_listed_reports_follow_the_organisation_filters_and_payroll_setup(client, auth, db, people):
    hr = auth("super_admin")
    other = people["other"]
    loaded_loan(db, other, 2026, 4, "90000", "30000", "60000")
    db.get(Employee, other.id).station = "Karachi"
    db.commit()
    assert get(client, hr, "loanreport", station="Karachi")["rows"] != []
    assert get(client, hr, "loanreport", station="Lahore")["rows"] == []


def test_the_payroll_setup_filter_keeps_only_the_people_paid_by_exactly_that_setup(client, auth, db, people):
    from app.models import EmployeeSalary

    hr = auth("super_admin")
    db.add(EmployeeSalary(employee_id=people["staff"].id, payroll_setup="Inoviotech Pvt Ltd", monthly_gross=1000, details={}))
    db.add(EmployeeSalary(employee_id=people["other"].id, payroll_setup="PSEB Inoviotech Pvt Ltd", monthly_gross=1000, details={}))
    db.commit()
    window = {"from_date": "2026-03-02", "to_date": "2026-03-04", "month": "March", "year": "2026"}
    for report in ("penaltyreport", "dailywagessummary", "dailywagesbyattendance"):
        everyone = get(client, hr, report, **window)["employees"]
        main = get(client, hr, report, payroll_setup="Inoviotech Pvt Ltd", **window)["employees"]
        pseb = get(client, hr, report, payroll_setup="PSEB Inoviotech Pvt Ltd", **window)["employees"]
        assert (main, pseb) == (1, 1) and everyone >= 2, report  # each setup brings in only its own people
