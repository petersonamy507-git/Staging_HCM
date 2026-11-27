"""The previous system's payroll and attendance report exports, loaded into payslips, salaries, salary changes and attendance."""

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import import_xlsx as importer  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.models import AttendanceDay, Employee, EmployeeSalary, ListRecord, Payslip, ScheduleTemplate, WorkSchedule  # noqa: E402
from app.services import report_import  # noqa: E402

SUMMARY_COLUMNS = ["S#", "Salary Period", "EmployeeCode", "EmployeeName", "Status", "StationName", "DepartmentName", "EmployeeGroup", "Designation", "EmployeeStatus", "SubDepName",
                   "Early CF", "Loan Balance", "Loan Installment", "Requested Loan", "TotalAllowances", "Bonus", "LeaveEncash", "Commisions", "Expense", "Overtime Amount", "Daily Wages",
                   "Adjustments", "AbsentDeduction", "CarDep", "EOBI", "IncomeTax", "LWPDeduction", "WorkFromHome", "Deductions", "AbsenseDeduction", "MissingDeduction",
                   "ShortTimeDeduction", "PreJoiningDeduction", "postLeavingDeduction", "AdvanceSalary", "Loans", "PFLoans", "EmployeePF", "Total"]


def summary_row(number, period, code, allowances, tax, total, **others):
    values = {"S#": number, "Salary Period": period, "EmployeeCode": code, "EmployeeName": "x", "Status": "Active", "TotalAllowances": allowances, "IncomeTax": tax, "Total": total, **others}
    return [values.get(name, "0.00") for name in SUMMARY_COLUMNS]


def summary_rows():
    return [["The Apex Solutions"], ["Payroll Summary"], ["From April 2026  To September 2026"], [], [], [], SUMMARY_COLUMNS,
            summary_row(1, "August 2026", "21-10-1505", "100000.00", "5000.00", "95000.00"),
            summary_row(2, "September 2026", "021-10-1505", "100000.00", "5000.00", "92000.00", LWPDeduction="3000.00", Loans="0.00"),
            # the report pays 20,000 more than its columns explain
            summary_row(3, "September 2026", "21-10-1506", "85000.00", "1050.00", "103950.00")]


def staff(db):
    people = [Employee(code="21-10-1505", name="Hassan", punch="1505", employee_group="Synexio Technologies", station="ALP SYN"),
              Employee(code="21-10-1506", name="Aneeza", punch="1506", employee_group="Apex Solutions", station="NTP APX")]
    db.add_all(people)
    db.flush()
    return people


def test_kind_detection():
    assert importer.kind_of(summary_rows()) == "payroll-summary"
    assert importer.kind_of([["x"], ["Salary Sheet Report"]]) == "salary-sheet"
    assert importer.kind_of([["x"], ["Salary Change Report"]]) == "salary-change"
    assert importer.kind_of([["x"], ["Attendance Detail"]]) == "attendance-detail"
    assert importer.kind_of([["Payroll Comparison"]]) == "payroll-comparison"
    assert importer.ORDER.index("payroll-summary") < importer.ORDER.index("salary-sheet")


def test_payroll_summary_makes_one_payslip_per_month(db):
    hassan, aneeza = staff(db)
    first = importer.HANDLERS["payroll-summary"](db, summary_rows())
    assert first["payslips created"] == 3 and first["months"] == 2
    september = db.scalar(select(Payslip).where(Payslip.employee_id == hassan.id, Payslip.month == 9))
    assert (september.gross, september.tax, september.deductions, september.net) == (100000, 5000, 3000, 92000)
    assert [label for label, _ in september.lines["deductions"]] == ["LWP Deduction"]
    assert september.status == "Approved" and september.disbursed
    # the net the report shows is kept even when its columns do not explain it
    arrears = db.scalar(select(Payslip).where(Payslip.employee_id == aneeza.id))
    assert arrears.net == 103950 and arrears.additions == 20000 and arrears.lines["additions"][0][0] == "Pre Increment Arrears"
    again = importer.HANDLERS["payroll-summary"](db, summary_rows())
    assert again["payslips created"] == 0 and again["payslips refreshed"] == 3
    assert len(list(db.scalars(select(Payslip)))) == 3


