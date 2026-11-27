"""Salary Setup, the payroll calculation, payslip approval/disbursement and payroll permissions."""

import json

from app.models import ListRecord, SettingValue

SETUP = "Apex Solutions"


def configure(db, **extra):
    values = {
        "basicPercent": "60", "perDayMethod": "Method 8 - Monthly Gross Salary / Fixed Days", "perDayDays": "30", "otHours": "8",
        "taxSlabs": json.dumps([{"from": "0", "to": "600000", "tax": "0", "exempted": "0", "additional": "0"},
                                {"from": "600001", "to": "1200000", "tax": "5", "exempted": "600000", "additional": "0"}]),
        "deductions": json.dumps([{"title": "EOBI", "type": "Fixed Amount", "amount": "370", "employer": "100"}]),
        **extra,
    }
    db.add_all([SettingValue(screen=f"payroll-setup:{SETUP}", field=key, value=value) for key, value in values.items()])
    db.commit()


def salary(client, headers, employee_id, gross="90000", **details):
    response = client.put(f"/api/v1/payroll/salaries/{employee_id}", json={"payroll_setup": SETUP, "monthly_gross": gross, "details": details}, headers=headers)
    assert response.status_code == 200, response.text


def approve(client, headers, screen, employee_id, values):
    created = client.post(f"/api/v1/requests/{screen}", json={"data": {"employeeId": employee_id, "values": values}}, headers=headers).json()
    assert "status" in created, created
    if created["status"] == "Pending":
        decided = client.patch(f"/api/v1/requests/{screen}/{created['id']}/decision", json={"decision": "Approved"}, headers=headers)
        assert decided.status_code == 200, decided.text
    return created["id"]


def slip_for(client, headers, code="E-1", **params):
    rows = client.get("/api/v1/payroll/payslips", params={"code": code, **params}, headers=headers).json()["items"]
    assert rows, "no payslip"
    return rows[0]


def test_only_hr_sees_salaries(client, auth, people):
    assert client.get(f"/api/v1/payroll/salaries/{people['staff'].id}", headers=auth("employee")).status_code == 403
    assert client.get("/api/v1/records/payroll-fund", headers=auth("developer")).status_code == 403
    assert client.get("/api/v1/payroll/payslips", headers=auth("developer")).status_code == 403


def test_payroll_run_combines_salary_requests_and_tax(client, auth, db, people):
    hr = auth("super_admin")
    configure(db)
    staff = people["staff"].id
    salary(client, hr, staff)
    db.add(ListRecord(screen="payroll-recurring-allowance", cells=["Test Employee (E-1)", "Fuel", "Car Allowance", "5000", "Yes", "None", "No", "0", "None", "None", ""], status=""))
    db.add(ListRecord(screen="payroll-fund", cells=["Test Employee (E-1)", "Provident Fund", "Percentage Of Basic Salary", "10", "10", "", ""], status="Active"))
    db.commit()
    approve(client, hr, "bonus", staff, {"Title": "Q1", "Date": "2026-03-10", "BonusType": "Percentage of Monthly Gross Salary", "Amount": "50", "IsTaxable": "Yes"})
    approve(client, hr, "advance-salary", staff, {"Title": "Adv", "Date": "2026-03-05", "Amount": "10000"})
    loan = approve(client, hr, "loan-request", staff, {"Title": "Bike", "LoanAmount": "15000", "MonthlyRepaymentAmount": "10000", "RepaymentStartDate": "2026-03-01"})

    run = client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr).json()
    assert run["payslips"] == 1 and any("E-2" in item for item in run["skipped"])
    slip = slip_for(client, hr, year=2026, month=3)
    deductions = dict(slip["lines"]["deductions"])
    # basic 54,000 -> PF 10% = 5,400; EOBI 370; advance 10,000; loan 10,000
    assert deductions["Provident Fund (Employee Share)"] == "5400.00" and deductions["EOBI"] == "370.00"
    assert deductions["Advance Salary: Adv"] == "10000.00" and deductions["Loan: Bike"] == "10000.00"
    assert dict(slip["lines"]["additions"]) == {"Fuel": "5000.00", "Bonus: Q1": "45000.00"}
    # annual taxable 90,000 x 12 + 45,000 = 1,125,000 -> (1,125,000 - 600,000) x 5% = 26,250 / 12 = 2,187.50
    assert float(slip["tax"]) == 2187.5
    assert float(slip["net"]) == 90000 + 50000 - 25770 - 2187.5
    assert slip["lines"]["loans"] == {str(loan): "10000.00"}

    # Approve and disburse; April only takes the 5,000 left on the loan.
    assert client.post("/api/v1/payroll/payslips/decision", json={"ids": [slip["id"]], "decision": "Approved"}, headers=hr).json()["changed"] == 1
    assert client.post("/api/v1/payroll/payslips/disburse", json={"ids": [slip["id"]]}, headers=hr).json()["changed"] == 1
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 4}, headers=hr)
    april = slip_for(client, hr, year=2026, month=4)
    assert dict(april["lines"]["deductions"])["Loan: Bike"] == "5000.00"
    rerun = client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr).json()
    assert any("already approved" in item for item in rerun["skipped"])
    assert client.delete(f"/api/v1/payroll/payslips/{slip['id']}", headers=hr).status_code == 409


def test_a_mid_cycle_joiner_is_paid_from_the_joining_date_only(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]", autoAbsence="Yes")
    salary(client, hr, people["staff"].id, gross="30000")
    people["staff"].joining_date = "2026-03-16"
    db.commit()
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr)
    slip = slip_for(client, hr, year=2026, month=3)
    lines = dict(slip["lines"]["deductions"])
    # 16 days (16 to 31 March) at 30,000 / 30 are earned; the other 14,000 is taken off, and the days before joining are not counted as absent
    assert lines["Pre Joining Date Deduction"] == "14000.00"
    assert [amount for label, amount in slip["lines"]["deductions"] if label.startswith("Absent")] == ["12000.00"]  # the 12 weekdays from the joining date, none before it
    assert slip["net"] == "4000.00"


def test_the_downloaded_payroll_sheet_follows_the_joining_date(client, auth, db, people):
    """HR's three issues on the October sheet: somebody who joined after the period is in it, a mid-cycle joiner has a full month, and the attendance counts run from the 26th."""
    import io

    import openpyxl

    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    db.add(SettingValue(screen=f"payroll-setup:{SETUP}", field="monthStartDay", value="26"))
    salary(client, hr, people["staff"].id, gross="30000")
    salary(client, hr, people["other"].id, gross="30000")
    people["staff"].joining_date = "2026-03-12"  # in the middle of the cycle 26 Feb - 25 Mar
    people["other"].joining_date = "2026-03-28"  # after it
    db.commit()
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr)
    sheet = openpyxl.load_workbook(io.BytesIO(client.get("/api/v1/payroll/payslips/sheet", params={"year": 2026, "month": 3}, headers=hr).content)).active
    header_row = next(row for row in range(1, 12) if sheet.cell(row, 1).value == "Employee Code")
    header = [sheet.cell(header_row, at).value for at in range(1, sheet.max_column + 1)]
    lines = [dict(zip(header, [sheet.cell(row, at).value for at in range(1, sheet.max_column + 1)])) for row in range(header_row + 1, sheet.max_row + 1) if sheet.cell(row, 1).value]
    assert [line["Employee Code"] for line in lines] == ["E-1"]  # issue 1: nobody who joins after 25 March
    mine = lines[0]
    assert (mine["PayrollStartDate"], mine["PayrollEndDate"]) == ("2026-2-26", "2026-3-25")
    # issue 2: 14 days (12 to 25 March) are paid at 30,000 / 30, the other 16,000 is taken off
    assert (mine["PreJoiningDateDeduction"], mine["Total Deductions"], mine["TotalSalary"]) == (16000, 16000, 14000)
    # issue 3: the weekdays before the 12th are not absences: 12, 13, 16 to 20 and 23 to 25 March are the only ones
    assert mine["TotalAbsent"] == 10


