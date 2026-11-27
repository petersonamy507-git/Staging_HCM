"""The bank advice file and the final disbursement workbook."""

from datetime import date

from app.models import ListRecord, Payslip
from app.services import bank_advice, report_import
from app.services.payroll import APPROVED


def _slip(db, employee, net, **extra):
    row = Payslip(employee_id=employee.id, year=2026, month=9, payslip_type="Salary", gross=net, net=net, status="Approved", **extra)
    db.add(row)
    return row


def test_the_bank_file_pays_by_bank_and_leaves_out_the_rest(db, people):
    from app.models import EmployeeSalary

    staff, other = people["staff"], people["manager"] if "manager" in people else people["other"]
    db.add(ListRecord(screen="constant-bank-branch", cells=["United Bank Limited", "Karachi", "Inoviotech Private Limited", "1", "285645785", "Inoviotech"], status=""))
    staff.employee_group = "Synexio Technologies"
    db.add(EmployeeSalary(employee_id=staff.id, payroll_setup="x", monthly_gross=1000, details={"bank": "UBL", "accountNo": "2777368633281", "processingEntity": "Inovio"}))
    _slip(db, staff, 69799.67)
    db.commit()
    rows, skipped = bank_advice.build(db, 2026, 9, [staff], "Synexio Technologies")
    assert [(r["type"], r["amount"], r["account"], r["bank_code"], r["company_account"], r["remarks"]) for r in rows] == [("FT", "69800", "368633281", "86", "285645785", "Synexio Salary (Sep-26)")]
    assert rows[0]["unique_id"] == f"{date.today():%Y%m%d}-Payroll-001" and not skipped
    assert bank_advice.to_csv(rows).decode("utf-8-sig").splitlines()[0].startswith("Company Account No,Customer Unique ID")
    assert bank_advice.build(db, 2026, 9, [staff], "", "", "Orion")[0] == []  # another processing entity
    assert bank_advice.build(db, 2026, 9, [staff], "", "", "inovio")[0][0]["name"] == staff.name


def test_a_final_disbursement_workbook_marks_payslips_paid_and_keeps_the_entity(db, people):
    from app.models import EmployeeSalary

    staff = people["staff"]
    db.add(EmployeeSalary(employee_id=staff.id, payroll_setup="x", monthly_gross=1000, details={}))
    slip = _slip(db, staff, 25000)
    db.commit()
    head = ["S#", "Salary Period", "EmployeeCode", "EmployeeName", "Employee Bank Name", "Employee Ac #", "PaymentMethod", "Net Salary", "Processing Entity", None]
    rows = [["Payroll Summary"], [], [], [], head, [1, "September 2026", staff.code, staff.name, "UBL", "2271342534436", "Bank", 25000, "Orion", "Processed on 13.10.2026"]]
    assert report_import.kind_of(rows) == "payroll-disbursement"
    result = report_import.import_payroll_disbursement(db, rows)
    assert result["payslips marked as disbursed"] == 1 and result["net salary differs from the system"] == 0
    db.refresh(slip)
    assert slip.disbursed and slip.lines["disbursement"] == {"entity": "Orion", "status": "Processed on 13.10.2026", "method": "Bank", "date": "2026-10-13"}
    salary = db.query(EmployeeSalary).one()
    assert salary.details["accountNo"] == "2271342534436" and salary.details["processingEntity"] == "Orion"
    assert slip.status in APPROVED


def test_the_allowance_change_export_lists_recurring_allowances(client, auth, db):
    db.add(ListRecord(screen="payroll-recurring-allowance", cells=["Test Employee (E-1)", "Car Allowance", "Car Allowance", "75000"], status=""))
    db.commit()
    out = client.get("/api/v1/payroll/allowance-change-export", headers=auth("hr_admin"))
    lines = out.content.decode("utf-8-sig").splitlines()
    assert out.status_code == 200 and lines[0].startswith("EmployeeCode,EmployeeName,Title") and lines[1].startswith("E-1,Test Employee,Car Allowance,Car Allowance,75000,")
    assert client.get("/api/v1/payroll/allowance-change-export", headers=auth("employee")).status_code == 403