def test_a_payslip_from_a_payroll_run_is_not_replaced(db):
    hassan, _ = staff(db)
    db.add(Payslip(employee_id=hassan.id, year=2026, month=9, payroll_setup="Apex Solutions", gross=1, net=1, created_by="Sara HR"))
    db.flush()
    result = importer.HANDLERS["payroll-summary"](db, summary_rows())
    assert result["rows skipped"] == 1
    assert db.scalar(select(Payslip).where(Payslip.employee_id == hassan.id, Payslip.month == 9)).net == 1


SHEET_COLUMNS = ["S#", "Employee Code", "Employee Name", "Department", "Sub Department", "Designation", "Station", "Employee Group", "Employee Bank", "Account Title", "Account No",
                 "Joining Date", "Payment Method", "Employer Bank", "CNIC No", "Monthly Salary", "Attendance Days", "Earned Basic", "OT Hours", "OT Amount", "Other Allowance",
                 "Gross Pay", "Loan", "Other Deduction", "Total Deduction", "Net Pay", "Total Short Time", "Total Worked Hours", "Monthly Variance"]


def sheet_rows():
    row = [1, "021-10-1505", "Hassan", "", "", "", "ALP SYN", "Synexio Technologies", "UBL", "Hassan", "0213288281579", "26 July, 2026", "Bank", "HBL", "42301-9616538-9", 100000, 28,
           90000, 0, 0, 10000, 100000, 0, 5000, 5000, 95000, 0, 40.27, 0]
    return [["The Apex Solutions"], ["Salary Sheet Report"], ["For The Month of  September 2026"], [], ["BASIC DATA"], SHEET_COLUMNS, row]


def test_salary_sheet_sets_the_salary_and_adds_attendance_to_the_payslip(db):
    hassan, _ = staff(db)
    importer.HANDLERS["payroll-summary"](db, summary_rows())
    result = importer.HANDLERS["salary-sheet"](db, sheet_rows())
    assert result["salaries created"] == 1 and result["payslips enriched with attendance"] == 1
    salary = db.scalar(select(EmployeeSalary).where(EmployeeSalary.employee_id == hassan.id))
    assert salary.monthly_gross == 100000 and salary.payroll_setup == "Synexio Technologies"
    assert salary.details["paymentMethod"] == "Bank" and salary.details["accountNo"] == "0213288281579"
    slip = db.scalar(select(Payslip).where(Payslip.employee_id == hassan.id, Payslip.month == 9))
    assert slip.lines["attendance"]["paid_days"] == "28.00" and slip.lines["earnings"][0] == ["Basic Salary", "90000.00"]
    assert slip.net == 92000  # the summary's figures stay
    # a group without a payroll setup gets one
    assert any(r.cells == ["Synexio Technologies"] for r in db.scalars(select(ListRecord).where(ListRecord.screen == "catalog-payroll-setup")))
    assert importer.HANDLERS["salary-sheet"](db, sheet_rows())["salaries refreshed"] == 1


CHANGE_COLUMNS = ["Sr#", "Employee Name", "Employee Code", "Station", "Department", "Employee Group", "Designation", "Employee Type", "Effective Date", "Salary Change Type",
                  "Incremented Amount", "Decremented Amount", "Incremented Percentage", "Decremented Percentage", "Previous Salary", "Salary After Change", "Narration"]


