"""Employee data accuracy: the checks HR runs and the validation on save."""

from datetime import date, timedelta

from app.models import Department, Employee


def complete(e, **extra):
    e.cnic, e.username, e.punch, e.designation, e.reports_to = f"42101-111111{e.code[-1]}-1", f"{e.code.lower()}@example.com", f"P{e.code}", "Engineer", "Test Employee (E-1)"
    e.birthday, e.joining_date, e.employment_status = "1995-05-05", "2020-01-01", "Permanent"
    e.profile = {"MobileNo": "0300-1234567", "Gender": "Male", "AccountNo": "PK00", "EmergencyContactPerson": "Brother"}
    for key, value in extra.items():
        setattr(e, key, value)


def counts(client, headers):
    return {rule["id"]: rule["count"] for rule in client.get("/api/v1/data-quality/summary", headers=headers).json()["rules"]}


def test_summary_flags_missing_invalid_and_duplicate_data(client, auth, db, people):
    dept = Department(name="Ops", code="OPS")
    db.add(dept)
    db.flush()
    staff, other = people["staff"], people["other"]
    employee_headers = auth("employee")  # signed in before the profile below gets its User Name, which moves this login's address
    complete(staff, department_id=dept.id)
    complete(other, department_id=dept.id)
    db.commit()
    hr = auth("hr_admin")
    clean = client.get("/api/v1/data-quality/summary", headers=hr).json()
    assert clean["employees_with_issues"] == 0 and clean["score"] == 100.0

    other.cnic, other.username, other.punch = "42101-1111111-1", staff.username, staff.punch  # same CNIC, email and punch code as E-1
    staff.profile = {}
    staff.birthday, staff.joining_date = "2015-01-01", (date.today() + timedelta(days=9)).isoformat()
    staff.reports_to, staff.cnic = "Ghost Manager (X-9)", "4210"
    db.commit()
    found = counts(client, hr)
    assert found["duplicate-email"] == 2 and found["duplicate-punch"] == 2
    assert found["invalid-cnic"] == 1 and found["missing-mobile"] == 1 and found["missing-bank"] == 1 and found["missing-gender"] == 1
    assert found["age-implausible"] == 1 and found["joining-future"] == 1 and found["unknown-manager"] == 1
    issues = client.get("/api/v1/data-quality/issues", params={"rule": "duplicate-email"}, headers=hr).json()
    assert issues["total"] == 2 and "shared with" in issues["items"][0]["detail"]
    assert client.get("/api/v1/data-quality/issues", params={"rule": "nope"}, headers=hr).status_code == 404
    assert client.get("/api/v1/data-quality/summary", headers=employee_headers).status_code == 403


def test_probation_overdue_uses_the_90_day_rule_or_the_expected_days(client, auth, db, people):
    staff = people["staff"]
    complete(staff, employment_status="Probation", joining_date=(date.today() - timedelta(days=100)).isoformat(), department_id=None)
    db.commit()
    hr = auth("hr_admin")
    assert counts(client, hr)["probation-overdue"] == 1
    staff.profile = {**staff.profile, "ExpectedConfirmationDays": "180"}
    db.commit()
    assert counts(client, hr)["probation-overdue"] == 0


def test_saving_an_employee_checks_the_cnic_and_mobile(client, auth, db, people):
    hr = auth("hr_admin")
    staff, other = people["staff"], people["other"]
    other.cnic = "42101-2222222-2"
    db.commit()
    body = {"code": "E-1", "name": "Test Employee", "station": "", "designation": ""}
    put = lambda **extra: client.put(f"/api/v1/employees/{staff.id}", json={**body, **extra}, headers=hr)
    assert put(cnic="123").status_code == 422
    clash = put(cnic="42101-2222222-2")
    assert clash.status_code == 409 and "E-2" in clash.json()["detail"]
    assert put(cnic="42101-3333333-3").status_code == 200
    assert put(cnic="42101-3333333-3", profile={"MobileNo": "abc"}).status_code == 422
    assert put(cnic="42101-3333333-3", profile={"MobileNo": "0300-1234567"}).status_code == 200
    new = client.post("/api/v1/employees", json={"code": "9", "name": "New Person", "cnic": "42101-3333333-3"}, headers=hr)
    assert new.status_code == 409
    # an old record with a bad number can still be edited while the number is left alone
    other.cnic = "12"
    db.commit()
    assert client.put(f"/api/v1/employees/{other.id}", json={"code": "E-2", "name": "Other Employee", "cnic": "12", "designation": "Lead"}, headers=hr).status_code == 200