def test_the_processing_entity_is_part_of_employee_information_and_follows_it_everywhere(client, auth, db, people):
    from app.models import EmployeeSalary

    staff = people["staff"]
    hr = auth("hr_admin")
    db.add(EmployeeSalary(employee_id=staff.id, payroll_setup="x", monthly_gross=1000, details={"bank": "UBL", "accountNo": "2777368633281", "processingEntity": "Inovio"}))
    _slip(db, staff, 25000)
    db.commit()

    assert bank_advice.build(db, 2026, 9, [staff], "", "", "Inovio")[0][0]["name"] == staff.name  # the sheet's value, until the employee has one of their own
    body = {"code": staff.code, "name": staff.name, "account_status": "Active", "profile": {"ProcessingEntity": "Orion"}}
    assert client.put(f"/api/v1/employees/{staff.id}", json=body, headers=hr).status_code == 200  # changed in Employee information, changed in the bank file
    db.expire_all()
    assert bank_advice.build(db, 2026, 9, [staff], "", "", "Inovio")[0] == []
    assert bank_advice.build(db, 2026, 9, [staff], "", "", "orion")[0][0]["name"] == staff.name


EMPLOYER_ROWS = [
    [None, None, None, None, None, "Employer Bank Name", "Employer Branch Name", "Employer Ac #", "Employer Ac Title"],
    [None, None, None, None, None, "UBL", "UBL Ameen", "285645785", "Inoviotech Private Limited"],
    [None, None, None, None, None, "UBL", "UBL Ameen", "335278318", "The Orion Studios"],
]


def test_the_employer_bank_workbook_updates_the_bank_branch_constant_and_can_be_repeated(db):
    from app.services import employer_banks, xlsx_import

    db.add(ListRecord(screen="constant-employer-bank", cells=["United Bank Limited"], status=""))
    db.add(ListRecord(screen="constant-bank-branch", cells=["United Bank Limited", "Karachi", "Inoviotech Private Limited", "1", "285645785", "Inoviotech Private Limited"], status=""))
    db.commit()
    assert xlsx_import.kind_of(EMPLOYER_ROWS) == "employer-banks"
    first = report_import.import_employer_banks(db, EMPLOYER_ROWS)
    assert first == {"employer accounts added": 1, "employer accounts updated": 1, "employer accounts unchanged": 0}
    found = {a.number: a for a in employer_banks.accounts(db)}
    assert (found["285645785"].bank, found["285645785"].branch, found["285645785"].city, found["285645785"].branch_no) == ("United Bank Limited", "UBL Ameen", "Karachi", "1")  # city and branch no kept
    assert (found["335278318"].branch, found["335278318"].title, found["335278318"].bank) == ("UBL Ameen", "The Orion Studios", "United Bank Limited")  # "UBL" becomes the bank's name in the constants
    assert report_import.import_employer_banks(db, EMPLOYER_ROWS) == {"employer accounts added": 0, "employer accounts updated": 0, "employer accounts unchanged": 2}
    assert bank_advice._company(db) == ("285645785", "Inoviotech Private Limited")  # the bank file's sender is still the company's own account


def test_the_employer_account_of_an_employee_comes_from_the_constants(client, auth, db, people):
    from app.models import EmployeeSalary
    from app.services import employer_banks

    db.add(ListRecord(screen="constant-bank-branch", cells=["United Bank Limited", "Karachi", "UBL Ameen", "1", "285645785", "Inoviotech Private Limited"], status=""))
    db.add(ListRecord(screen="constant-bank-branch", cells=["United Bank Limited", "Karachi", "UBL Ameen", "3", "335278318", "The Orion Studios"], status=""))
    db.commit()
    found = employer_banks.accounts(db)
    assert employer_banks.for_employee(found, "Orion", {}) == ("UBL", "UBL Ameen", "335278318", "The Orion Studios")  # by Processing Entity
    assert employer_banks.for_employee(found, "Inovio", {}) == ("UBL", "UBL Ameen", "285645785", "Inoviotech Private Limited")
    assert employer_banks.for_employee(found, "PSEB", {}) == ("", "", "", "")  # no account for that entity
    assert employer_banks.for_employee(found, "Orion", {"branch": "UBL Ameen - Inoviotech Private Limited"})[2] == "285645785"  # the one picked in Salary Setup wins
    assert employer_banks.for_employee(found, "", {"employerAccountNo": "335278318", "employerBank": "HBL"})[3] == "The Orion Studios"  # the number the details hold
    assert employer_banks.for_employee(found, "", {"employerBank": "UBL", "employerAccountNo": "999", "employerTitle": "Old Title"}) == ("UBL", "", "999", "Old Title")  # nothing known: the details as they are
    assert employer_banks.bank_name(found, "Orion", {}) == "UBL" and employer_banks.bank_name(found, "Orion", {"employerBank": "HBL"}) == "HBL"

    staff = people["staff"]
    db.add(EmployeeSalary(employee_id=staff.id, payroll_setup="x", monthly_gross=1000, details={"paymentMethod": "Bank", "bank": "UBL", "processingEntity": "Orion"}))
    _slip(db, staff, 25000)
    db.commit()
    body = client.get("/api/v1/reports/payrollsummary", params={"month": "September", "year": "2026"}, headers=auth("hr_admin")).json()
    mine = dict(zip(body["columns"], next(row for row in body["rows"] if row[2] == "E-1")))
    assert (mine["Employer Bank Name"], mine["Employer Branch Name"], mine["Employer Ac #"], mine["Employer Ac Title"]) == ("UBL", "UBL Ameen", "335278318", "The Orion Studios")