def change_rows():
    return [["The Apex Solutions"], ["Salary Change Report"], [], [], [], CHANGE_COLUMNS,
            [1, "( 21-10-1505 ) Hassan", "21-10-1505", "", "", "", "", "Permanent", "2026-07-26", "Incremented", "50000.00", "0.000", "27.78%", "--", "180000.00", "230000.000", "Annual Increment"],
            [2, "( 21-10-1505 ) Hassan", "021-10-1505", "", "", "", "", "Permanent", "2026-10-01", "Decremented", "0.00", "30000.000", "--", "13%", "230000.00", "200000.000", "Decrement"]]


def test_salary_changes_become_history_and_set_the_current_salary(db):
    hassan, _ = staff(db)
    importer.HANDLERS["salary-sheet"](db, sheet_rows())
    result = importer.HANDLERS["salary-change"](db, change_rows())
    assert result["salary changes created"] == 2 and result["salaries updated to the latest change"] == 1
    assert db.scalar(select(EmployeeSalary).where(EmployeeSalary.employee_id == hassan.id)).monthly_gross == 200000
    rows = list(db.scalars(select(ListRecord).where(ListRecord.screen == "req:salary-changes")))
    assert {r.status for r in rows} == {"Approved"} and {r.cells[0]["applied"] for r in rows} == {True}
    again = importer.HANDLERS["salary-change"](db, change_rows())
    assert again["salary changes created"] == 0 and again["already loaded"] == 2


ATTENDANCE_COLUMNS = ["S#", "E.Code", "P.Code", "Employee", "Shift", "Day", "Schedule Date IN", "Schedule Date OUT", "Schedule Time IN", "Schedule Time OUT", "Actual Date IN",
                      "Actual Date OUT", "Actual Time IN", "Actual Time OUT", "Remarks"]


def attendance_row(code, shift, day, actual_in, actual_out, remark, schedule=("09:00:00 PM", "06:00:00 AM")):
    nothing = "    --    "
    follow = f"{int(day[:2]) + 1:02d}{day[2:]}"
    return [1, code, "1", "x", shift, "Tuesday", day, follow, schedule[0], schedule[1], day if actual_in else nothing, follow if actual_out else nothing,
            actual_in or "00:00:00", actual_out or "00:00:00", remark]


def attendance_rows():
    night = "0900 PM  0600 AM"
    return [["The Apex Solutions"], ["Attendance Detail"], ["Dates From:01/Sep/2026 To Date 30/Sep/2026"], [], ATTENDANCE_COLUMNS,
            attendance_row("021-10-1505", night, "01/Sep/2026", "08:58:32 PM", "06:29:53 AM", "Present"),
            attendance_row("021-10-1505", night, "02/Sep/2026", "10:15:00 PM", "06:00:48 AM", "Present, Late"),
            attendance_row("021-10-1505", night, "03/Sep/2026", "08:58:07 PM", "", "Present, Time out is missing"),
            attendance_row("021-10-1505", night, "04/Sep/2026", "", "", "On Leave(Casual Leave)"),
            attendance_row("021-10-1505", night, "05/Sep/2026", "", "", "On Leave(Casual Leave)"),
            attendance_row("021-10-1505", "OFF NIGHT", "06/Sep/2026", "", "", "Holiday", ("00:00:00", "00:00:00")),
            attendance_row("021-10-1505", night, "07/Sep/2026", "", "", "Absent"),
            attendance_row("021-10-1506", "0900 AM  0600 PM", "01/Sep/2026", "09:05:00 AM", "06:10:00 PM", "Present", ("09:00:00 AM", "06:00:00 PM"))]