def test_an_uploaded_deduction_of_days_gets_its_amount_from_the_days(client, auth, db, people):
    """The Employee Deduction Excel template has Amount 0 and a Count of days (1 day of LWP): the Amount is the days at the employee's per-day pay, not an error."""
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="30000")
    row = {"employeeId": people["staff"].id, "values": {"Title": "Deductions", "Date": "2026-01-31", "Amount": "0", "Count": "1.5", "Description": "LWP", "IsTaxable": "No", "TaxPercentage": "0", "DeductionType": "LWP Deduction"}}
    made = client.post("/api/v1/requests/deduction", json={"data": row}, headers=hr)
    assert made.status_code == 201, made.text
    assert made.json()["data"]["values"]["Amount"] == "1500.00"  # 1.5 days at 30,000 / 30
    # an Amount that is filled in is kept, whatever the Count says
    row["values"] = {**row["values"], "Amount": "700", "Count": "3"}
    assert client.post("/api/v1/requests/deduction", json={"data": row}, headers=hr).json()["data"]["values"]["Amount"] == "700"
    # no Amount and no days is still refused, and so is a person with no salary to work the days from
    row["values"] = {**row["values"], "Amount": "0", "Count": "0"}
    refused = client.post("/api/v1/requests/deduction", json={"data": row}, headers=hr)
    assert refused.status_code == 422 and "greater than zero" in refused.json()["detail"]
    row["employeeId"], row["values"] = people["other"].id, {**row["values"], "Count": "1"}
    refused = client.post("/api/v1/requests/deduction", json={"data": row}, headers=hr)
    assert refused.status_code == 422 and "no salary" in refused.json()["detail"]
    # the Add Deduction form: Amount left empty, a Count of days
    form = {"employeeId": people["staff"].id, "values": {"Title": "Unpaid day", "Date": "2026-01-31", "Amount": "", "Count": "2", "DeductionType": "LWP Deduction", "IsTaxable": "No"}}
    typed = client.post("/api/v1/requests/deduction", json={"data": form}, headers=hr)
    assert typed.status_code == 201 and typed.json()["data"]["values"]["Amount"] == "2000.00"  # 2 days at 30,000 / 30
    nothing = client.post("/api/v1/requests/deduction", json={"data": {**form, "values": {**form["values"], "Count": ""}}}, headers=hr)
    assert nothing.status_code == 422 and "Count of days" in nothing.json()["detail"]  # neither an Amount nor a Count
    edited = client.put(f"/api/v1/requests/deduction/{typed.json()['id']}", json={"data": {**form, "values": {**form["values"], "Count": "3"}}}, headers=hr)
    assert edited.status_code == 200 and edited.json()["data"]["values"]["Amount"] == "3000.00"  # an Edit with the Amount emptied works it out again


def test_a_request_is_blocked_only_by_the_payslip_whose_pay_cycle_holds_its_date(client, auth, db, people):
    """With a 26th-to-25th cycle a deduction dated 27 March is paid in the April payslip: the saved March payslip must not block (or hide Delete on) it, a saved April one does."""
    from app.models import Payslip

    hr, staff = auth("super_admin"), people["staff"]
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]", monthStartDay="26")
    salary(client, hr, staff.id, gross="30000")
    db.add(Payslip(employee_id=staff.id, year=2026, month=3, payslip_type="Salary", status="Approved", payroll_setup=SETUP, disbursed=True))  # March (26 Feb - 25 Mar) is saved and paid
    db.commit()

    def row(day, title):
        return {"data": {"employeeId": staff.id, "values": {"Title": title, "Date": day, "Amount": "100", "DeductionType": "Other", "IsTaxable": "No"}}, "uploaded": True}

    blocked = client.post("/api/v1/requests/deduction", json=row("2026-03-20", "March's"), headers=hr)
    assert blocked.status_code == 409 and "March 2026" in blocked.json()["detail"]  # 20 March is in the saved March cycle
    later = client.post("/api/v1/requests/deduction", json=row("2026-03-27", "April's"), headers=hr)
    assert later.status_code == 201 and later.json()["status"] == "Approved" and later.json()["can_delete"] is True  # 27 March is in the April cycle, which is not saved
    db.add(Payslip(employee_id=staff.id, year=2026, month=4, payslip_type="Salary", status="Pending", payroll_setup=SETUP))
    db.commit()  # April is saved now
    listed = client.get("/api/v1/requests/deduction", headers=hr).json()["items"]
    assert [item["can_delete"] for item in listed] == [False] and [item["held_by"] for item in listed] == ["April 2026"]  # held by April's payroll, not March's
    assert client.delete(f"/api/v1/requests/deduction/{later.json()['id']}", headers=hr).status_code == 409
    db.query(Payslip).filter(Payslip.month == 4).delete()
    db.commit()  # April unsaved again: the approved request can go
    assert client.delete(f"/api/v1/requests/deduction/{later.json()['id']}", headers=hr).status_code == 204


def test_a_salary_change_added_by_hr_is_approved_at_once_unless_it_is_about_the_hr_login(client, auth, db, people):
    hr, boss, staff = auth("hr_admin"), auth("super_admin"), people["staff"]
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, boss, staff.id, gross="30000")
    change = {"employeeId": staff.id, "values": {"Title": "Raise", "Date": "2026-03-01", "EffectiveDate": "2026-03-01", "AmountType": "Incremented", "Amount": "5000"}}
    made = client.post("/api/v1/requests/salary-changes", json={"data": change}, headers=hr).json()
    assert made["status"] == "Approved" and made["data"]["approvals"][0]["remark"] == "Filed by HR" and made["data"]["route"] == []
    assert float(client.get(f"/api/v1/payroll/salaries/{staff.id}", headers=boss).json()["monthly_gross"]) == 35000.0  # the change is in force, nobody approved it by hand
    # the same change about the HR login's own record is not approved by that login
    people["users"]["hr_admin"].employee_id = staff.id
    db.commit()
    own = client.post("/api/v1/requests/salary-changes", json={"data": change}, headers=hr).json()
    assert own["status"] == "Pending"
    assert float(client.get(f"/api/v1/payroll/salaries/{staff.id}", headers=boss).json()["monthly_gross"]) == 35000.0


