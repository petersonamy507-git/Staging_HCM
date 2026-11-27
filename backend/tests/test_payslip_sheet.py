"""The Employee Payslip Detail sheet (FlowHCM's PayrollFTMO workbook) that Process Payroll downloads after Run Payroll."""

from io import BytesIO

import openpyxl

from app.models import ListRecord
from tests.test_payroll import SETUP, approve, configure, salary, slip_for

API = "/api/v1/payroll"


def made_a_payslip(client, auth, db, people):
    hr = auth("super_admin")
    configure(db)
    staff = people["staff"].id
    salary(client, hr, staff)
    db.add(ListRecord(screen="payroll-recurring-allowance", cells=["Test Employee (E-1)", "Fuel", "Car Allowance", "5000", "Yes", "None", "No", "0", "None", "None", ""], status=""))
    db.commit()
    approve(client, hr, "bonus", staff, {"Title": "Q1", "Date": "2026-03-10", "BonusType": "Percentage of Monthly Gross Salary", "Amount": "50", "IsTaxable": "Yes"})
    approve(client, hr, "advance-salary", staff, {"Title": "Adv", "Date": "2026-03-05", "Amount": "10000"})
    client.post(f"{API}/run", json={"year": 2026, "month": 3}, headers=hr)
    return hr


def sheet(client, headers, **params):
    return client.get(f"{API}/payslips/sheet", params={"year": 2026, "month": 3, **params}, headers=headers)


def test_the_sheet_has_the_flowhcm_layout_and_the_payslip_amounts(client, auth, db, people):
    people["staff"].joining_date = "2025-08-22"
    db.commit()
    hr = made_a_payslip(client, auth, db, people)
    response = sheet(client, hr)
    assert response.status_code == 200
    assert response.headers["content-disposition"] == 'attachment; filename="PayrollFTMOMar26-InoviotechPvtLtd.xlsx"'
    book = openpyxl.load_workbook(BytesIO(response.content))
    ws = book["Employee Payslip Detail"]
    assert (ws["C1"].value, ws["C2"].value, ws["C3"].value) == ("Inoviotech Pvt Ltd", "Employee Payslip Detail", "Payslip for the Month of March 2026")
    header = [cell.value for cell in ws[7]]
    assert header[:11] == ["Employee Code", "Employee Name", "StationName", "EmployeeGroup", "DepartmentName", "DesignationName", "DateOfJoining", "PayslipPeriod", "PayrollStartDate", "PayrollEndDate", "PayrollSetupName"]
    assert header[11:21] == ["TotalPresent", "TotalAbsent", "TotalLeave", "TotalLeaveWithoutPay", "TotalSandwichDays", "ExemptedAbsentDays", "PresentOnHoliday", "OffDays", "GazzettedHoliday", "SpecialHoliday"]
    assert header[21] == "BasicSalary" and header[-1] == "TotalSalary" and header[-2] == "Total Deductions"
    assert {"Fuel", "Bonus", "Total Earnings", "EOBI", "Advance", "IncomeTax"} <= set(header)
    row = dict(zip(header, [cell.value for cell in ws[8]]))
    assert (row["Employee Code"], row["Employee Name"], row["PayslipPeriod"], row["PayrollSetupName"]) == ("E-1", "Test Employee", "Monthly Payslip", SETUP)
    assert (row["PayrollStartDate"], row["PayrollEndDate"]) == ("2026-3-1", "2026-3-31")
    assert row["DateOfJoining"] == "2025-8-22"  # written like the payroll dates next to it
    assert (row["BasicSalary"], row["Fuel"], row["Bonus"], row["EOBI"], row["Advance"]) == (54000, 5000, 45000, 370, 10000)
    assert row["Total Earnings"] == 90000 + 50000 and row["Total Deductions"] == row["EOBI"] + row["Advance"] + row["IncomeTax"]
    assert row["TotalSalary"] == row["Total Earnings"] - row["Total Deductions"]
    assert ws.max_row == 8
    merged = {str(r) for r in ws.merged_cells.ranges}
    assert {"C1:L1", "C2:L2", "C3:L3", "K6:U6"} <= merged  # the "Other" band: the payroll setup and the attendance counts, one column further right since DateOfJoining


