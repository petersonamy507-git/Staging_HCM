"""Exit -> clearance (sequential and parallel) -> interview -> final settlement -> inactivation."""

import json

from app.core.security import hash_password
from app.models import Employee, ListRecord, SettingValue, User
from tests.conftest import PASSWORD
from tests.test_payroll import SETUP, configure, salary

EXIT = "/api/v1/requests/employee-exit"
CLEARANCE = "/api/v1/requests/clearance"


def login(client, email):
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def template(db, name, levels):
    chain = {"mode": "multi", "levels": [{"type": "employee", "employee": label} for label in levels]}
    db.add(ListRecord(screen="catalog-clearance-template", cells=[name, json.dumps(chain)], status=""))
    db.commit()


def approvers(db, *names):
    out = []
    for index, name in enumerate(names):
        employee = Employee(code=f"A-{index}", name=name)
        db.add(employee)
        db.flush()
        db.add(User(email=f"a{index}@example.com", full_name=name, password_hash=hash_password(PASSWORD), role="employee", employee_id=employee.id))
        out.append(employee)
    db.commit()
    return out


def file_exit(client, headers, employee_id, **values):
    body = {"data": {"employeeId": employee_id, "values": {"ExitType": "Resignation", "LeavingDate": "2026-03-16", "IsClearance": "No", "ExitInterview": "No", "InactivateAfterFnf": "Yes", **values}}}
    response = client.post(EXIT, json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_exit_is_auto_approved_and_creates_linked_requests(client, auth, db, people):
    first, second = approvers(db, "Clearer One", "Clearer Two")
    template(db, "Standard", [f"{first.name} ({first.code})", f"{second.name} ({second.code})"])
    exit_row = file_exit(client, auth("hr_admin"), people["staff"].id, IsClearance="Yes", ClearanceTemplate="Standard", ExitInterview="Yes")
    assert exit_row["status"] == "Approved" and exit_row["data"]["clearance"] == "Pending" and exit_row["data"]["interview"] == "Pending"

    # The exiting employee does not see the clearance; the two approvers do, in order.
    assert client.get(CLEARANCE, headers=auth("employee")).json()["total"] == 0
    one, two = login(client, "a0@example.com"), login(client, "a1@example.com")
    row = client.get(CLEARANCE, headers=one).json()["items"][0]
    assert [step["name"] for step in row["data"]["route"]] == ["Clearer One", "Clearer Two"] and row["can_decide"] is True
    assert client.patch(f"{CLEARANCE}/{row['id']}/decision", json={"decision": "Approved"}, headers=two).status_code == 403
    client.patch(f"{CLEARANCE}/{row['id']}/decision", json={"decision": "Approved"}, headers=one)
    done = client.patch(f"{CLEARANCE}/{row['id']}/decision", json={"decision": "Approved"}, headers=two).json()
    assert done["status"] == "Approved"
    refreshed = client.get(EXIT, headers=auth("hr_admin")).json()["items"][0]
    assert refreshed["data"]["clearance"] == "Approved"


def test_parallel_clearance_needs_every_level_in_any_order(client, auth, db, people):
    first, second = approvers(db, "Clearer One", "Clearer Two")
    template(db, "Standard", [f"{first.name} ({first.code})", f"{second.name} ({second.code})"])
    db.add(SettingValue(screen="separation-general", field="clearanceSameTime", value="ON"))
    db.commit()
    file_exit(client, auth("hr_admin"), people["staff"].id, IsClearance="Yes", ClearanceTemplate="Standard")
    one, two = login(client, "a0@example.com"), login(client, "a1@example.com")
    row = client.get(CLEARANCE, headers=two).json()["items"][0]
    assert row["can_decide"] is True and row["final_on_approve"] is False
    assert client.patch(f"{CLEARANCE}/{row['id']}/decision", json={"decision": "Approved"}, headers=two).json()["status"] == "Pending"
    again = client.patch(f"{CLEARANCE}/{row['id']}/decision", json={"decision": "Approved"}, headers=two)
    assert again.status_code == 403  # already approved their level
    assert client.patch(f"{CLEARANCE}/{row['id']}/decision", json={"decision": "Approved"}, headers=one).json()["status"] == "Approved"


def test_exit_interview_completion_updates_exit(client, auth, db, people):
    file_exit(client, auth("hr_admin"), people["staff"].id, ExitInterview="Yes")
    hr = auth("hr_admin")
    interview = client.get("/api/v1/requests/exit-interview", headers=hr).json()["items"][0]
    done = client.put(f"/api/v1/separation/interviews/{interview['id']}", json={"template": "Standard", "answers": [{"question": "Why leaving?", "answer": "Better offer"}], "evaluation": "Good"}, headers=hr)
    assert done.status_code == 200
    assert client.get(EXIT, headers=hr).json()["items"][0]["data"]["interview"] == "Completed"
    assert client.put(f"/api/v1/separation/interviews/{interview['id']}", json={"template": "x", "answers": []}, headers=auth("employee")).status_code == 403


def test_final_settlement_prorates_and_inactivates_when_approved(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="30000")
    file_exit(client, auth("hr_admin"), people["staff"].id, LeavingDate="2026-03-16")
    preview = client.post("/api/v1/separation/final-settlement/preview", headers=hr).json()
    assert len(preview) == 1 and preview[0]["code"] == "E-1"
    assert float(preview[0]["total"]) == 16000.0  # 16 of 30 days (a month is 30 days, also March); nothing was saved yet
    assert client.get("/api/v1/payroll/payslips", params={"payslip_type": "FnF"}, headers=hr).json()["total"] == 0

    saved = client.post("/api/v1/separation/final-settlement/save", json={"exit_ids": [preview[0]["exit_id"]]}, headers=hr).json()
    assert saved["settlements"] == 1
    slip = client.get("/api/v1/payroll/payslips", params={"payslip_type": "FnF"}, headers=hr).json()["items"][0]
    assert slip["status"] == "Pending" and slip["lines"]["proRata"] == "16/30"
    assert client.post("/api/v1/separation/final-settlement/preview", headers=hr).json() == []  # already run
    assert client.get("/api/v1/employees/" + str(people["staff"].id), headers=hr).json()["account_status"] == "Inactive"  # since the exit was filed
    assert client.post("/api/v1/auth/login", json={"email": "employee@example.com", "password": PASSWORD}).status_code == 200  # the login is closed only when the settlement is approved

    client.post("/api/v1/payroll/payslips/decision", json={"ids": [slip["id"]], "decision": "Approved"}, headers=hr)
    assert client.get("/api/v1/employees/" + str(people["staff"].id), headers=hr).json()["account_status"] == "Inactive"
    assert client.post("/api/v1/auth/login", json={"email": "employee@example.com", "password": PASSWORD}).status_code == 401
    assert client.get(EXIT, headers=hr).json()["items"][0]["data"]["settlement"] == "Run"

    client.post("/api/v1/payroll/payslips/disburse", json={"ids": [slip["id"]]}, headers=hr)
    assert client.get(EXIT, headers=hr).json()["items"][0]["data"]["settlement"] == "Done"
    assert client.get("/api/v1/employees/" + str(people["staff"].id), headers=hr).json()["account_status"] == "Inactive"


def test_auto_approved_settlement_inactivates_on_save(client, auth, db, people):
    hr = auth("super_admin")
    db.add(SettingValue(screen="approval-chains", field="final-settlement", value=json.dumps({"mode": "auto"})))
    db.commit()
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="31000")
    file_exit(client, auth("hr_admin"), people["staff"].id, LeavingDate="2026-03-16")
    preview = client.post("/api/v1/separation/final-settlement/preview", headers=hr).json()
    client.post("/api/v1/separation/final-settlement/save", json={"exit_ids": [preview[0]["exit_id"]]}, headers=hr)
    slip = client.get("/api/v1/payroll/payslips", params={"payslip_type": "FnF"}, headers=hr).json()["items"][0]
    assert slip["status"] == "Approved" and slip["disbursed"] is False
    assert client.get("/api/v1/employees/" + str(people["staff"].id), headers=hr).json()["account_status"] == "Inactive"
    assert client.post("/api/v1/auth/login", json={"email": "employee@example.com", "password": PASSWORD}).status_code == 401


