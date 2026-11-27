"""Generated employee codes, the rehire search, and rehiring a former employee under a new code."""

from datetime import date

from sqlalchemy import select

from app.models import Employee, SettingValue, User
from app.services import data_quality, rehire

API = "/api/v1/employees"


def former(db, code="OLD-1", cnic="42101-1234567-1", mobile="0300-1234567", **profile):
    person = Employee(code=code, name="Former Person", cnic=cnic, account_status="Inactive", designation="Developer", station="NTP INV", employee_group="Inoviotech",
                      joining_date="2020-01-01", username="former@example.com",
                      profile={"MobileNo": mobile, "FatherName": "Old Father", "LeavingDate": "2026-01-31", "_rehire": {"eligible": "Yes", "left": "2026-01-31", "after": "2026-04-30", "reason": "Marriage"}, **profile})
    db.add(person)
    db.commit()
    return person


def test_next_code_continues_the_highest_number_and_keeps_the_padding(db):
    db.add_all([Employee(code="X-9", name="C"), Employee(code="353434534", name="Stray"), Employee(code="100", name="A"), Employee(code="105", name="B")])
    db.commit()
    assert rehire.next_code(db) == "106"  # the series of the newest employee: three digits, not the stray nine-digit code
    db.add(Employee(code="21-80-8500", name="Entity series"))
    db.commit()
    assert rehire.next_code(db) == "21-80-8501"
    db.delete(db.scalar(select(Employee).where(Employee.code == "21-80-8500")))
    db.commit()
    db.add(SettingValue(screen=rehire.SETTINGS, field="codePrefix", value="EMP-"))
    db.add(Employee(code="EMP-007", name="D"))
    db.commit()
    assert rehire.next_code(db) == "EMP-008"


def test_a_new_employee_without_a_code_gets_the_next_one(client, auth, db, people):
    hr = auth("hr_admin")
    db.add(Employee(code="500", name="Highest"))
    db.commit()
    assert client.get(f"{API}/next-code", headers=hr).json() == {"code": "501"}
    created = client.post(API, json={"name": "Brand New"}, headers=hr)
    assert created.status_code == 201
    assert created.json()["code"] == "501" and created.json()["punch"] == "501"
    typed = client.post(API, json={"name": "Typed Code", "code": "99-1", "punch": "77"}, headers=hr).json()
    assert (typed["code"], typed["punch"]) == ("99-1", "77")
    assert client.put(f"{API}/{typed['id']}", json={"name": "Typed Code", "code": ""}, headers=hr).status_code == 422  # an existing employee keeps a code


def test_the_rehire_search_finds_former_employees_by_code_cnic_phone_and_name(client, auth, db, people):
    hr = auth("hr_admin")
    person = former(db)
    for query in ("OLD-1", "1234567", "03001234567", "former pers", "42101123456"):
        found = client.get(f"{API}/former", params={"q": query}, headers=hr).json()
        assert [row["id"] for row in found] == [person.id], query
    assert client.get(f"{API}/former", params={"q": "E-1"}, headers=hr).json() == []  # active employees are not listed
    assert client.get(f"{API}/former", params={"q": "123"}, headers=hr).json() == []  # too short to be a number match
    assert client.get(f"{API}/former", params={"q": "OLD"}, headers=auth("employee")).status_code == 403


def test_rehire_makes_a_new_record_and_keeps_the_old_one(client, auth, db, people):
    hr = auth("hr_admin")
    person = former(db)
    db.add(User(email="former@example.com", full_name="Former Person", role="employee", employee_id=person.id, password_hash="x", is_active=False))
    db.commit()
    response = client.post(f"{API}/{person.id}/rehire", json={"changes": {"designation": "Senior Developer", "joining_date": "2026-11-02"}}, headers=hr)
    assert response.status_code == 201, response.text
    new = response.json()
    assert new["code"] != "OLD-1" and new["account_status"] == "Active" and new["designation"] == "Senior Developer" and new["joining_date"] == "2026-11-02"
    assert new["employment_status"] == "Probation" and new["punch"] == new["code"]
    assert new["profile"]["PreviousCode"] == "OLD-1" and new["profile"]["FatherName"] == "Old Father" and "LeavingDate" not in new["profile"]
    assert new["profile"]["_rehireOf"]["code"] == "OLD-1"

    db.expire_all()
    old = db.get(Employee, person.id)
    assert old.account_status == "Inactive" and old.designation == "Developer" and old.profile["LeavingDate"] == "2026-01-31"
    assert old.profile["_rehiredAs"]["code"] == new["code"]
    assert db.scalar(select(User).where(User.email == "former@example.com")).employee_id == new["id"]  # the login follows the person
    assert [row["problem"] for row in client.get(f"{API}/former", params={"q": "OLD-1"}, headers=hr).json()] == [f"already rehired as {new['code']}"]
    again = client.post(f"{API}/{person.id}/rehire", json={"changes": {}}, headers=hr)
    assert again.status_code == 422 and "already rehired" in again.json()["detail"]