def test_the_payroll_setup_names_the_sheet_and_narrows_it(client, auth, db, people):
    hr = made_a_payslip(client, auth, db, people)
    named = sheet(client, hr, payroll_setup=SETUP)
    assert named.status_code == 200 and "PayrollFTMOMar26-ApexSolutions.xlsx" in named.headers["content-disposition"]
    assert openpyxl.load_workbook(BytesIO(named.content)).active["C1"].value == SETUP
    nobody = sheet(client, hr, payroll_setup="Nobody Ltd")
    assert nobody.status_code == 404 and "Nobody Ltd" in nobody.json()["detail"] and f"{SETUP} (1)" in nobody.json()["detail"]  # says which setups the month does have
    assert sheet(client, hr, payroll_setup="--ALL--").status_code == 200


def test_no_payslips_is_a_clear_message_and_only_payroll_readers_may_download(client, auth, db, people):
    hr = made_a_payslip(client, auth, db, people)
    empty = sheet(client, hr, month=4)
    assert empty.status_code == 404 and "Run Payroll for that month" in empty.json()["detail"]
    assert sheet(client, auth("employee")).status_code == 403
    assert client.get(f"{API}/payslips/sheet", params={"year": 2026, "month": 3}).status_code == 401


def test_an_allowance_line_is_named_by_its_title_and_when_that_says_nothing_by_its_type():
    from app.services.payroll import allowance_label, says_car_allowance, says_transport_allowance

    assert allowance_label({"Title": "Fuel", "AllowanceType": "Others"}) == "Allowance: Fuel"
    assert allowance_label({"Title": "Allowance", "AllowanceType": "Car Allowance"}) == "Allowance: Car Allowance"  # the title says nothing: the type names the line
    assert allowance_label({"Title": "", "AllowanceType": "Medical"}) == "Allowance: Medical"
    assert allowance_label({"Title": "Allowance"}) == "Allowance: Allowance"  # no type either: as before
    assert allowance_label({"Title": "Arrears", "AllowanceType": "Car Allowance"}) == "Allowance: Arrears (Car Allowance)"  # the title does not name the car: mark it
    assert allowance_label({"Title": "Car Allowance Difference", "AllowanceType": "Car Allowance"}) == "Allowance: Car Allowance Difference"  # it already does
    assert allowance_label({"Title": "car-allowance arrears", "AllowanceType": "Car Allowance"}) == "Allowance: car-allowance arrears"
    assert allowance_label({"Title": "Fuel", "AllowanceType": "Transportation Allowance"}) == "Allowance: Fuel (Transportation Allowance)"
    assert allowance_label({"Title": "Transport Allowance Arrears", "AllowanceType": "Transportation Allowance"}) == "Allowance: Transport Allowance Arrears"
    assert all(says_car_allowance(text) for text in ("Car Allowance", "CarAllowance", "car allowance arrears standard", "Arrears Car-Allowance Difference", "Allowance: Car Allowance Standard"))
    assert all(says_transport_allowance(text) for text in ("Transportation Allowance", "transport allowance standard", "Allowance: Transport-Allowance Arrears Difference"))
    assert not any(says_transport_allowance(text) for text in ("Car Allowance", "Allowance: Allowance", "Transport", None))
    assert not any(says_car_allowance(text) for text in ("Car Dep", "Allowance: Allowance", "Transportation Allowance", "", None))