def test_an_exit_with_inactivate_after_fnf_no_keeps_the_login_but_the_employee_is_inactive(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="31000")
    file_exit(client, auth("hr_admin"), people["staff"].id, LeavingDate="2026-03-16", InactivateAfterFnf="No")
    preview = client.post("/api/v1/separation/final-settlement/preview", headers=hr).json()
    client.post("/api/v1/separation/final-settlement/save", json={"exit_ids": [preview[0]["exit_id"]]}, headers=hr)
    slip = client.get("/api/v1/payroll/payslips", params={"payslip_type": "FnF"}, headers=hr).json()["items"][0]
    client.post("/api/v1/payroll/payslips/decision", json={"ids": [slip["id"]], "decision": "Approved"}, headers=hr)
    assert client.get("/api/v1/employees/" + str(people["staff"].id), headers=hr).json()["account_status"] == "Inactive"
    assert client.post("/api/v1/auth/login", json={"email": "employee@example.com", "password": PASSWORD}).status_code == 200


def test_employee_separation_makes_the_employee_inactive_at_once_and_deleting_the_exit_restores_it(client, auth, db, people):
    hr = auth("super_admin")
    staff = people["staff"].id
    assert client.get(f"/api/v1/employees/{staff}", headers=hr).json()["account_status"] == "Active"
    row = file_exit(client, auth("hr_admin"), staff, InactivateAfterFnf="No")
    assert client.get(f"/api/v1/employees/{staff}", headers=hr).json()["account_status"] == "Inactive"
    # He is no longer offered on the dashboard picker, and the settlement list still finds him.
    picker = client.get("/api/v1/dashboard/ess", headers=hr).json().get("people", [])
    assert not [label for _id, label in picker if "E-1" in label]
    assert len(client.post("/api/v1/separation/final-settlement/preview", headers=hr).json()) == 1

    # Edit Employee still works for him: other fields change and he stays Inactive; Status can be set back by hand.
    body = {"code": "E-1", "name": "Test Employee", "designation": "Lead", "account_status": "Inactive"}
    updated = client.put(f"/api/v1/employees/{staff}", json=body, headers=hr)
    assert updated.status_code == 200 and updated.json()["designation"] == "Lead" and updated.json()["account_status"] == "Inactive"
    assert client.put(f"/api/v1/employees/{staff}", json={**body, "account_status": "Active"}, headers=hr).json()["account_status"] == "Active"
    assert client.put(f"/api/v1/employees/{staff}", json={**body, "account_status": "Inactive"}, headers=hr).json()["account_status"] == "Inactive"

    assert client.delete(f"{EXIT}/{row['id']}", headers=hr).status_code == 204
    assert client.get(f"/api/v1/employees/{staff}", headers=hr).json()["account_status"] == "Active"

    # An employee who was already Inactive when the exit was filed is Active again too once it is deleted.
    people["staff"].account_status = "Inactive"
    db.commit()
    again = file_exit(client, auth("hr_admin"), staff)
    assert client.delete(f"{EXIT}/{again['id']}", headers=hr).status_code == 204
    assert client.get(f"/api/v1/employees/{staff}", headers=hr).json()["account_status"] == "Active"