def test_the_processing_entity_filter_of_the_report_forms_keeps_only_that_companys_people(client, auth, db, people):
    staff = people["staff"]
    hr = auth("hr_admin")
    body = {"code": staff.code, "name": staff.name, "account_status": "Active", "profile": {"ProcessingEntity": "Orion"}}
    assert client.put(f"/api/v1/employees/{staff.id}", json=body, headers=hr).status_code == 200
    asked = {"month": "September", "year": "2026"}

    everyone = client.get("/api/v1/reports/salaryAdvice", params=asked, headers=hr).json()["employees"]
    assert everyone >= 2
    assert client.get("/api/v1/reports/salaryAdvice", params={**asked, "processing_entity": "orion"}, headers=hr).json()["employees"] == 1  # any capitals
    assert client.get("/api/v1/reports/salaryAdvice", params={**asked, "processing_entity": "Apex"}, headers=hr).json()["employees"] == 0
    assert client.get("/api/v1/reports/salaryAdvice", params={**asked, "processing_entity": "--ALL--"}, headers=hr).json()["employees"] == everyone


def test_a_report_table_downloads_as_a_workbook_with_every_cell_text(client, auth, db, people):
    import io

    import openpyxl
    from app.models import EmployeeSalary

    staff = people["staff"]
    staff.code = "006249"
    db.add(EmployeeSalary(employee_id=staff.id, payroll_setup="x", monthly_gross=1000, details={"bank": "UBL", "accountNo": "213334000123", "paymentMethod": "Bank"}))
    _slip(db, staff, 350000)
    db.commit()
    got = client.get("/api/v1/reports/salaryAdvice/xlsx", params={"month": "September", "year": "2026", "payment_method": "Bank"}, headers=auth("hr_admin"))
    assert got.status_code == 200 and got.headers["content-disposition"].endswith('NetPayables.xlsx"')
    sheet = openpyxl.load_workbook(io.BytesIO(got.content)).active
    assert [cell.value for cell in sheet[1]] == ["S#", "Employee Code", "Employee Name", "Payment Method", "Bank", "Account No", "Net Payable"]
    line = sheet[2]
    assert [cell.value for cell in line][1] == "006249" and line[5].value == "213334000123"  # leading zeros and long numbers survive
    assert all(cell.data_type == "s" and cell.number_format == "@" for cell in line)


def test_salary_advice_prints_as_a_letter_to_the_bank_and_still_downloads_the_table(client, auth, db, people):
    from app.models import EmployeeSalary

    staff = people["staff"]
    db.add(EmployeeSalary(employee_id=staff.id, payroll_setup="x", monthly_gross=1000, details={"bank": "UBL", "accountNo": "213334000123", "accountTitle": "Test Employee", "branchCode": "0101", "paymentMethod": "Bank"}))
    _slip(db, staff, 350000)
    db.commit()
    hr = auth("hr_admin")
    asked = {"month": "September", "year": "2026", "payment_method": "Bank", "format": "Default Format", "extras": "Station|Designation", "t_single_signature": "ON"}
    got = client.get("/api/v1/reports/salaryAdvice", params=asked, headers=hr).json()
    sections = got["documents"][0]["sections"]
    texts = [s["text"] for s in sections if s["type"] in ("title", "text")]
    assert "Salary Advice For The Month of September 2026" in texts and "The Manager" in texts and "Kindly debit to transfer salary amount in their account." in texts and "Best Regards" in texts
    table = next(s for s in sections if s["type"] == "table")
    assert table["columns"] == ["S#", "Employee Code", "Employee Name", "Account Title", "Station", "Designation", "Payment Method", "Account Number", "Branch Code", "Amount"]
    assert table["rows"][0][3] == "Test Employee" and table["rows"][0][-2] == "0101" and table["rows"][-1][0] == "Total Amount" and table["rows"][-1][-1] == "350,000.00"
    assert sections[-1]["pairs"] == [["Authorize Signatory", ""]]  # Single Signature
    assert got["rows"] and got["columns"][-1] == "Net Payable"  # the table behind the Excel button is unchanged
    xlsx = client.get("/api/v1/reports/salaryAdvice/xlsx", params=asked, headers=hr)
    assert xlsx.status_code == 200 and xlsx.headers["content-disposition"].endswith('NetPayables.xlsx"')