def test_hr_can_cancel_or_delete_an_approved_salary_change_until_a_payslip_used_it(client, auth, db, people):
    """Salary Changes Request > Action: Cancel and Delete put the salary back, and are offered only while no saved payslip from the change's month on used the new salary."""
    from app.models import Payslip

    hr, boss, staff, url = auth("hr_admin"), auth("super_admin"), people["staff"], "/api/v1/requests/salary-changes"
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, boss, staff.id, gross="30000")

    def gross():
        return float(client.get(f"/api/v1/payroll/salaries/{staff.id}", headers=boss).json()["monthly_gross"])

    def change(title, amount="5000", effective="2026-03-01"):
        return {"data": {"employeeId": staff.id, "values": {"Title": title, "Date": effective, "EffectiveDate": effective, "AmountType": "Incremented", "Amount": amount}}}

    first = client.post(url, json=change("Raise"), headers=hr).json()  # added by HR: approved at once
    assert first["status"] == "Approved" and gross() == 35000.0 and first["can_cancel"] is True and first["can_delete"] is True
    cancelled = client.patch(f"{url}/{first['id']}/decision", json={"decision": "Cancelled"}, headers=hr).json()
    assert cancelled["status"] == "Cancelled" and gross() == 30000.0  # the salary is back
    assert "30000" in cancelled["data"]["approvals"][-1]["remark"]
    second = client.post(url, json=change("Raise 2", "2000"), headers=hr).json()
    assert gross() == 32000.0
    assert client.delete(f"{url}/{second['id']}", headers=hr).status_code == 204 and gross() == 30000.0  # Delete puts it back too

    third = client.post(url, json=change("Raise 3"), headers=hr).json()
    db.add(Payslip(employee_id=staff.id, year=2026, month=2, payslip_type="Salary", status="Approved", payroll_setup=SETUP, disbursed=True))
    db.commit()  # an earlier month's payslip did not use the change
    assert client.get(url, headers=hr).json()["items"][0]["can_cancel"] is True
    db.add(Payslip(employee_id=staff.id, year=2026, month=3, payslip_type="Salary", status="Pending", payroll_setup=SETUP))
    db.commit()  # March is saved with the new salary
    item = next(row for row in client.get(url, headers=hr).json()["items"] if row["id"] == third["id"])
    assert item["can_cancel"] is False and item["can_delete"] is False and item["held_by"] == "March 2026"
    refused = client.patch(f"{url}/{third['id']}/decision", json={"decision": "Cancelled"}, headers=hr)
    assert refused.status_code == 409 and "already saved" in refused.json()["detail"]
    assert client.delete(f"{url}/{third['id']}", headers=hr).status_code == 409 and gross() == 35000.0

    db.query(Payslip).delete()
    db.commit()
    later = client.post(url, json=change("Later", "1000", "2027-06-01"), headers=hr).json()  # dated in the future: never applied, nothing to put back
    assert gross() == 35000.0 and later["can_cancel"] is True
    assert client.patch(f"{url}/{later['id']}/decision", json={"decision": "Cancelled"}, headers=hr).json()["status"] == "Cancelled" and gross() == 35000.0
    # a change imported from the previous system never changed this system's salary, so cancelling it must not either
    old = ListRecord(screen="req:salary-changes", status="Approved", cells=[{"employeeId": staff.id, "legacy": True, "applied": True, "requesterId": people["users"]["hr_admin"].id, "route": [], "approvals": [],
                                                                            "values": {"Title": "Increment", "Date": "2025-01-01", "AmountType": "Incremented", "Amount": "9000"}}])
    db.add(old)
    db.commit()
    assert client.patch(f"{url}/{old.id}/decision", json={"decision": "Cancelled"}, headers=hr).json()["status"] == "Cancelled" and gross() == 35000.0


def test_a_leftover_pending_payslip_of_somebody_who_joined_after_the_period_is_left_out_of_sheets_and_reports(client, auth, db, people):
    from app.models import Payslip

    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="30000")
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr)  # the old behaviour: a payslip for everybody
    people["staff"].joining_date = "2026-04-02"
    db.commit()
    assert db.query(Payslip).count() == 1  # still there, Pending
    body = client.get("/api/v1/reports/payrollsummary", params={"month": "March", "year": "2026"}, headers=hr).json()
    assert body["rows"] == []
    assert client.get("/api/v1/payroll/payslips/sheet", params={"year": 2026, "month": 3}, headers=hr).status_code == 404

def test_nobody_gets_a_payslip_for_a_period_that_ends_before_they_join(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="30000")
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr)
    assert slip_for(client, hr, year=2026, month=3)["status"] == "Pending"
    people["staff"].joining_date = "2026-04-02"
    db.commit()
    run = client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr).json()
    assert run["payslips"] == 0 and any("E-1" in item and "after this pay period" in item for item in run["skipped"])
    assert client.get("/api/v1/payroll/payslips", params={"code": "E-1", "year": 2026, "month": 3}, headers=hr).json()["items"] == []


def test_process_payroll_preview_shows_the_payslips_without_saving_them(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions=json.dumps([{"title": "EOBI", "type": "Fixed Amount", "amount": "370", "employer": "0"}]))
    salary(client, hr, people["staff"].id, gross="50000")
    salary(client, hr, people["other"].id, gross="30000")
    approve(client, hr, "deduction", people["other"].id, {"Title": "Recovery", "DeductionType": "Other", "Date": "2026-03-05", "Amount": "40000", "IsTaxable": "No"})
    body = client.post("/api/v1/payroll/preview", json={"year": 2026, "month": 3}, headers=hr).json()
    rows = {row["code"]: row for row in body["payslips"]}
    assert set(rows) == {"E-1", "E-2"} and body["notes"] == []
    first = rows["E-1"]
    assert (first["annual_salary"], first["earnings_total"], first["others_total"], first["deductions_total"], first["net"]) == ("600000.00", "50000.00", "0.00", "370.00", "49630.00")
    assert first["earnings"][0] == ["Basic Salary", "50000.00"] and first["deductions"] == [["EOBI", "370.00"]] and first["details"]["station"] is not None
    negative = rows["E-2"]
    assert negative["net"] == "-10370.00" and any("negative" in remark for remark in negative["remarks"])  # 30,000 less the 40,000 deduction and the EOBI
    assert client.get("/api/v1/payroll/payslips", headers=hr).json()["total"] == 0  # nothing was saved
    one = client.post("/api/v1/payroll/preview", json={"year": 2026, "month": 3, "employee_ids": [people["staff"].id]}, headers=hr).json()
    assert [row["code"] for row in one["payslips"]] == ["E-1"]
    assert client.post("/api/v1/payroll/preview", json={"year": 2026, "month": 3}, headers=auth("employee")).status_code == 403