def test_settlement_waits_for_clearance_and_reports_missing_salary(client, auth, db, people):
    first, = approvers(db, "Clearer One")
    template(db, "Solo", [f"{first.name} ({first.code})"])
    hr = auth("super_admin")
    file_exit(client, auth("hr_admin"), people["staff"].id, IsClearance="Yes", ClearanceTemplate="Solo")
    assert client.post("/api/v1/separation/final-settlement/preview", headers=hr).json() == []
    row = client.get(CLEARANCE, headers=hr).json()["items"][0]
    client.patch(f"{CLEARANCE}/{row['id']}/decision", json={"decision": "Approved"}, headers=login(client, "a0@example.com"))
    ready = client.post("/api/v1/separation/final-settlement/preview", headers=hr).json()
    assert ready[0]["note"] == "no salary setup" and float(ready[0]["total"]) == 0
    saved = client.post("/api/v1/separation/final-settlement/save", json={"exit_ids": [ready[0]["exit_id"]]}, headers=hr).json()
    assert saved["settlements"] == 0 and "no salary setup" in saved["skipped"][0]
    assert SETUP == "Apex Solutions"


def test_one_salary_is_deducted_when_notice_is_not_served(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="30000")
    file_exit(client, auth("hr_admin"), people["staff"].id, ResignationDate="2026-03-10", LeavingDate="2026-03-20")  # 10 of 30 days
    preview = client.post("/api/v1/separation/final-settlement/preview", headers=hr).json()
    saved = client.post("/api/v1/separation/final-settlement/save", json={"exit_ids": [preview[0]["exit_id"]]}, headers=hr).json()
    assert saved["settlements"] == 1
    slip = client.get("/api/v1/payroll/payslips", params={"payslip_type": "FnF"}, headers=hr).json()["items"][0]
    assert ["Notice period not served (10 of 30 days)", "30000.00"] in slip["lines"]["deductions"]
    assert float(slip["net"]) == 20000.0 - 30000.0  # 20 of 30 days worked, less one full salary