CODE_ROWS = [["nift_bank_code", "bank_name"], ["89", "MEEZAN BANK LIMITED"], ["53", "BANK ALFALAH"], ["21", "BANK ISLAMI"], ["70", "NATIONAL BANK OF PAKISTAN"]]


def test_ibft_bank_codes_fill_the_employee_bank_list_and_the_bank_file_uses_them(db, people):
    from app.models import EmployeeSalary
    from app.services import xlsx_import

    for name, code in (("Meezan Bank", ""), ("Alfalah Bank", ""), ("BankIslami Pakistan", ""), ("UBL", "1")):
        db.add(ListRecord(screen="constant-employee-bank", cells=[name, code], status=""))
    db.commit()
    assert xlsx_import.kind_of(CODE_ROWS) == "bank-codes"
    first = report_import.import_bank_codes(db, CODE_ROWS)
    assert first == {"banks added": 1, "codes set on banks already listed": 3, "banks unchanged": 0}  # National Bank is new; the others are matched by name, in any word order
    banks = {row.cells[0]: row.cells[1] for row in db.query(ListRecord).filter(ListRecord.screen == "constant-employee-bank")}
    assert banks["Meezan Bank"] == "89" and banks["Alfalah Bank"] == "53" and banks["BankIslami Pakistan"] == "21" and banks["NATIONAL BANK OF PAKISTAN"] == "70" and banks["UBL"] == "1"
    assert report_import.import_bank_codes(db, CODE_ROWS) == {"banks added": 0, "codes set on banks already listed": 0, "banks unchanged": 4}

    staff = people["staff"]
    db.add(ListRecord(screen="constant-bank-branch", cells=["United Bank Limited", "Karachi", "UBL Ameen", "1", "285645785", "Inoviotech Private Limited"], status=""))
    db.add(EmployeeSalary(employee_id=staff.id, payroll_setup="x", monthly_gross=1000, details={"bank": "Meezan Bank", "accountNo": "01234567890123", "paymentMethod": "Bank"}))
    _slip(db, staff, 50000)
    db.commit()
    rows, _ = bank_advice.build(db, 2026, 9, [staff])
    assert (rows[0]["type"], rows[0]["bank_code"], rows[0]["bank"]) == ("IBFT", "89", "Meezan Bank")  # the listed code, not a blank