def test_process_payroll_save_and_save_and_disburse(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="50000")
    salary(client, hr, people["other"].id, gross="30000")
    saved = client.post("/api/v1/payroll/save", json={"year": 2026, "month": 3, "employee_ids": [people["staff"].id, people["other"].id], "hold_ids": [people["other"].id]}, headers=hr).json()
    assert (saved["saved"], saved["disbursed"], saved["held"]) == (2, 0, 1)
    assert slip_for(client, hr, year=2026, month=3)["status"] == "Pending" and slip_for(client, hr, code="E-2", year=2026, month=3)["held"] is True
    # A saved payslip is final: saving the same people again changes nothing and the run list (preview) no longer offers them
    again = client.post("/api/v1/payroll/save", json={"year": 2026, "month": 3, "employee_ids": [people["staff"].id], "disburse": True}, headers=hr).json()
    assert (again["saved"], again["disbursed"], again["skipped_total"]) == (0, 0, 1)
    assert client.post("/api/v1/payroll/preview", json={"year": 2026, "month": 3}, headers=hr).json()["payslips"] == []
    # Unsave puts them back on the run list; Save & Disburse does not skip the approval chain: a Pending payslip waits, an auto approved one is paid (unless it is on hold)
    assert client.post("/api/v1/payroll/unsave", json={"year": 2026, "month": 3}, headers=hr).json()["unsaved"] == 2
    assert {row["code"] for row in client.post("/api/v1/payroll/preview", json={"year": 2026, "month": 3}, headers=hr).json()["payslips"]} == {"E-1", "E-2"}
    waiting = client.post("/api/v1/payroll/save", json={"year": 2026, "month": 3, "employee_ids": [people["staff"].id], "disburse": True}, headers=hr).json()
    assert (waiting["saved"], waiting["disbursed"], waiting["waiting"]) == (1, 0, 1)
    client.post("/api/v1/payroll/unsave", json={"year": 2026, "month": 3}, headers=hr)
    db.add(SettingValue(screen="approval-chains", field="employee-payslips", value=json.dumps({"mode": "auto"})))
    db.commit()
    paid = client.post("/api/v1/payroll/save", json={"year": 2026, "month": 3, "employee_ids": [people["staff"].id, people["other"].id], "hold_ids": [people["other"].id], "disburse": True}, headers=hr).json()
    assert (paid["saved"], paid["disbursed"], paid["held"]) == (2, 1, 1)  # the held one is saved but not paid
    assert slip_for(client, hr, year=2026, month=3)["disbursed"] is True and slip_for(client, hr, code="E-2", year=2026, month=3)["disbursed"] is False
    assert client.post("/api/v1/payroll/save", json={"year": 2026, "month": 3, "employee_ids": [people["staff"].id]}, headers=auth("employee")).status_code == 403
    assert client.post("/api/v1/payroll/save", json={"year": 2026, "month": 3, "employee_ids": []}, headers=hr).status_code == 422

def test_a_saved_payroll_ignores_what_is_approved_later_until_it_is_unsaved(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    staff = people["staff"].id
    salary(client, hr, staff, gross="50000")
    when = {"year": 2026, "month": 3}
    client.post("/api/v1/payroll/save", json={**when, "employee_ids": [staff]}, headers=hr)
    approve(client, hr, "deduction", staff, {"Title": "Late", "DeductionType": "Other", "Date": "2026-03-05", "Amount": "4000", "IsTaxable": "No"})
    # neither a run nor a second save touches the saved payslip, and the run list does not show it
    client.post("/api/v1/payroll/run", json=when, headers=hr)
    client.post("/api/v1/payroll/save", json={**when, "employee_ids": [staff]}, headers=hr)
    assert slip_for(client, hr, year=2026, month=3)["net"] == "50000.00"
    assert client.post("/api/v1/payroll/preview", json=when, headers=hr).json()["payslips"] == []
    # after Unsave the person is on the run list again, with the deduction, and saving applies it
    client.post("/api/v1/payroll/unsave", json={**when, "employee_ids": [staff]}, headers=hr)
    listed = client.post("/api/v1/payroll/preview", json=when, headers=hr).json()["payslips"]
    assert [row["net"] for row in listed] == ["46000.00"]
    client.post("/api/v1/payroll/save", json={**when, "employee_ids": [staff]}, headers=hr)
    assert slip_for(client, hr, year=2026, month=3)["net"] == "46000.00"


def test_an_approval_can_be_reversed_until_the_payslip_is_disbursed(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    staff = people["staff"].id
    salary(client, hr, staff, gross="50000")
    client.post("/api/v1/payroll/save", json={"year": 2026, "month": 3, "employee_ids": [staff]}, headers=hr)
    slip = slip_for(client, hr, year=2026, month=3)
    decide = lambda decision, remark="", who=hr: client.post("/api/v1/payroll/payslips/decision", json={"ids": [slip["id"]], "decision": decision, "remark": remark}, headers=who)  # noqa: E731
    assert decide("Reversed", "x").json()["changed"] == 0  # a Pending payslip has nothing to reverse
    assert decide("Approved").json()["changed"] == 1
    assert decide("Reversed").status_code == 422  # a reason is required
    assert decide("Reversed", "wrong month", auth("employee")).status_code == 403
    assert decide("Reversed", "wrong month").json()["changed"] == 1
    again = slip_for(client, hr, year=2026, month=3)
    assert again["status"] == "Pending" and again["approvals"] == [] and again["lines"]["reversed"][0]["was"] == "Approved"
    assert decide("Approved").json()["changed"] == 1  # the same approver can approve again
    assert client.post("/api/v1/payroll/payslips/disburse", json={"ids": [slip["id"]]}, headers=hr).json()["changed"] == 1
    assert decide("Reversed", "too late").json()["changed"] == 0  # paid: it stays
    assert slip_for(client, hr, year=2026, month=3)["status"] == "Approved"


def test_the_saved_payslip_list_can_be_searched_by_name_or_code(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="50000")
    salary(client, hr, people["other"].id, gross="30000")
    client.post("/api/v1/payroll/save", json={"year": 2026, "month": 3, "employee_ids": [people["staff"].id, people["other"].id]}, headers=hr)
    found = lambda text: [row["code"] for row in client.get("/api/v1/payroll/payslips", params={"year": 2026, "month": 3, "search": text}, headers=hr).json()["items"]]  # noqa: E731
    assert sorted(found("")) == ["E-1", "E-2"]
    assert found("test emp") == ["E-1"] and found("e-2") == ["E-2"] and found("nobody") == []


def test_absence_deduction_and_held_salary(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, autoAbsence="Yes", basicPercent="100", taxSlabs="[]", deductions="[]")
    staff = people["staff"].id
    salary(client, hr, staff, gross="30000")
    approve(client, hr, "hold-salary", staff, {"FromDate": "2026-03-01"})
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr)
    slip = slip_for(client, hr, year=2026, month=3)
    # No punches: every weekday of March 2026 (22) is absent; per day = 30,000 / 30.
    absent = [amount for label, amount in slip["lines"]["deductions"] if label.startswith("Absent")]
    assert absent == ["22000.00"] and slip["held"] is True
    client.post("/api/v1/payroll/payslips/decision", json={"ids": [slip["id"]], "decision": "Approved"}, headers=hr)
    assert client.post("/api/v1/payroll/payslips/disburse", json={"ids": [slip["id"]]}, headers=hr).json()["changed"] == 0


def test_salary_change_approval_updates_gross_and_employee_sees_own_payslip(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, taxSlabs="[]", deductions="[]")
    staff = people["staff"].id
    salary(client, hr, staff, gross="50000")
    approve(client, hr, "salary-changes", staff, {"Title": "Raise", "Date": "2026-03-01", "AmountType": "Incremented", "Amount": "5000"})
    assert client.get(f"/api/v1/payroll/salaries/{staff}", headers=hr).json()["monthly_gross"] == "55000.00"
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr)
    slip = slip_for(client, hr, year=2026, month=3)
    assert client.get("/api/v1/payroll/my-payslips", headers=auth("employee")).json() == []
    client.post("/api/v1/payroll/payslips/decision", json={"ids": [slip["id"]], "decision": "Approved"}, headers=hr)
    mine = client.get("/api/v1/payroll/my-payslips", headers=auth("employee")).json()
    assert len(mine) == 1 and mine[0]["gross"] == "55000.00"