def test_attendance_detail_loads_punches_shifts_and_leave(db):
    hassan, aneeza = staff(db)
    result = importer.HANDLERS["attendance-detail"](db, attendance_rows())
    assert result["attendance days saved"] == 4 and result["employees"] == 2 and result["schedule templates"] == 2
    assert result["leave requests created"] == 1 and result["shifts added to the Shift Plan"] == 2
    assert result["days where the system status differs from the report"] == 0 and result["early-leaving grace (minutes)"] == 15
    first = db.scalar(select(AttendanceDay).where(AttendanceDay.employee_id == hassan.id, AttendanceDay.day == date(2026, 9, 1)))
    assert (first.date_in, first.time_in, first.date_out, first.time_out, first.source) == (date(2026, 9, 1), "20:58", date(2026, 9, 2), "06:29", "upload")
    assert first.status == "Present" and not first.flags
    late = db.scalar(select(AttendanceDay).where(AttendanceDay.employee_id == hassan.id, AttendanceDay.day == date(2026, 9, 2)))
    assert late.flags == ["Late"]
    missing = db.scalar(select(AttendanceDay).where(AttendanceDay.employee_id == hassan.id, AttendanceDay.day == date(2026, 9, 3)))
    assert missing.time_out == "" and missing.status == "Missing Attendance"
    template = db.scalar(select(ScheduleTemplate).join(WorkSchedule, WorkSchedule.schedule_name == ScheduleTemplate.name).where(WorkSchedule.employee_id == hassan.id))
    assert template.days["6"] == "OFF" and template.days["1"] == "0900 PM 0600 AM"
    leave = db.scalar(select(ListRecord).where(ListRecord.screen == "req:leave-request"))
    assert leave.cells[0]["values"]["FromDate"] == "2026-09-04" and leave.cells[0]["values"]["ToDate"] == "2026-09-05" and leave.status == "Approved"


def test_attendance_detail_can_be_loaded_again(db):
    staff(db)
    importer.HANDLERS["attendance-detail"](db, attendance_rows())
    again = importer.HANDLERS["attendance-detail"](db, attendance_rows())
    assert again["attendance days saved"] == 4
    assert len(list(db.scalars(select(AttendanceDay)))) == 4
    assert len(list(db.scalars(select(ScheduleTemplate)))) == 2 and len(list(db.scalars(select(WorkSchedule)))) == 2
    assert len(list(db.scalars(select(ListRecord).where(ListRecord.screen == "req:leave-request")))) == 1


def test_a_day_corrected_by_hand_is_kept(db):
    hassan, _ = staff(db)
    db.add(AttendanceDay(employee_id=hassan.id, day=date(2026, 9, 1), date_in=date(2026, 9, 1), time_in="21:00", date_out=date(2026, 9, 2), time_out="06:00", source="amend"))
    db.flush()
    result = importer.HANDLERS["attendance-detail"](db, attendance_rows())
    assert result["days kept (corrected by hand)"] == 1
    assert db.scalar(select(AttendanceDay).where(AttendanceDay.employee_id == hassan.id, AttendanceDay.day == date(2026, 9, 1))).time_in == "21:00"


def test_payroll_comparison_only_checks(db):
    staff(db)
    importer.HANDLERS["payroll-summary"](db, summary_rows())
    rows = [["Payroll Comparison"], ["The Apex Solutions"], ["From August 2026  To September 2026"], ["Summary"],
            ["S#", "Title Name", "August-2026", "September-2026", "Difference"],
            ["1", "Allowance/Basic", "100,000", "185,000", "85,000"], ["2", "Deduction", "5,000", "9,050", "4,050"],
            ["No. Of Payslip"], ["S#", "Title Name", "August-2026", "September-2026", "Difference"], ["1", "No Of PaySlip", "1", "2", "1"]]
    before = len(list(db.scalars(select(Payslip))))
    result = importer.HANDLERS["payroll-comparison"](db, rows)
    assert result["September 2026: payslips in the system / in the report"] == "2 / 2"
    assert result["August 2026: earnings in the system / in the report"] == "100,000 / 100,000"
    assert len(list(db.scalars(select(Payslip)))) == before
    assert report_import.kind_of(rows) == "payroll-comparison"


def report(client, headers, report_id, **params):
    return client.get(f"/api/v1/reports/{report_id}", params=params, headers=headers)