def test_every_car_allowance_line_is_added_into_one_car_allowance_column(client, auth, db, people):
    """Process Payroll > Download Sheet: Car Allowance Standard, Difference, Arrears Standard and Arrears Difference (and an Allowance whose type is Car Allowance) are one column."""
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    staff = people["staff"].id
    salary(client, hr, staff, gross="50000")
    for title, kind, amount in [("Car Allowance Standard", "Car Allowance", "10000"), ("Car Allowance Difference", "Car Allowance", "2000"),
                                ("Car Allowance Arrears Standard", "Car Allowance", "300"), ("Car Allowance Arrears Difference", "Car Allowance", "40"),
                                ("Allowance", "Car Allowance", "5"),  # a title that only says Allowance: the type names it
                                ("Arrears", "Car Allowance", "6"),  # the title does not name the car: the type does
                                ("Allowance", "Transportation Allowance", "700"), ("Fuel", "Others", "800"),
                                ("Transport Allowance Standard", "Transportation Allowance", "1000"), ("Transportation Allowance Difference", "Transportation Allowance", "200"),
                                ("Transport Allowance Arrears Standard", "Transportation Allowance", "30"), ("Transportation Allowance Arrears Difference", "Transportation Allowance", "4"),
                                ("Arrears", "Transportation Allowance", "5")]:
        approve(client, hr, "allowance", staff, {"Title": title, "AllowanceType": kind, "Amount": amount, "Date": "2026-03-10", "IsTaxable": "No"})
    client.post(f"{API}/run", json={"year": 2026, "month": 3}, headers=hr)

    payslip = slip_for(client, hr, year=2026, month=3)
    assert set(dict(payslip["lines"]["additions"])) == {  # the payslip keeps every line apart
        "Allowance: Car Allowance Standard", "Allowance: Car Allowance Difference", "Allowance: Car Allowance Arrears Standard", "Allowance: Car Allowance Arrears Difference",
        "Allowance: Car Allowance", "Allowance: Arrears (Car Allowance)", "Allowance: Transportation Allowance", "Allowance: Fuel",
        "Allowance: Transport Allowance Standard", "Allowance: Transportation Allowance Difference", "Allowance: Transport Allowance Arrears Standard",
        "Allowance: Transportation Allowance Arrears Difference", "Allowance: Arrears (Transportation Allowance)"}
    ws = openpyxl.load_workbook(BytesIO(sheet(client, hr).content)).active
    header = [cell.value for cell in ws[7]]
    assert header[21] == "BasicSalary" and header[-1] == "TotalSalary"
    assert sorted(header[22:-1]) == sorted(["SalaryArrears", "NonSalaryArrears", "CarAllowance", "TransportationAllowance", "Others", "Total Earnings", "Total Deductions", "LWP", "WFH30%", "CarDep", "Loan", "Advance", "IncomeTax"])  # one Car Allowance column, no Standard / Difference / Arrears ones
    row = dict(zip(header, [cell.value for cell in ws[8]]))
    assert row["CarAllowance"] == 10000 + 2000 + 300 + 40 + 5 + 6
    assert (row["TransportationAllowance"], row["Others"]) == (700 + 1000 + 200 + 30 + 4 + 5, 800)
    assert row["Total Earnings"] == 50000 + 12351 + 1939 + 800  # counted once
    assert row["TotalSalary"] == row["Total Earnings"] - row["Total Deductions"]
    assert ws.max_row == 8