def test_distribution_preview_reports_missing(client, auth, db, people):
    hr = auth("super_admin")
    db.add(ListRecord(screen="payroll-salary-distribution", cells=["Test Employee (E-1)", ["Karachi: 60", "Lahore: 40"]], status=""))
    db.commit()
    result = client.post("/api/v1/payroll/distribution/preview", json={"year": 2026, "month": 3}, headers=hr).json()
    assert result["errors"] == ["(E-2) Other Employee Salary Distribution doesn't exist"]
    assert [part["percent"] for part in result["rows"][0]["parts"]] == ["60", "40"]


def test_payslip_status_filter_and_exited_employees_stay_listed(client, auth, db, people):
    hr = auth("super_admin")
    configure(db)
    salary(client, hr, people["staff"].id)
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr)
    listed = lambda **p: client.get("/api/v1/payroll/payslips", params=p, headers=hr).json()["total"]
    assert listed(payslip_status="Pending") == 1 and listed(payslip_status="Approved") == 0
    people["staff"].account_status = "Inactive"
    db.commit()
    assert listed(payslip_status="Pending") == 1  # an inactive employee's payslip is still visible


def test_payroll_requests_need_a_positive_amount(client, auth, people):
    hr = auth("super_admin")
    mk = lambda screen, **values: client.post(f"/api/v1/requests/{screen}", json={"data": {"employeeId": people["staff"].id, "values": values}}, headers=hr).status_code
    assert mk("advance-salary", Title="x", Amount="-500") == 422 and mk("advance-salary", Title="x", Amount="0") == 422
    assert mk("loan-request", Title="x", LoanAmount="-1") == 422
    assert mk("advance-salary", Title="x", Amount="500") == 201
    assert mk("employee-resignation", ResignationDate="2026-10-10", LastWorkingDate="2026-09-01") == 422


def test_future_salary_change_waits_for_its_month(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="60000")
    approve(client, hr, "salary-changes", people["staff"].id, {"Date": "2027-06-01", "AmountType": "Decremented", "Amount": "5000"})
    assert client.get(f"/api/v1/payroll/salaries/{people['staff'].id}", headers=hr).json()["monthly_gross"] in ("60000", "60000.00", 60000)
    client.post("/api/v1/payroll/run", json={"year": 2027, "month": 6}, headers=hr)
    assert str(slip_for(client, hr, year=2027, month=6)["gross"]).startswith("55000")


def test_payroll_run_skips_a_month_already_settled(client, auth, db, people):
    from app.models import Payslip

    hr = auth("super_admin")
    configure(db)
    salary(client, hr, people["staff"].id)
    db.add(Payslip(employee_id=people["staff"].id, year=2026, month=3, payslip_type="FnF", payroll_setup=SETUP, status="Approved"))
    db.commit()
    run = client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr).json()
    assert run["payslips"] == 0 and any("final settlement" in item for item in run["skipped"])


def test_a_pending_loan_of_the_previous_system_is_deducted_every_month_until_cleared(client, auth, db, people):
    from app.models import Payslip

    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="90000")
    # February was loaded from the previous system: 25,000 of the loan is still to repay, 10,000 a month.
    db.add(Payslip(employee_id=people["staff"].id, year=2026, month=2, payslip_type="Salary", payroll_setup=SETUP, gross=90000, net=80000, status="Approved", created_by="Legacy import",
                   lines={"earnings": [], "additions": [], "deductions": [["Loan", "10000.00"]], "employer": [], "loan": {"balance": "25000.00", "installment": "10000.00", "requested": "0.00"}}))
    db.commit()

    def loan_lines(month):
        client.post("/api/v1/payroll/run", json={"year": 2026, "month": month}, headers=hr)
        slip = slip_for(client, hr, year=2026, month=month)
        detail = client.get(f"/api/v1/payroll/payslips/{slip['id']}", headers=hr).json()["lines"]
        return [amount for label, amount in detail["deductions"] if label.startswith("Loan")], detail.get("legacy_loan")

    assert loan_lines(3) == (["10000.00"], {"installment": "10000.00", "balance": "15000.00"})
    assert loan_lines(4) == (["10000.00"], {"installment": "10000.00", "balance": "5000.00"})
    assert loan_lines(5) == (["5000.00"], {"installment": "10000.00", "balance": "0.00"})  # the last instalment is only what is left
    assert loan_lines(6) == ([], None)  # cleared: nothing more comes off


def test_a_cleared_loan_of_the_previous_system_is_not_deducted(client, auth, db, people):
    from app.models import Payslip

    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="90000")
    db.add(Payslip(employee_id=people["staff"].id, year=2026, month=2, payslip_type="Salary", payroll_setup=SETUP, gross=90000, net=90000, status="Approved", created_by="Legacy import",
                   lines={"earnings": [], "additions": [], "deductions": [], "employer": [], "loan": {"balance": "0.00", "installment": "10000.00", "requested": "0.00"}}))
    db.commit()
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr)
    slip = slip_for(client, hr, year=2026, month=3)
    detail = client.get(f"/api/v1/payroll/payslips/{slip['id']}", headers=hr).json()["lines"]
    assert not [label for label, _ in detail["deductions"] if label.startswith("Loan")] and "legacy_loan" not in detail


def test_approved_loan_adjustments_change_the_instalment(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="90000")
    approve(client, hr, "loan-request", people["staff"].id, {"Title": "Bike", "LoanAmount": "15000", "MonthlyRepaymentAmount": "3000", "RepaymentStartDate": "2026-03-01"})
    adjust = lambda **values: approve(client, hr, "loan-adjustment", people["staff"].id, {"Loan": "Bike", "LoanKind": "General Loan", **values})
    adjust(Date="2026-04-10", Operation="Decrement", AdjustmentType="Temporary Change In Loan Repayment Amount", Amount="2000")
    adjust(Date="2026-05-02", Operation="Increment", AdjustmentType="Permanent Change In Loan Repayment Amount", Amount="1000")

    def loan_line(month):
        client.post("/api/v1/payroll/run", json={"year": 2026, "month": month}, headers=hr)
        slip = slip_for(client, hr, year=2026, month=month)
        lines = client.get(f"/api/v1/payroll/payslips/{slip['id']}", headers=hr).json()["lines"]["deductions"]
        return [amount for label, amount in lines if label.startswith("Loan")]

    assert loan_line(3) == ["3000.00"]
    assert loan_line(4) == ["1000.00"]  # the temporary decrement applies to April only
    assert loan_line(5) == ["4000.00"]  # the permanent increase counts from May on