def test_full_notice_costs_nothing_and_the_cycle_decides_the_month(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]", monthStartDay="26")
    salary(client, hr, people["staff"].id, gross="30000")
    file_exit(client, auth("hr_admin"), people["staff"].id, ResignationDate="2026-02-01", LeavingDate="2026-03-30")
    preview = client.post("/api/v1/separation/final-settlement/preview", headers=hr).json()
    client.post("/api/v1/separation/final-settlement/save", json={"exit_ids": [preview[0]["exit_id"]]}, headers=hr)
    slip = client.get("/api/v1/payroll/payslips", params={"payslip_type": "FnF"}, headers=hr).json()["items"][0]
    assert (slip["year"], slip["month"]) == (2026, 4)  # 30 March falls in the 26 Mar - 25 Apr cycle
    assert slip["lines"]["proRata"] == "5/30"  # 26..30 March: 5 days of the 30-day month
    assert not any("Notice" in label for label, _ in slip["lines"]["deductions"])


def test_a_second_exit_is_refused_while_the_first_is_open(client, auth, db, people):
    file_exit(client, auth("hr_admin"), people["staff"].id)
    again = {"data": {"employeeId": people["staff"].id, "values": {"ExitType": "Resignation", "LeavingDate": "2026-03-20", "IsClearance": "No", "ExitInterview": "No", "InactivateAfterFnf": "Yes"}}}
    refused = client.post(EXIT, json=again, headers=auth("hr_admin"))
    assert refused.status_code == 422 and "already open" in refused.json()["detail"]
    assert client.get(EXIT, headers=auth("hr_admin")).json()["total"] == 1


def test_hr_can_delete_an_exit_before_its_settlement_and_file_it_again(client, auth, db, people):
    first, = approvers(db, "Clearer One")
    template(db, "Solo", [f"{first.name} ({first.code})"])
    hr = auth("hr_admin")
    row = file_exit(client, auth("hr_admin"), people["staff"].id, IsClearance="Yes", ClearanceTemplate="Solo", ExitInterview="Yes")
    assert client.get(EXIT, headers=auth("employee")).json()["total"] == 0  # HR's exit list is not the employee's: they neither filed it nor approve it
    assert client.delete(f"{EXIT}/{row['id']}", headers=auth("employee")).status_code == 403
    assert client.get(EXIT, headers=hr).json()["items"][0]["can_delete"] is True
    assert client.get(CLEARANCE, headers=hr).json()["items"][0]["can_delete"] is False  # the system's own row goes with its exit
    assert client.delete(f"{CLEARANCE}/{client.get(CLEARANCE, headers=hr).json()['items'][0]['id']}", headers=hr).status_code == 409

    assert client.delete(f"{EXIT}/{row['id']}", headers=hr).status_code == 204
    assert client.get(EXIT, headers=hr).json()["total"] == 0
    assert client.get(CLEARANCE, headers=hr).json()["total"] == 0 and client.get("/api/v1/requests/exit-interview", headers=hr).json()["total"] == 0
    file_exit(client, auth("hr_admin"), people["staff"].id)  # nothing blocks it any more