def test_the_employees_and_employer_workbook_updates_bank_details_and_can_be_repeated(db, people):
    from app.models import EmployeeSalary
    from app.services import xlsx_import

    staff, other = people["staff"], people["other"]
    db.add(EmployeeSalary(employee_id=staff.id, payroll_setup="x", monthly_gross=1000, details={"bank": "UBL Chq", "accountNo": "UBL Chq", "employerBranch": "Inoviotech Private Limited"}))
    db.add(ListRecord(screen="constant-employer-bank", cells=["United Bank Limited"], status=""))
    db.add(ListRecord(screen="constant-bank-branch", cells=["United Bank Limited", "Karachi", "UBL Ameen", "1", "285645785", "Inoviotech Private Limited"], status=""))
    db.commit()  # `other` has no salary setup
    head = [None, "EmployeeCode", "EmployeeName", "EmployeeGroup", "PaymentMethod", "Employee Bank Name", "Employee Branch Code", "Employee Ac #", "Employee Ac Title", "Employer Bank Name", "Employer Branch Name", "Employer Ac #", "Employer Ac Title"]
    rows = [[None] * 13, head,
            [None, staff.code, staff.name, "G", "Bank", "UBL", None, "2262401821558", "Test Employee  ", "UBL", "UBL Ameen", "285645785", "Inoviotech Private Limited"],
            [None, other.code, other.name, "G", "Bank", "Habib Bank", None, "25827000029103", "Other Employee", "UBL", "UBL Ameen", "285645785", "Inoviotech Private Limited"],
            [None, "NOBODY-1", "Nobody", "G", "Bank", "UBL", None, "1", "Nobody", "UBL", "UBL Ameen", "285645785", "x"],
            head, [None, staff.code, staff.name, "G", "Bank", "UBL", None, "2262401821558", "Test Employee", "UBL", "UBL Ameen", "285645785", "Inoviotech Private Limited"]]  # a second sheet repeats the header
    assert xlsx_import.kind_of(rows) == "employee-bank-details"
    first = report_import.import_employee_bank_details(db, rows)
    assert first["employees updated"] == 2 and first["values replaced"] == 3 and first["rows without an employee record"] == 1 and first["not found"] == ["NOBODY-1 Nobody"]
    assert first["employees without a salary setup (bank information only)"] == 1
    db.expire_all()
    details = db.query(EmployeeSalary).one().details
    assert (details["bank"], details["accountNo"], details["accountTitle"], details["employerBranch"], details["employerAccountNo"]) == ("UBL", "2262401821558", "Test Employee", "UBL Ameen", "285645785")
    assert (details["employerBank"], details["branch"]) == ("United Bank Limited", "UBL Ameen - Inoviotech Private Limited")  # as Salary Setup lists them, not as the file writes "UBL"
    assert staff.profile["AccountNo"] == "2262401821558" and other.profile["Bank"] == "Habib Bank Limited" and other.profile["AccountTitle"] == "Other Employee"  # Employee information > Bank Information
    again = report_import.import_employee_bank_details(db, rows)
    assert again["employees updated"] == 0 and again["values replaced"] == 0


def test_the_bank_filters_of_salary_advice_keep_only_that_bank_and_branch(client, auth, db, people):
    from app.models import EmployeeSalary

    staff = people["staff"]
    db.add(ListRecord(screen="constant-bank-branch", cells=["United Bank Limited", "Karachi", "UBL Ameen", "3", "335278318", "The Orion Studios"], status=""))
    db.add(EmployeeSalary(employee_id=staff.id, payroll_setup="x", monthly_gross=1000, details={"paymentMethod": "Bank", "bank": "Meezan Bank", "accountNo": "123", "processingEntity": "Orion"}))
    _slip(db, staff, 25000)
    db.commit()
    hr = auth("hr_admin")
    asked = {"month": "September", "year": "2026"}

    def count(**more):
        return len(client.get("/api/v1/reports/salaryAdvice", params={**asked, **more}, headers=hr).json()["rows"])

    assert count(employer_s_bank="Select One", employee_s_bank="Select One", branch="Select One") == count()  # "Select One" asks for nothing
    assert count(employer_s_bank="United Bank Limited") == 1  # the Orion account is at UBL, however the bank is written
    assert count(employer_s_bank="Habib Bank Limited") == 0
    assert count(employee_s_bank="Meezan Bank") == 1 and count(employee_s_bank="Habib Bank") == 0
    assert count(branch="UBL Ameen - The Orion Studios") == 1 and count(branch="UBL Ameen - The Apex Solutions") == 0