def test_salary_distribution_must_add_up_to_one_hundred_percent(client, auth, db, people):
    hr = auth("super_admin")
    db.add(ListRecord(screen="payroll-salary-distribution", cells=["Test Employee (E-1)", ["Karachi : 60", "Lahore : 50"]], status="Active"))
    db.commit()
    preview = client.post("/api/v1/payroll/distribution/preview", json={"year": 2026, "month": 3}, params={"code": "E-1"}, headers=hr).json()
    assert preview["rows"] == [] and any("must be 100%" in item and "110" in item for item in preview["errors"])


def test_company_lending_rules(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    staff = people["staff"]
    salary(client, hr, staff.id, gross="60000")
    from datetime import date

    ask = lambda screen, **values: client.post(f"/api/v1/requests/{screen}", json={"data": {"employeeId": staff.id, "values": values}}, headers=hr)
    today = date.today().isoformat()

    staff.employment_status = "Probation"
    db.commit()
    assert "confirmed" in ask("advance-salary", Title="a", Date=today, Amount="1000").json()["detail"]
    staff.employment_status = "Permanent"
    db.commit()

    assert ask("advance-salary", Title="a", Date=today, Amount="40000").status_code == 201
    over = ask("loan-request", Title="l", LoanAmount="30000", MonthlyRepaymentAmount="10000", RepaymentStartDate=today)
    assert over.status_code == 422 and "one monthly gross salary" in over.json()["detail"]  # 40,000 + 30,000 > 60,000
    too_slow = ask("loan-request", Title="l", LoanAmount="15000", MonthlyRepaymentAmount="1000", RepaymentStartDate=today)
    assert too_slow.status_code == 422 and "within 5 months" in too_slow.json()["detail"]
    assert ask("loan-request", Title="l", LoanAmount="15000", MonthlyRepaymentAmount="3000", RepaymentStartDate=today).status_code == 201


def test_pay_cycle_can_run_from_the_26th_to_the_25th(client, auth, db, people):
    from datetime import date

    from app.services import attendance as att

    assert att.period_of(26, 2026, 10) == (date(2026, 9, 26), date(2026, 10, 25))
    assert att.period_of(26, 2026, 1) == (date(2025, 12, 26), date(2026, 1, 25))
    assert att.period_of(1, 2026, 2) == (date(2026, 2, 1), date(2026, 2, 28))

    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]", monthStartDay="26")
    assert att.cycle_start_day(db) == 26
    salary(client, hr, people["staff"].id, gross="60000")
    approve(client, hr, "advance-salary", people["staff"].id, {"Title": "In cycle", "Date": "2026-09-28", "Amount": "1000"})
    approve(client, hr, "advance-salary", people["staff"].id, {"Title": "Next cycle", "Date": "2026-10-26", "Amount": "2000"})
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 10}, headers=hr)
    slip = slip_for(client, hr, year=2026, month=10)
    lines = client.get(f"/api/v1/payroll/payslips/{slip['id']}", headers=hr).json()["lines"]
    assert [label for label, _ in lines["deductions"] if label.startswith("Advance")] == ["Advance Salary: In cycle"]
    assert lines["attendance"]["total_days"] == 30  # 26 Sep .. 25 Oct


def test_payslips_need_every_level_of_the_approval_chain(client, auth, db, people):
    import json

    from app.models import SettingValue

    hr, finance = auth("super_admin"), auth("hr_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    db.add(SettingValue(screen="approval-chains", field="employee-payslips", value=json.dumps({"mode": "multi", "levels": [{"type": "other", "role": "HR"}, {"type": "other", "role": "Finance"}, {"type": "other", "role": "CEO"}]})))
    db.commit()
    salary(client, hr, people["staff"].id)
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr)
    slip = slip_for(client, hr)
    decide = lambda headers: client.post("/api/v1/payroll/payslips/decision", json={"ids": [slip["id"]], "decision": "Approved"}, headers=headers).json()["changed"]
    status = lambda: slip_for(client, hr)["status"]
    assert decide(hr) == 1 and status() == "Pending"
    assert decide(hr) == 0  # the same person cannot approve twice
    assert decide(finance) == 1 and status() == "Pending"
    assert "payslip" not in " ".join(item["title"].lower() for item in client.get("/api/v1/notifications", headers=auth("employee")).json()["items"])
    assert decide(auth("finance")) == 1 and status() == "Approved"  # the third approver (the finance role has payroll approval rights)
    assert "approved" in client.get("/api/v1/notifications", headers=auth("employee")).json()["items"][0]["title"]


def test_the_employee_form_writes_the_salary_setup_and_reads_it_back(client, auth, db, people):
    from sqlalchemy import select

    from app.models import EmployeeSalary

    hr, staff, other = auth("hr_admin"), people["staff"], people["other"]
    body = {"code": staff.code, "name": staff.name, "account_status": "Active", "profile": {"_salary": {"payroll": "Apex Solutions", "type": "Monthly Salary", "monthly": "125,000"}}}
    assert client.put(f"/api/v1/employees/{staff.id}", json=body, headers=hr).status_code == 200
    db.expire_all()
    row = db.scalar(select(EmployeeSalary).where(EmployeeSalary.employee_id == staff.id))
    assert (row.payroll_setup, float(row.monthly_gross)) == ("Apex Solutions", 125000.0)  # Process Payroll now finds it
    # a salary that only exists in Salary Setup shows on the employee form, which held none
    db.add(EmployeeSalary(employee_id=other.id, payroll_setup="Orion Studios", monthly_gross=90000, details={}))
    db.commit()
    shown = client.get(f"/api/v1/employees/{other.id}", headers=hr).json()["profile"]["_salary"]
    assert (shown["payroll"], shown["monthly"]) == ("Orion Studios", "90000")


def test_process_payroll_only_reports_the_chosen_companys_people_without_a_salary(client, auth, db, people):
    from app.models import Employee

    hr = auth("hr_admin")
    people["staff"].employee_group = "Apex Solutions"
    other = db.get(Employee, people["other"].id)
    other.employee_group = "Orion Studios"
    db.commit()
    done = client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3, "payroll_setup": "Apex Solutions"}, headers=hr).json()
    assert done["payslips"] == 0
    assert any("Test Employee" in line for line in done["skipped"]) and not any("Other Employee" in line for line in done["skipped"])
    every = client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3, "payroll_setup": ""}, headers=hr).json()
    assert any("Other Employee" in line for line in every["skipped"])