def test_loaded_data_shows_in_the_payroll_reports(client, auth, db):
    hassan, aneeza = staff(db)
    aneeza.joining_date = "2026-09-03"
    importer.HANDLERS["payroll-summary"](db, summary_rows())
    importer.HANDLERS["salary-sheet"](db, sheet_rows())
    importer.HANDLERS["salary-change"](db, change_rows())
    db.commit()
    hr = auth("hr_admin")

    sheet = report(client, hr, "salaryreport", month="September", year="2026", code="21-10-1505").json()  # the bank and breakup columns are the Salary Report's; the Salary Sheet is the short 10-column layout
    columns = sheet["columns"]
    row = dict(zip(columns, sheet["rows"][0]))
    assert row["Employee Code"] == "21-10-1505" and row["Employee Bank"] == "UBL" and row["Account No"] == "0213288281579"
    assert (row["Payment Method"], row["Employer Bank"], row["Monthly Salary"]) == ("Bank", "HBL", "100,000.00")  # the salary of that month, not the one after the October change
    assert (row["Attendance Days"], row["Earned Basic"], row["Other Allowance"], row["Gross Pay"]) == ("28.00", "90,000.00", "10,000.00", "100,000.00")
    assert (row["Total Deduction"], row["Net Pay"]) == ("8,000.00", "92,000.00")
    assert dict(zip(columns, sheet["rows"][-1]))["Net Pay"] == "92,000.00"
    short = report(client, hr, "salarysheet", month="September", year="2026", code="21-10-1505").json()
    assert short["columns"][-1] == "Net Pay" and short["rows"][0][-1] == "92,000.00"

    summary = report(client, hr, "payrollsummary", month="September", year="2026").json()
    mine = dict(zip(summary["columns"], next(r for r in summary["rows"] if r[2] == "21-10-1505")))
    assert (mine["TotalAllowances"], mine["IncomeTax"], mine["LWPDeduction"], mine["TotalDeductions"], mine["Net Salary"]) == ("100,000", "5,000", "3,000", "8,000", "92,000")
    other = dict(zip(summary["columns"], next(r for r in summary["rows"] if r[2] == "21-10-1506")))
    assert (other["TotalEarnings"], other["Net Salary"]) == ("105,000", "103,950")  # the 20,000 arrears the report paid on top are earnings (85,000 gross + 20,000)

    comparison = report(client, hr, "payrollcomparison", from_month="August", from_year="2026", to_month="September", to_year="2026").json()
    assert comparison["columns"] == ["S#", "Title Name", "August 2026", "September 2026", "Difference"]
    by_title = {row[1]: row for row in comparison["rows"]}
    assert by_title["Allowance/Basic"][2:] == ["100,000.00", "205,000.00", "105,000.00"]
    assert by_title["No Of PaySlip"][2:] == ["1", "2", "1"]
    assert by_title["LWP Deduction"][3] == "3,000.00" and by_title["Income Tax"][3:] == ["6,050.00", "1,050.00"]
    assert set(comparison["headers"].values()) >= {"Summary", "Allowances", "Deduction", "No. Of Payslip", "New Employee's Joining"}
    assert any("Aneeza (21-10-1506), Joining 03-Sep-2026" in row[1] for row in comparison["rows"])

    changes = report(client, hr, "salarychange", from_date="2026-01-01", to_date="2026-12-31").json()
    first = dict(zip(changes["columns"], changes["rows"][0]))
    assert (first["Employee Code"], first["Salary Change Type"], first["Incremented Amount"], first["Incremented Percentage"], first["Previous Salary"], first["Salary After Change"]) == (
        "21-10-1505", "Incremented", "50,000.00", "27.78%", "180,000.00", "230,000.00")
    assert first["Narration"] == "Annual Increment"