def test_salary_advice_formats_give_the_ibft_and_ft_sheets_the_bank_takes(client, auth, db, people):
    import csv
    import io

    from app.models import EmployeeSalary

    staff, other = people["staff"], people["other"]
    db.add(ListRecord(screen="constant-bank-branch", cells=["United Bank Limited", "Karachi", "UBL Ameen", "1", "285645785", "Inoviotech Private Limited"], status=""))
    db.add(ListRecord(screen="constant-employee-bank", cells=["Habib Bank", "54"], status=""))
    db.add(EmployeeSalary(employee_id=staff.id, payroll_setup="x", monthly_gross=1000, details={"bank": "UBL", "accountNo": "2777368633281", "paymentMethod": "Bank"}))
    db.add(EmployeeSalary(employee_id=other.id, payroll_setup="x", monthly_gross=1000, details={"bank": "Habib Bank", "accountNo": "00277901000000", "paymentMethod": "Bank"}))
    _slip(db, staff, 69799.67)
    _slip(db, other, 124064)
    db.commit()
    hr = auth("hr_admin")
    asked = {"month": "September", "year": "2026", "payment_method": "Bank"}
    columns = ["Company Account No", "Customer Unique ID", "Remittance Type", "Sender Name", "Local Amount", "Beneficiary Name", "Beneficiary Account No", "Beneficiary Bank Code", "Beneficiary Bank Name",
               "Beneficiary Email ID", "Beneficiary Mobile Number", "Remarks", "UBP Consumer No", "UBP Company Code", "UBP Bill Nick"]

    ibft = client.get("/api/v1/reports/salaryAdvice", params={**asked, "format": "IBFT Sheet Format"}, headers=hr).json()
    assert ibft["columns"] == columns and ibft["csv"] is True  # the columns are the bank's, every time
    assert [(r[1][-11:], r[2], r[4], r[5], r[6], r[7], r[8]) for r in ibft["rows"]] == [("Payroll-001", "IBFT", "124064", other.name, "00277901000000", "54", "Habib Bank Limited")]
    ft = client.get("/api/v1/reports/salaryAdvice", params={**asked, "format": "FT Sheet Format"}, headers=hr).json()
    assert [(r[1][-11:], r[2], r[4], r[6], r[7], r[8]) for r in ft["rows"]] == [("Payroll-001", "FT", "69800", "368633281", "86", "UBL")]  # each sheet is numbered from 001
    both = client.get("/api/v1/reports/salaryAdvice", params={**asked, "format": "IBFT & FT Sheet Format"}, headers=hr).json()
    assert [(r[1][-11:], r[2]) for r in both["rows"]] == [("Payroll-001", "IBFT"), ("Payroll-001", "FT")] and both["csv"] is True  # both sheets in one table, each numbered from 001
    assert "IBFTandFTSheetFormat.csv" in client.get("/api/v1/reports/salaryAdvice/csv", params={**asked, "format": "IBFT & FT Sheet Format"}, headers=hr).headers["content-disposition"]
    default = client.get("/api/v1/reports/salaryAdvice", params={**asked, "format": "Default Format"}, headers=hr).json()
    assert default["csv"] is False and default["columns"][1] == "Employee Code"

    got = client.get("/api/v1/reports/salaryAdvice/csv", params={**asked, "format": "FT Sheet Format"}, headers=hr)
    assert got.status_code == 200 and "FTSheetFormat.csv" in got.headers["content-disposition"]
    lines = list(csv.reader(io.StringIO(got.content.decode("utf-8-sig"))))
    assert lines[0] == columns and lines[1][2] == "FT" and len(lines) == 2
    assert lines[1][11] == ""  # Remarks stay empty, as in the bank's sample sheets
    assert client.get("/api/v1/reports/salaryAdvice/csv", params={**asked, "format": "Default Format"}, headers=hr).status_code == 404


def test_a_bank_sheet_of_a_month_whose_payroll_is_not_saved_says_why_it_is_empty(client, auth, db, people):
    from app.models import EmployeeSalary

    staff = people["staff"]
    db.add(EmployeeSalary(employee_id=staff.id, payroll_setup="x", monthly_gross=1000, details={"bank": "UBL", "accountNo": "2777368633281", "paymentMethod": "Bank"}))
    db.add(Payslip(employee_id=staff.id, year=2026, month=10, payslip_type="Salary", gross=50000, net=50000, status="Pending"))
    db.commit()
    got = client.get("/api/v1/reports/salaryAdvice", params={"month": "October", "year": "2026", "payment_method": "Bank", "format": "FT Sheet Format"}, headers=auth("hr_admin")).json()
    assert got["rows"] == [] and "1 payslip(s) of October 2026 are still Pending" in got["note"]