def test_process_payroll_preview_only_remaining_and_move_to_fnf(client, auth, db, people):
    """Process Payroll filters: Only Remaining Employees and Move To FnF."""
    from tests.test_separation import file_exit

    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="50000")
    salary(client, hr, people["other"].id, gross="30000")
    client.post("/api/v1/payroll/save", json={"year": 2026, "month": 3, "employee_ids": [people["staff"].id]}, headers=hr)
    remaining = client.post("/api/v1/payroll/preview", json={"year": 2026, "month": 3, "only_remaining": True}, headers=hr).json()
    assert [row["code"] for row in remaining["payslips"]] == ["E-2"]
    client.post("/api/v1/payroll/unsave", json={"year": 2026, "month": 3}, headers=hr)  # saved people are not on the run list until they are unsaved
    file_exit(client, auth("hr_admin"), people["staff"].id)
    exiting = client.post("/api/v1/payroll/preview", json={"year": 2026, "month": 3, "move_to_fnf": "Yes"}, headers=hr).json()
    assert [row["code"] for row in exiting["payslips"]] == ["E-1"]
    staying = client.post("/api/v1/payroll/preview", json={"year": 2026, "month": 3, "move_to_fnf": "No"}, headers=hr).json()
    assert [row["code"] for row in staying["payslips"]] == ["E-2"]
    client.post("/api/v1/payroll/save", json={"year": 2026, "month": 3, "employee_ids": [people["staff"].id]}, headers=hr)
    listed =client.get("/api/v1/payroll/payslips", params={"year": 2026, "month": 3, "move_to_fnf": "Yes"}, headers=hr).json()
    assert [row["code"] for row in listed["items"]] == ["E-1"]


def test_overtime_uses_the_fixed_amount_per_kind_from_salary_setup(client, auth, db, people):
    """Salary Setup Fixed Amount OT rates (WD / Holiday / GH) feed the overtime line."""
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]", calculateOvertime="Yes")
    salary(client, hr, people["staff"].id, gross="48000", wdOtRate="Fixed Amount", wdOtFixed="200",
           holidayOtRate="Fixed Amount", holidayOtFixed="300", ghOtRate="Fixed Amount", ghOtFixed="400", otTimes="2")
    approve(client, hr, "overtime-request", people["staff"].id, {
        "Date": "2026-03-10", "WeekdayHours": "2", "HolidayHours": "1", "GazettedHours": "0.5", "SpecialHours": "0",
    })
    run = client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr).json()
    assert run["payslips"] == 1
    slip = slip_for(client, hr, year=2026, month=3)
    # 2×200 + 1×300 + 0.5×400 = 900
    assert dict(slip["lines"]["additions"])["Overtime (3.5 h)"] == "900.00"


def test_process_payroll_request_type_shows_only_the_payslips_this_login_made(client, auth, db, people):
    boss = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, boss, people["staff"].id, gross="31000")
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=boss)
    assert client.get("/api/v1/payroll/payslips", params={"request_type": "My Requests"}, headers=boss).json()["total"] == 1  # made by this login
    assert client.get("/api/v1/payroll/payslips", params={"request_type": "My Requests"}, headers=auth("hr_admin")).json()["total"] == 0
    assert client.get("/api/v1/payroll/payslips", params={"request_type": "ALL Requests"}, headers=auth("hr_admin")).json()["total"] == 1


def _open_month():
    from datetime import date

    today = date.today()
    return today.year, today.month  # a calendar-month payroll stays open until the 8th of the next month


def _closed_month():
    from datetime import date, timedelta

    back = date.today() - timedelta(days=70)
    return back.year, back.month  # its lock day (the 8th of the following month) has passed


