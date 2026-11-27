"""The Separation Reasons Glossary: reasons decide rehire eligibility, cooling off and the notice deduction."""

import json
from datetime import date

from sqlalchemy import select

from app.models import Employee, ListRecord
from app.services import separation_policy as policy
from app.services import xlsx_import
from tests.test_payroll import configure, salary
from tests.test_separation import EXIT, file_exit

REASONS = json.loads(policy.SEED.read_text(encoding="utf-8"))["rows"]


def seed(db):
    result = policy.seed(db)
    db.commit()
    return result


def post_exit(client, headers, employee_id, **values):
    body = {"data": {"employeeId": employee_id, "values": {"LeavingDate": "2026-03-16", "IsClearance": "No", "ExitInterview": "No", "InactivateAfterFnf": "Yes", **values}}}
    return client.post(EXIT, json=body, headers=headers)


def test_the_glossary_has_every_reason_of_the_document(db):
    result = seed(db)
    assert result["separation reasons added"] == 70
    assert sum(r[1] == "Voluntary" for r in REASONS) == 26 and sum(r[1] == "Involuntary" for r in REASONS) == 44
    again = seed(db)
    assert again == {"separation reasons added": 0, "refreshed": 0, "old placeholders removed": 0}
    rows = policy.reasons(db)
    assert rows[("Voluntary", "Marriage")][2:6] == ["Yes", "3 Months", "1 Year", "No"]
    assert rows[("Involuntary", "Theft")][2:6] == ["No", "Permanently", "N/A", "No"]
    assert rows[("Involuntary", "NCNS")][5] == "Yes"


def test_old_placeholder_reasons_are_replaced_unless_a_request_uses_them(db):
    db.add_all([ListRecord(screen=policy.SCREEN, cells=["Voluntarily"], status="Active"), ListRecord(screen=policy.SCREEN, cells=["Other"], status="Active")])
    db.add(ListRecord(screen="req:employee-resignation", cells=[{"employeeId": "1", "values": {"ResignReason": "Other"}}], status="Approved"))
    db.commit()
    assert seed(db)["old placeholders removed"] == 1
    names = {r.cells[0] for r in db.scalars(select(ListRecord).where(ListRecord.screen == policy.SCREEN, ListRecord.is_deleted.is_(False)))}
    assert "Other" in names and "Voluntarily" not in names


def test_a_resignation_needs_a_voluntary_reason_and_the_notice_answer(client, auth, db, people):
    seed(db)
    employee = auth("hr_admin")
    assert post_exit(client, employee, people["staff"].id, ExitType="Resignation").status_code == 422
    assert post_exit(client, employee, people["staff"].id, ExitType="Resignation", ResignReason="Theft", NoticeStatus="Served").status_code == 422  # a termination reason
    assert post_exit(client, employee, people["staff"].id, ExitType="Resignation", ResignReason="Marriage").status_code == 422  # notice answer missing
    done = post_exit(client, employee, people["staff"].id, ExitType="Resignation", ResignReason="Marriage", NoticeStatus="Served")
    assert done.status_code == 201
    found = done.json()["data"]["policy"]
    assert (found["category"], found["rehire"], found["cooling"], found["rehireAfter"], found["noticeDeduction"]) == ("Voluntary", "Yes", "3 Months", "2026-06-16", False)
    assert done.json()["data"]["values"]["RehireEligible"] == "Yes"


def test_a_notice_not_served_means_a_longer_cooling_off_and_one_salary(client, auth, db, people):
    seed(db)
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="31000")
    done = post_exit(client, auth("hr_admin"), people["staff"].id, ExitType="Resignation", ResignReason="New Job", NoticeStatus="Not Served", LeavingDate="2026-03-20")
    found = done.json()["data"]["policy"]
    assert (found["cooling"], found["rehireAfter"], found["noticeDeduction"]) == ("1 Year", "2027-03-20", True)
    preview = client.post("/api/v1/separation/final-settlement/preview", headers=hr).json()
    client.post("/api/v1/separation/final-settlement/save", json={"exit_ids": [preview[0]["exit_id"]]}, headers=hr)
    slip = client.get("/api/v1/payroll/payslips", params={"payslip_type": "FnF"}, headers=hr).json()["items"][0]
    assert ["Notice period not served", "31000.00"] in slip["lines"]["deductions"]


def test_waived_off_notice_costs_nothing_even_when_the_dates_are_short(db):
    seed(db)
    outcome = policy.evaluate(db, {"ExitType": "Resignation", "ResignReason": "Medical and Health Issues - Self", "NoticeStatus": "Waived Off", "ResignationDate": "2026-03-10", "LeavingDate": "2026-03-12"})
    assert outcome["noticeDeduction"] is False and outcome["cooling"] == "3 Months"
    without = policy.evaluate(db, {"ExitType": "Resignation", "ResignReason": "Marriage", "ResignationDate": "2026-03-10", "LeavingDate": "2026-03-12"})
    assert without["noticeStatus"] == "Not Served" and without["noticeDeduction"] is True  # no answer: the dates decide