def test_rehire_refuses_people_who_cannot_come_back(client, auth, db, people):
    hr = auth("hr_admin")
    cooling = former(db, code="C-1", cnic="42101-1111111-1", mobile="0301-1111111", _rehire={"eligible": "Yes", "after": "2999-01-01", "reason": "Marriage"})
    banned = former(db, code="B-1", cnic="42101-2222222-2", mobile="0302-2222222", _rehire={"eligible": "No", "reason": "Theft"})
    for person, words in ((cooling, "cooling-off"), (banned, "not eligible")):
        response = client.post(f"{API}/{person.id}/rehire", json={"changes": {}}, headers=hr)
        assert response.status_code == 422 and words in response.json()["detail"]
    assert client.post(f"{API}/{people['staff'].id}/rehire", json={"changes": {}}, headers=hr).status_code == 422  # still active
    odd = client.post(f"{API}/{former(db, code='O-1', cnic='42101-3333333-3', mobile='0303-3333333').id}/rehire", json={"changes": {"cnic": "x"}}, headers=hr)
    assert odd.status_code == 422 and "cannot be changed" in odd.json()["detail"]


def test_a_rehired_person_is_not_a_duplicate_of_their_old_record(client, auth, db, people):
    hr = auth("hr_admin")
    person = former(db)
    new = client.post(f"{API}/{person.id}/rehire", json={"changes": {}}, headers=hr).json()
    db.expire_all()
    issues = data_quality.check(db, date(2026, 11, 3))
    assert all(person.id not in {e.id for e, _ in items} and new["id"] not in {e.id for e, _ in items} for key, items in issues.items() if key == "duplicate-cnic")
    # editing the new record without touching the CNIC still works, and so does saving the same CNIC
    body = {"code": new["code"], "name": new["name"], "cnic": new["cnic"], "account_status": "Active"}
    assert client.put(f"{API}/{new['id']}", json=body, headers=hr).status_code == 200
    # somebody else cannot take that CNIC
    clash = client.post(API, json={"name": "Somebody Else", "cnic": new["cnic"]}, headers=hr)
    assert clash.status_code == 409


def test_a_login_can_be_created_with_the_new_employee(client, auth, db, people):
    hr = auth("hr_admin")
    body = {"name": "With Login", "username": "with.login@example.com", "login_password": "Sunrise2026"}
    created = client.post(API, json=body, headers=hr)
    assert created.status_code == 201 and "login_password" not in created.json()
    signed = client.post("/api/v1/auth/login", json={"email": "with.login@example.com", "password": "Sunrise2026"})
    assert signed.status_code == 200
    user = db.scalar(select(User).where(User.email == "with.login@example.com"))
    assert user.role == "employee" and user.employee_id == created.json()["id"]
    assert client.post(API, json={"name": "Weak", "username": "weak@example.com", "login_password": "abcdefgh"}, headers=hr).status_code == 422
    assert client.post(API, json={"name": "No Email", "login_password": "Sunrise2026"}, headers=hr).status_code == 422
    assert client.post(API, json={"name": "Same Email", "username": "with.login@example.com", "login_password": "Sunrise2026"}, headers=hr).status_code == 409
    assert db.scalar(select(Employee).where(Employee.name == "No Email")) is None  # nothing half-created


def test_a_stray_code_with_letters_does_not_decide_the_next_code(db, people):
    from app.models import Employee
    from app.services import rehire

    people["staff"].code, people["other"].code = "21-80-8500", "21-80-8501"
    db.add(Employee(code="TEST 2", name="Stray Code"))
    db.commit()
    assert rehire.next_code(db) == "21-80-8502"


def test_the_rehire_search_without_read_sensitive_lists_everybody_but_hides_cnic_and_phone(db):
    person = former(db)
    full = rehire.search(db, "")
    limited = rehire.search(db, "", sensitive=False)
    assert [row["id"] for row in full] == [row["id"] for row in limited] and person.id in [row["id"] for row in limited]  # the same people
    assert limited[0]["cnic"] == "" and limited[0]["mobile"] == ""
    assert rehire.search(db, "OLD-1", sensitive=False) and not rehire.search(db, "4210112345", sensitive=False)  # by code yes, by CNIC no
    assert rehire.search(db, "4210112345")  # with the permission the CNIC finds the person