def test_hr_can_unsave_the_whole_payroll_or_some_people_while_it_is_open(client, auth, db, people):
    from app.models import Payslip

    hr = auth("hr_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    first, second = people["staff"], people["other"]
    salary(client, hr, first.id, gross="31000")
    salary(client, hr, second.id, gross="40000")
    year, month = _open_month()
    when = {"year": year, "month": month}
    assert client.post("/api/v1/payroll/run", json=when, headers=hr).json()["payslips"] == 2

    some = client.post("/api/v1/payroll/unsave", json={**when, "employee_ids": [first.id]}, headers=hr).json()  # only one person, who can be saved again
    assert some["unsaved"] == 1 and db.query(Payslip).count() == 1
    assert client.post("/api/v1/payroll/run", json=when, headers=hr).json()["payslips"] >= 1
    db.expire_all()
    assert db.query(Payslip).count() == 2

    slip = db.query(Payslip).filter(Payslip.employee_id == second.id).one()
    slip.disbursed = True  # paid: stays
    db.commit()
    whole = client.post("/api/v1/payroll/unsave", json=when, headers=hr).json()  # the whole payroll
    assert whole["unsaved"] == 1 and whole["kept_total"] == 1 and "already disbursed" in whole["kept"][0]
    assert client.post("/api/v1/payroll/unsave", json={**when, "employee_ids": [first.id]}, headers=hr).status_code == 404  # nothing left to unsave
    assert client.post("/api/v1/payroll/unsave", json=when, headers=auth("employee")).status_code == 403


def test_a_closed_payroll_is_locked_for_hr_and_open_to_the_system_administrator(client, auth, db, people):
    from app.core.permissions import HR_ADMIN, ROLE_PERMISSIONS
    from app.models import Payslip
    from app.services import access

    boss, hr = auth("super_admin"), auth("hr_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, boss, people["staff"].id, gross="31000")
    year, month = _closed_month()
    when = {"year": year, "month": month}
    assert client.post("/api/v1/payroll/run", json=when, headers=boss).json()["payslips"] == 1  # the administrator may

    for refused in (client.post("/api/v1/payroll/run", json=when, headers=hr),
                    client.post("/api/v1/payroll/save", json={**when, "employee_ids": [people["staff"].id]}, headers=hr)):
        assert refused.status_code == 403 and "is closed" in refused.json()["detail"] and "system administrator" in refused.json()["detail"]
    slip = db.query(Payslip).one()
    assert client.delete(f"/api/v1/payroll/payslips/{slip.id}", headers=hr).status_code == 403
    assert "approve:payrollunlock" not in ROLE_PERMISSIONS[HR_ADMIN] and not access.may_hand_out(_hr_user(db), {"approve:payrollunlock"})

    assert client.post("/api/v1/payroll/unsave", json=when, headers=hr).json()["unsaved"] == 1  # HR may unsave at any time, even after the lock day
    assert db.query(Payslip).count() == 0


def _hr_user(db):
    from app.models import User

    return db.query(User).filter(User.role == "hr_admin").first()


def test_tax_adjustments_follow_the_payroll_lock(client, auth, db, people):
    import calendar

    boss, hr = auth("super_admin"), auth("hr_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, boss, people["staff"].id, gross="31000")

    def values(period):
        year, month = period
        return {"Year": str(year), "Month": calendar.month_name[month], "Amount": "500", "Category": "Tax Adjustment", "Description": "test"}

    def file(headers, period):
        return client.post("/api/v1/requests/tax-adjustment", json={"data": {"employeeId": people["staff"].id, "values": values(period)}}, headers=headers)

    assert file(hr, _open_month()).status_code == 201  # an open month is filed as always
    refused = file(hr, _closed_month())
    assert refused.status_code == 403 and "is closed" in refused.json()["detail"]
    made = file(boss, _closed_month())  # the system administrator may
    assert made.status_code == 201
    assert client.patch(f"/api/v1/requests/tax-adjustment/{made.json()['id']}/decision", json={"decision": "Cancelled"}, headers=hr).status_code == 403  # Cancel follows the lock too
    assert client.delete(f"/api/v1/requests/tax-adjustment/{made.json()['id']}", headers=hr).status_code == 403
    assert client.delete(f"/api/v1/requests/tax-adjustment/{made.json()['id']}", headers=boss).status_code in (204, 409)


def test_a_saved_payslip_cannot_be_edited_only_unsaved(client, auth, db, people):
    from app.models import Payslip

    hr = auth("hr_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="31000")
    year, month = _open_month()
    client.post("/api/v1/payroll/save", json={"year": year, "month": month, "employee_ids": [people["staff"].id]}, headers=hr)
    slip = db.query(Payslip).one()
    edit = {"earnings": [{"label": "Basic Salary", "amount": "1"}], "additions": [], "deductions": [], "tax": "0", "remark": "Correction"}
    assert client.patch(f"/api/v1/payroll/payslips/{slip.id}", json=edit, headers=hr).status_code == 405  # there is no Edit: Unsave, then run and save again
    db.expire_all()
    assert float(db.query(Payslip).one().net) == 31000


def test_the_sheet_can_be_downloaded_from_a_preview_before_anything_is_saved(client, auth, db, people):
    """Process Payroll > Download Sheet on a Preview: the workbook of the unsaved run, and nothing is stored."""
    from app.models import Payslip
    from sqlalchemy import func, select

    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="50000")
    body = {"year": 2026, "month": 3, "employee_ids": [people["staff"].id]}
    saved_sheet = client.get("/api/v1/payroll/payslips/sheet", params={"year": 2026, "month": 3}, headers=hr)
    assert saved_sheet.status_code == 404  # nothing is saved yet
    got = client.post("/api/v1/payroll/preview/sheet", json=body, headers=hr)
    assert got.status_code == 200, got.text
    assert got.content[:2] == b"PK" and "spreadsheetml" in got.headers["content-type"]
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(Payslip)) == 0


def test_a_disbursement_can_be_reversed_and_the_employee_goes_back_to_the_run_list(client, auth, db, people):
    """Process Payroll > Reverse Disbursement: the payslip leaves the saved list, the employee is on the Run Payroll list again, the ledger keeps the history, and only approve:payroll may do it."""
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="50000")
    client.post("/api/v1/payroll/save", json={"year": 2026, "month": 3, "employee_ids": [people["staff"].id]}, headers=hr)
    slip = slip_for(client, hr, year=2026, month=3)
    ids = {"ids": [slip["id"]]}
    client.post("/api/v1/payroll/payslips/decision", json={**ids, "decision": "Approved"}, headers=hr)
    assert client.post("/api/v1/payroll/payslips/reverse-disbursement", json=ids, headers=hr).json()["changed"] == 0  # not disbursed yet
    assert client.post("/api/v1/payroll/payslips/disburse", json=ids, headers=hr).json()["changed"] == 1
    assert client.post("/api/v1/payroll/payslips/reverse-disbursement", json=ids, headers=auth("employee")).status_code == 403
    assert client.post("/api/v1/payroll/payslips/reverse-disbursement", json={**ids, "remark": "wrong account"}, headers=hr).json()["changed"] == 1
    assert client.get("/api/v1/payroll/payslips", params={"year": 2026, "month": 3}, headers=hr).json()["items"] == []
    again = client.post("/api/v1/payroll/preview", json={"year": 2026, "month": 3}, headers=hr).json()
    assert [row["code"] for row in again["payslips"]] == ["E-1"]  # back on the run list
    ledger = client.get("/api/v1/payroll/disbursements", params={"employee_id": people["staff"].id, "year": 2026, "month": 3}, headers=hr).json()
    assert [(row["action"], row["remark"]) for row in ledger] == [("Disbursed", ""), ("Reversed", "wrong account")]


def test_employee_details_follow_the_employee_until_the_payslip_is_disbursed(client, auth, db, people):
    """Saved or unsaved, a payslip shows the employee's current details; once disbursed it keeps the ones it was paid with; reversing the disbursement releases them."""
    from app.models import Employee

    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="50000")
    params = {"year": 2026, "month": 3}
    client.post("/api/v1/payroll/save", json={**params, "employee_ids": [people["staff"].id]}, headers=hr)

    def move(station):
        db.get(Employee, people["staff"].id).station = station
        db.commit()
        return slip_for(client, hr, **params)["details"]["station"]

    assert move("Lahore") == "Lahore"  # saved, not disbursed: follows the employee
    slip = slip_for(client, hr, **params)
    ids = {"ids": [slip["id"]]}
    client.post("/api/v1/payroll/payslips/decision", json={**ids, "decision": "Approved"}, headers=hr)
    assert client.post("/api/v1/payroll/payslips/disburse", json=ids, headers=hr).json()["changed"] == 1
    assert move("Multan") == "Lahore"  # disbursed: keeps what it was paid with
    assert client.post("/api/v1/payroll/payslips/reverse-disbursement", json=ids, headers=hr).json()["changed"] == 1
    client.post("/api/v1/payroll/save", json={**params, "employee_ids": [people["staff"].id]}, headers=hr)  # saved again after the reversal
    assert slip_for(client, hr, **params)["details"]["station"] == "Multan"  # follows the employee again


def test_a_salary_change_takes_back_saved_payslips_that_are_not_disbursed(client, auth, db, people):
    """The Effective Date decides the month: a saved (not disbursed) payslip from that month on goes back to the run list so it uses the new salary; a disbursed one is never touched."""
    from datetime import date

    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    today = date.today()
    first = today.replace(day=1)
    salary(client, hr, people["staff"].id, gross="60000")
    salary(client, hr, people["other"].id, gross="60000")
    both = [people["staff"].id, people["other"].id]
    client.post("/api/v1/payroll/save", json={"year": today.year, "month": today.month, "employee_ids": both}, headers=hr)
    paid = slip_for(client, hr, code="E-2", year=today.year, month=today.month)
    client.post("/api/v1/payroll/payslips/decision", json={"ids": [paid["id"]], "decision": "Approved"}, headers=hr)
    client.post("/api/v1/payroll/payslips/disburse", json={"ids": [paid["id"]]}, headers=hr)
    for who in both:
        approve(client, hr, "salary-changes", who, {"Title": "Raise", "Date": today.isoformat(), "EffectiveDate": first.isoformat(), "AmountType": "Incremented", "Amount": "5000"})
    saved = client.get("/api/v1/payroll/payslips", params={"year": today.year, "month": today.month}, headers=hr).json()["items"]
    assert [row["code"] for row in saved] == ["E-2"]  # E-1 went back to the run list, E-2 was disbursed and stays
    run = client.post("/api/v1/payroll/preview", json={"year": today.year, "month": today.month}, headers=hr).json()
    assert [row["code"] for row in run["payslips"]] == ["E-1"] and run["payslips"][0]["earnings_total"].startswith("65000")