def test_attendance_detail_report_has_the_full_columns(client, auth, db):
    staff(db)
    importer.HANDLERS["attendance-detail"](db, attendance_rows())
    db.commit()
    detail = report(client, auth("hr_admin"), "attendancedetail", from_date="2026-09-01", to_date="2026-09-03", code="21-10-1505").json()
    rows = [dict(zip(detail["columns"], row)) for row in detail["rows"]]
    assert [row["Remarks"] for row in rows] == ["Present", "Present (Late)", "Missing Attendance"]
    first = rows[0]
    assert (first["Punch Code"], first["Shift"], first["Day"], first["Date"]) == ("1505", "0900 PM 0600 AM", "Tuesday", "01-Sep-2026")
    assert (first["Schedule In"], first["Actual In"], first["Actual Out"], first["Actual Date Out"], first["Worked"]) == ("21:00", "20:58", "06:29", "02-Sep-2026", "09:31")
    assert (first["Excess Time"], rows[1]["Late Time"]) == ("00:31", "01:15")
    # the columns of the original report that were missing: the schedule's out date, time worked outside the shift, vendor and department code
    assert (first["Schedule Date Out"], first["OT Before Time"], first["OT After Time"]) == ("02-Sep-2026", "00:02", "00:29")
    assert {"Department Code", "Cost Center Code", "Vendor", "In Location", "Out Location", "Approved OverTime", "Calculated OverTime"} <= set(detail["columns"])


def test_payroll_comparison_of_one_month_compares_it_with_the_month_before(client, auth, db):
    staff(db)
    importer.HANDLERS["payroll-summary"](db, summary_rows())
    db.commit()
    hr = auth("hr_admin")
    month = report(client, hr, "payrollcomparison", month="September", year="2026").json()
    assert month["columns"][2:] == ["August 2026", "September 2026", "Difference"]
    year = report(client, hr, "payrollcomparison", month="September", year="2026", variance_type="Year").json()
    assert year["columns"][2:] == ["September 2025", "September 2026", "Difference"]


def test_fill_missing_schedule_days_puts_shift_on_weekdays_and_off_on_weekends(db):
    # November 2026: days 3 and 4 are Tue/Wed (missing on the hand-made night roster); 7 and 8 are Sat/Sun.
    db.add(ScheduleTemplate(
        name="09:00 PM - 06:00 AM", year=2026, month=11, created_by="test",
        days={"1": "0900 PM 0600 AM", "2": "0900 PM 0600 AM", "5": "0900 PM 0600 AM"},
    ))
    db.flush()
    changed = report_import.fill_missing_schedule_days(db)
    assert len(changed) == 1 and changed[0]["filled"] == 27
    days = db.scalar(select(ScheduleTemplate)).days
    assert days["3"] == "0900 PM 0600 AM" and days["4"] == "0900 PM 0600 AM"
    assert days["7"] == "OFF" and days["8"] == "OFF"
    assert len(days) == 30
    assert report_import.fill_missing_schedule_days(db) == []  # a second pass changes nothing


def test_fix_weekday_off_days_puts_usual_shift_on_tue_wed(db):
    # November 2026 Tue/Wed were OFF from a bad copy of October day numbers; weekends stay OFF.
    db.add(ScheduleTemplate(
        name="08:00 PM - 05:00 AM", year=2026, month=11, created_by="test",
        days={
            "2": "0800 PM 0500 AM", "3": "OFF", "4": "OFF", "5": "0800 PM 0500 AM",
            "7": "OFF", "8": "OFF", "10": "OFF",
        },
    ))
    db.flush()
    changed = report_import.fix_weekday_off_days(db)
    assert len(changed) == 1 and set(changed[0]["days"]) == {"3", "4", "10"}
    days = db.scalar(select(ScheduleTemplate)).days
    assert days["3"] == days["4"] == days["10"] == "0800 PM 0500 AM"
    assert days["7"] == "OFF" and days["8"] == "OFF"
    assert report_import.fix_weekday_off_days(db) == []