def test_a_bank_changed_on_the_employee_form_is_the_bank_the_sheets_pay(client, auth, db, people):
    """Sheheryar Khan's case: Habib Bank on the employee form but UBL on the salary record kept him off the IBFT sheet."""
    from sqlalchemy import select

    from app.models import Employee, EmployeeSalary

    hr, staff = auth("super_admin"), people["staff"]
    staff.profile = {"Bank": "UBL", "AccountNo": "1111111111111", "AccountTitle": "Old Title"}
    db.add(EmployeeSalary(employee_id=staff.id, payroll_setup="x", monthly_gross=1000, details={"bank": "UBL", "accountNo": "2222222222222", "paymentMethod": "Bank"}))
    db.commit()
    body = {k: v for k, v in client.get(f"/api/v1/employees/{staff.id}", headers=hr).json().items()}
    salary = lambda: db.scalar(select(EmployeeSalary).where(EmployeeSalary.employee_id == staff.id).execution_options(populate_existing=True)).details  # noqa: E731

    assert client.put(f"/api/v1/employees/{staff.id}", json={**body, "profile": {**body["profile"], "AccountTitle": "New Title"}}, headers=hr).status_code == 200
    assert salary()["bank"] == "UBL" and salary()["accountNo"] == "2222222222222" and salary()["accountTitle"] == "New Title"  # only what the save changed

    body = client.get(f"/api/v1/employees/{staff.id}", headers=hr).json()
    assert client.put(f"/api/v1/employees/{staff.id}", json={**body, "profile": {**body["profile"], "Bank": "Habib Bank", "AccountNo": "33333333333333"}}, headers=hr).status_code == 200
    assert salary()["bank"] == "Habib Bank Limited" and salary()["accountNo"] == "33333333333333" and salary()["paymentMethod"] == "Bank"
    db.expire_all()
    _slip(db, db.get(Employee, staff.id), 5000)
    db.commit()
    rows, _ = bank_advice.build(db, 2026, 9, [db.get(Employee, staff.id)], kind="IBFT")
    assert [(r["bank"], r["account"]) for r in rows] == [("Habib Bank Limited", "33333333333333")]


def test_the_bank_on_the_employee_profile_decides_the_sheet(db, people):
    """FT or IBFT follows Employee information > Bank Information; the salary record only fills what the profile leaves blank, and never lends the account of another bank."""
    from app.models import EmployeeSalary

    staff = people["staff"]
    staff.profile = {"Bank": "Habib Bank Limited", "AccountNo": "33333333333333"}
    salary = EmployeeSalary(employee_id=staff.id, payroll_setup="x", monthly_gross=1000, details={"bank": "UBL", "accountNo": "2222222222222", "paymentMethod": "Bank"})
    db.add(salary)
    _slip(db, staff, 5000)
    db.commit()
    sheet = lambda kind: [(r["bank"], r["account"]) for r in bank_advice.build(db, 2026, 9, [staff], kind=kind)[0]]  # noqa: E731
    assert sheet("IBFT") == [("Habib Bank Limited", "33333333333333")] and sheet("FT") == []
    staff.profile = {"Bank": "Habib Bank Limited"}  # another bank and no account of it: left out, not paid to the UBL number
    db.commit()
    rows, skipped = bank_advice.build(db, 2026, 9, [staff])
    assert rows == [] and "not paid by bank transfer" in skipped[0]
    staff.profile = {}  # nothing on the profile: the salary record
    db.commit()
    assert sheet("FT") == [("UBL", "222222222")]


def test_each_line_is_paid_from_the_employees_own_company_account(db, people):
    """Orion Studios was selected but the sheet showed Inoviotech: the sender is the company account of the employee's Salary Setup, Inoviotech's only when there is none."""
    from app.models import EmployeeSalary

    db.add_all([ListRecord(screen="constant-bank-branch", cells=["United Bank Limited", "Karachi", "UBL Ameen", "1", "285645785", "Inoviotech Private Limited"], status=""),
                ListRecord(screen="constant-bank-branch", cells=["United Bank Limited", "Karachi", "UBL Ameen", "1", "335278318", "The Orion Studios"], status="")])
    staff = people["staff"]
    staff.profile = {}
    salary = EmployeeSalary(employee_id=staff.id, payroll_setup="x", monthly_gross=1000, details={"bank": "UBL", "accountNo": "2222222222222", "employerAccountNo": "335278318"})
    db.add(salary)
    _slip(db, staff, 5000)
    db.commit()
    paid_from = lambda: [(r["company_account"], r["sender"]) for r in bank_advice.build(db, 2026, 9, [staff])[0]]  # noqa: E731
    assert paid_from() == [("335278318", "THE ORION STUDIOS")]
    salary.details = {"bank": "UBL", "accountNo": "2222222222222", "employerAccountNo": "999"}  # not one of the company's accounts
    db.commit()
    assert paid_from() == [("285645785", "INOVIOTECH PRIVATE LIMITED")]