def test_a_termination_follows_its_reason(client, auth, db, people):
    seed(db)
    hr = auth("super_admin")
    assert post_exit(client, hr, people["staff"].id, ExitType="Termination").status_code == 422
    theft = post_exit(client, hr, people["staff"].id, ExitType="Termination", TerminationReason="Theft").json()["data"]
    assert (theft["policy"]["rehire"], theft["policy"]["permanent"], theft["policy"]["rehireAfter"]) == ("No", True, "")
    assert theft["values"]["RehireEligible"] == "No"
    other = policy.evaluate(db, {"ExitType": "Termination", "TerminationReason": "NCNS", "LeavingDate": "2026-03-16"})
    assert (other["rehire"], other["rehireAfter"], other["noticeDeduction"]) == ("Yes", "2027-03-16", True)
    layoff = policy.evaluate(db, {"ExitType": "Termination", "TerminationReason": "Layoff", "LeavingDate": "2026-03-16"})
    assert (layoff["rehireAfter"], layoff["noticeDeduction"]) == ("2026-06-16", False)
    assert policy.evaluate(db, {"ExitType": "Termination", "TerminationReason": "Blacklisted", "LeavingDate": "2026-03-16"})["blacklist"] is True
    assert policy.evaluate(db, {"ExitType": "Termination", "TerminationReason": "Misconduct/Policy Breach- Other", "LeavingDate": "2026-03-16"})["needsApproval"] is True


def test_the_settlement_remembers_when_a_person_may_come_back_and_blacklists(client, auth, db, people):
    seed(db)
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="31000")
    post_exit(client, hr, people["staff"].id, ExitType="Termination", TerminationReason="Blacklisted", LeavingDate="2026-03-16")
    preview = client.post("/api/v1/separation/final-settlement/preview", headers=hr).json()
    client.post("/api/v1/separation/final-settlement/save", json={"exit_ids": [preview[0]["exit_id"]]}, headers=hr)
    slip = client.get("/api/v1/payroll/payslips", params={"payslip_type": "FnF"}, headers=hr).json()["items"][0]
    client.post("/api/v1/payroll/payslips/decision", json={"ids": [slip["id"]], "decision": "Approved"}, headers=hr)
    client.post("/api/v1/payroll/payslips/disburse", json={"ids": [slip["id"]]}, headers=hr)
    db.expire_all()
    staff = db.get(Employee, people["staff"].id)
    assert staff.profile["_watch"] == "Blacklist" and staff.profile["_rehire"]["eligible"] == "No" and staff.profile["_rehire"]["reason"] == "Blacklisted"


def test_rehire_waits_for_the_cooling_off_period():
    profile = {"_rehire": {"eligible": "Yes", "after": "2026-06-16", "reason": "Marriage"}}
    assert "from 16-Jun-2026" in policy.rehire_problem(profile, date(2026, 5, 1))
    assert policy.rehire_problem(profile, date(2026, 6, 16)) == ""
    assert "not eligible" in policy.rehire_problem({"_rehire": {"eligible": "No", "reason": "Theft"}})
    assert "blacklisted" in policy.rehire_problem({"_watch": "Blacklist"})
    assert policy.rehire_problem(None) == ""


def test_the_rehire_upload_skips_people_still_cooling_off(db):
    leaver = Employee(code="R-1", name="Early Leaver", cnic="42101-1234567-1", account_status="Inactive", profile={"_rehire": {"eligible": "Yes", "after": "2999-01-01"}})
    db.add(leaver)
    db.commit()
    table = [["CnicNo", "EmployeeCode"], ["42101-1234567-1", "R-1"]]
    result = xlsx_import.import_rehire(db, table)
    assert result["rows skipped"] == 1 and "cooling-off" in result["problems"][0]
    assert db.get(Employee, leaver.id).account_status == "Inactive"


def test_the_exit_report_shows_the_reason_and_what_it_means(client, auth, db, people):
    seed(db)
    hr = auth("super_admin")
    post_exit(client, hr, people["staff"].id, ExitType="Termination", TerminationReason="NCNS", LeavingDate="2026-03-16")
    report = client.get("/api/v1/reports/employeeClearance", params={"from_date": "2026-03-01", "to_date": "2026-03-31"}, headers=hr).json()
    row = dict(zip(report["columns"], report["rows"][0]))
    assert (row["Separation Reason"], row["Eligible for Rehire"], row["Cooling Off"], row["Can Rejoin From"], row["Notice Deduction"]) == ("NCNS", "Yes", "1 Year", "16-Mar-2027", "Yes")


def test_the_policy_endpoint_answers_for_the_form(client, auth, db):
    seed(db)
    hr = auth("super_admin")
    found = client.get("/api/v1/separation/policy", params={"exit_type": "Resignation", "reason": "Marriage", "notice_status": "Not Served", "leaving_date": "2026-03-20"}, headers=hr).json()
    assert (found["cooling"], found["rehireAfter"], found["noticeDeduction"]) == ("1 Year", "2027-03-20", True)
    assert client.get("/api/v1/separation/policy", params={"exit_type": "Employee Did Not Join"}, headers=hr).json() is None
    assert client.get("/api/v1/separation/policy", params={"exit_type": "Resignation", "reason": "Nonsense"}, headers=hr).json() is None