def test_the_deduction_columns_are_lwp_wfh_car_dep_loan_advance_and_income_tax(client, auth, db, people):
    """Process Payroll > Download Sheet: LWP, WFH30%, CarDep (E-Challan under it), Loan, Advance and IncomeTax are columns of every sheet; a line is filed by its Deduction Type."""
    from app.services.payslip_sheet import deduction_column

    assert [deduction_column(*pair) for pair in [("Deduction: Deduction Request", "LWP Deduction"), ("Deduction: Deduction Request", "Work From Home"), ("Deduction: E-Challan", "Car Dep"),
                                                 ("Deduction: E Challan Deduction", ""), ("Deduction: tax", "Income Tax"), ("Deduction: Income Tax Oct-26", ""), ("LWP Deduction", ""),
                                                 ("Loan: Bike", ""), ("Loan", ""), ("Advance Salary: Adv", ""), ("Pre Joining Date Deduction", ""), ("EOBI", "")]] == [
        "LWP", "WFH30%", "CarDep", "CarDep", "IncomeTax", "IncomeTax", "LWP", "Loan", "Loan", "Advance", "PreJoiningDateDeduction", "EOBI"]
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    staff = people["staff"].id
    salary(client, hr, staff, gross="50000")
    for title, kind, amount in [("Deduction Request", "LWP Deduction", "100"), ("Deduction Request", "Work From Home", "20"), ("E-Challan", "Car Dep", "3"), ("Car Dep", "Car Dep", "4"),
                                ("Fine", "Other", "2"), ("Another title", "", "3")]:
        approve(client, hr, "deduction", staff, {"Title": title, "DeductionType": kind, "Amount": amount, "Date": "2026-03-10", "IsTaxable": "No"})
    client.post(f"{API}/run", json={"year": 2026, "month": 3}, headers=hr)
    ws = openpyxl.load_workbook(BytesIO(sheet(client, hr).content)).active
    header = [cell.value for cell in ws[7]]
    start = header.index("Total Earnings") + 1
    assert header[start:start + 6] == ["LWP", "WFH30%", "CarDep", "Loan", "Advance", "IncomeTax"] and header[start + 6:] == ["OtherDeduction", "Total Deductions", "TotalSalary"]
    row = dict(zip(header, [cell.value for cell in ws[8]]))
    assert (row["LWP"], row["WFH30%"], row["CarDep"], row["Loan"], row["Advance"], row["IncomeTax"], row["OtherDeduction"]) == (100, 20, 7, 0, 0, 0, 5)
    assert row["Total Deductions"] == 132 and row["TotalSalary"] == 50000 - 132  # two free titles, one column


def test_a_rejected_payslip_is_left_out_and_an_older_payslip_gets_its_attendance_worked_out(client, auth, db, people):
    from app.models import Payslip

    hr = made_a_payslip(client, auth, db, people)
    slip = db.query(Payslip).one()
    slip.lines = {**slip.lines, "attendance": {"paid_days": "20", "absent": 2}}  # made before the counts were stored
    db.commit()
    assert sheet(client, hr).status_code == 200
    slip.status = "Rejected"
    db.commit()
    assert sheet(client, hr).status_code == 404


def test_arrears_types_have_their_own_columns():
    from app.services.payslip_sheet import earning_column

    assert earning_column("Arrears", "Salary Arrears") == "SalaryArrears"
    assert earning_column("Anything", "Non Salary Arrears") == "NonSalaryArrears"
    assert earning_column("Arrears", "Other Arrears") == "SalaryArrears"  # old requests


def test_other_arrears_never_makes_a_column():
    from app.services.payslip_sheet import earning_column

    assert earning_column("Other Arrears", "") == "SalaryArrears"


def test_car_and_transport_lines_never_land_in_the_arrears_columns():
    from app.services.payslip_sheet import earning_column

    for title in ("Car Allowance Standard", "car allowance difference", "Car Allowance Arrears Standard", "Car Arrears Difference", "Car Standard"):
        for kind in ("", "Non Salary Arrears", "Salary Arrears", "Others", "Car Allowance"):
            assert earning_column(f"Allowance: {title}", kind) == "CarAllowance", (title, kind)
    for title in ("Transport Allowance Standard", "transportation allowance difference", "Transport Allowance Arrears Difference", "Transport Arrears Standard", "Transportation Difference"):
        for kind in ("", "Non Salary Arrears", "Salary Arrears", "Others", "Transportation Allowance"):
            assert earning_column(f"Allowance: {title}", kind) == "TransportationAllowance", (title, kind)
    assert earning_column("Allowance: Arrears", "Non Salary Arrears") == "NonSalaryArrears"


def test_the_tab_and_file_are_named_after_the_employee_group():
    from app.services.payslip_sheet import sheet_title

    assert sheet_title("") == "Employee Payslip Detail"
    assert sheet_title("Head Office") == "Head Office"
    assert sheet_title("A/B:C?D\E") == "A B C D E" and len(sheet_title("x" * 40)) == 31


def test_the_file_name_has_the_group_instead_of_the_company(db):
    from app.services.payslip_sheet import file_name

    assert file_name(db, 2026, 10, "", "Zenium Ink") == "PayrollFTMOOct26-ZeniumInk.xlsx"
    assert file_name(db, 2026, 10, "Inoviotech Pvt Ltd", "").endswith("-InoviotechPvtLtd.xlsx")