def test_an_exit_cannot_be_deleted_once_settled_and_a_deleted_settlement_can_be_run_again(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="31000")
    row = file_exit(client, auth("hr_admin"), people["staff"].id, LeavingDate="2026-03-16")
    preview = client.post("/api/v1/separation/final-settlement/preview", headers=hr).json()
    client.post("/api/v1/separation/final-settlement/save", json={"exit_ids": [preview[0]["exit_id"]]}, headers=hr)
    assert client.get(EXIT, headers=hr).json()["items"][0]["can_delete"] is False
    assert client.delete(f"{EXIT}/{row['id']}", headers=hr).status_code == 409

    slip = client.get("/api/v1/payroll/payslips", params={"payslip_type": "FnF"}, headers=hr).json()["items"][0]
    assert client.delete(f"/api/v1/payroll/payslips/{slip['id']}", headers=hr).status_code == 204
    assert client.get(EXIT, headers=hr).json()["items"][0]["data"]["settlement"] == "Not Run"
    assert len(client.post("/api/v1/separation/final-settlement/preview", headers=hr).json()) == 1  # ready to settle again
    assert client.delete(f"{EXIT}/{row['id']}", headers=hr).status_code == 204


def test_a_waiting_request_can_be_deleted_by_hr_but_a_decided_one_cannot(client, auth, db, people):
    body = {"data": {"employeeId": people["staff"].id, "values": {"Type": "Test"}}}
    waiting = client.post("/api/v1/requests/employee-info-request", json=body, headers=auth("employee")).json()
    hr = auth("hr_admin")
    assert waiting["status"] == "Pending"
    assert client.get("/api/v1/requests/employee-info-request", headers=hr).json()["items"][0]["can_delete"] is True
    assert client.delete(f"/api/v1/requests/employee-info-request/{waiting['id']}", headers=hr).status_code == 204
    assert client.get("/api/v1/requests/employee-info-request", headers=hr).json()["total"] == 0

    decided = client.post("/api/v1/requests/employee-info-request", json=body, headers=auth("employee")).json()
    client.patch(f"/api/v1/requests/employee-info-request/{decided['id']}/decision", json={"decision": "Approved"}, headers=hr)
    assert client.delete(f"/api/v1/requests/employee-info-request/{decided['id']}", headers=hr).status_code == 409


def settle_with(client, auth, db, people, **settings):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]", **settings)
    db.add(ListRecord(screen="payroll-fund", cells=["Test Employee (E-1)", "Provident Fund", "Percentage Of Basic Salary", "10", "10", "", ""], status="Active"))
    db.commit()
    salary(client, hr, people["staff"].id, gross="30000")
    file_exit(client, auth("hr_admin"), people["staff"].id, LeavingDate="2026-03-16")
    preview = client.post("/api/v1/separation/final-settlement/preview", headers=hr).json()
    client.post("/api/v1/separation/final-settlement/save", json={"exit_ids": [preview[0]["exit_id"]]}, headers=hr)
    return client.get("/api/v1/payroll/payslips", params={"payslip_type": "FnF"}, headers=hr).json()["items"][0]


def test_the_settlement_takes_the_provident_fund_unless_the_setup_leaves_it_out(client, auth, db, people):
    slip = settle_with(client, auth, db, people)
    assert [line[0] for line in slip["lines"]["deductions"]] == ["Provident Fund (Employee Share)"] and slip["lines"]["employer"]  # the default is Yes


def test_the_setup_can_leave_the_provident_fund_out_of_the_fnf_month(client, auth, db, people):
    slip = settle_with(client, auth, db, people, fnfPF="No")
    assert slip["lines"]["deductions"] == [] and slip["lines"]["employer"] == [] and float(slip["deductions"]) == 0
    assert float(slip["net"]) == 16000.0


def test_a_saved_approval_chain_does_not_hold_an_exit_back(client, auth, db, people):
    chain = {"mode": "multi", "levels": [{"type": "other", "role": "HR"}]}
    db.add(SettingValue(screen="approval-chains", field="employee-exit", value=json.dumps(chain)))
    db.commit()
    exit_row = file_exit(client, auth("hr_admin"), people["staff"].id)
    assert exit_row["status"] == "Approved" and exit_row["data"]["route"] == []
