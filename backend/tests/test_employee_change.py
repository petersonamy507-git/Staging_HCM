"""CNIC and confirmation date changes go through an approved request."""

from app.models import AuditLog, Employee
from sqlalchemy import select

URL = "/api/v1/requests/employee-change"


def file(client, headers, employee_id, **values):
    return client.post(URL, json={"data": {"employeeId": str(employee_id), "values": values}}, headers=headers)


def test_a_new_cnic_is_applied_when_hr_approves(client, auth, db, people):
    hr = auth("super_admin")
    staff = people["staff"]
    staff.cnic = "42101-1111111-1"
    db.add(Employee(code="E-9", name="Taken", cnic="42101-9999999-9"))
    db.commit()
    assert file(client, hr, staff.id, ChangeType="CNIC", NewValue="123").status_code == 422
    assert file(client, hr, staff.id, ChangeType="CNIC", NewValue="42101-9999999-9").status_code == 422  # belongs to somebody else
    assert file(client, hr, staff.id, ChangeType="CNIC", NewValue="42101-1111111-1").status_code == 422  # unchanged
    assert file(client, hr, staff.id, ChangeType="Salary", NewValue="1").status_code == 422
    made = file(client, auth("employee"), staff.id, ChangeType="CNIC", NewValue="42101-2222222-2")
    assert made.status_code == 201 and made.json()["status"] == "Pending"
    db.expire_all()
    assert db.get(Employee, staff.id).cnic == "42101-1111111-1"  # nothing changes before approval
    decided = client.patch(f"{URL}/{made.json()['id']}/decision", json={"decision": "Approved"}, headers=hr)
    assert decided.status_code == 200
    db.expire_all()
    assert db.get(Employee, staff.id).cnic == "42101-2222222-2"
    history = [log.detail for log in db.scalars(select(AuditLog).where(AuditLog.resource == "employee", AuditLog.resource_id == str(staff.id)))]
    assert any(c["type"] == "Change in Employee CNIC" and c["to"] == "42101-2222222-2" for d in history for c in (d or {}).get("changes", []))


def test_a_new_confirmation_date_is_stored_and_tracked(client, auth, db, people):
    hr = auth("super_admin")
    staff = people["staff"]
    assert file(client, hr, staff.id, ChangeType="Confirmation Date", NewValue="soon").status_code == 422
    made = file(client, hr, staff.id, ChangeType="Confirmation Date", NewValue="2026-12-01")
    client.patch(f"{URL}/{made.json()['id']}/decision", json={"decision": "Approved"}, headers=hr)
    db.expire_all()
    assert db.get(Employee, staff.id).profile["ConfirmationDate"] == "2026-12-01"
    history = [c for log in db.scalars(select(AuditLog).where(AuditLog.resource == "employee")) for c in (log.detail or {}).get("changes", [])]
    assert {"type": "Change in Confirmation Date", "from": "--", "to": "2026-12-01"} in history
