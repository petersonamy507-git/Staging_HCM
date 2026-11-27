"""Positions and headcount: approved numbers against the people in each position."""

from app.models import Department, Employee

API = "/api/v1/positions"


def staff_up(db, people):
    dev = Department(name="Development", code="DEV")
    ops = Department(name="Operations", code="OPS")
    db.add_all([dev, ops])
    db.flush()
    people["staff"].designation, people["staff"].department_id = "Developer", dev.id
    people["other"].designation, people["other"].department_id = "Developer", ops.id
    db.add_all([Employee(code="D-3", name="Third Dev", designation="developer", department_id=dev.id, employee_group="Apex"),
                Employee(code="D-4", name="Gone Dev", designation="Developer", department_id=dev.id, account_status="Inactive"),
                Employee(code="M-1", name="Manager", designation="Manager", department_id=ops.id)])
    db.commit()


def test_vacancies_are_the_approved_number_less_the_people_in_the_position(client, auth, db, people):
    staff_up(db, people)
    hr = auth("hr_admin")
    made = client.post(API, json={"designation": "Developer", "headcount": 5}, headers=hr)
    assert made.status_code == 201
    first = made.json()["items"][0]
    assert (first["headcount"], first["filled"], first["vacant"]) == (5, 3, 2)  # the inactive developer does not count
    assert made.json()["totals"]["employees_without_a_position"] == 1  # the manager has no position

    both = client.post(API, json={"designation": "Developer", "department": "Development", "headcount": 2}, headers=hr).json()
    by = {(i["designation"], i["department"]): i for i in both["items"]}
    assert (by[("Developer", "Development")]["filled"], by[("Developer", "Development")]["vacant"]) == (2, 0)  # the more specific position takes its own department's people
    assert (by[("Developer", "")]["filled"], by[("Developer", "")]["vacant"]) == (1, 4)

    over = client.post(API, json={"designation": "Manager", "headcount": 0}, headers=hr).json()
    manager = next(i for i in over["items"] if i["designation"] == "Manager")
    assert (manager["filled"], manager["over"], manager["vacant"]) == (1, 1, 0)
    assert over["totals"]["headcount"] == 7 and over["totals"]["employees_without_a_position"] == 0


def test_a_position_is_not_added_twice_and_can_be_changed_and_removed(client, auth, db, people):
    staff_up(db, people)
    hr = auth("hr_admin")
    client.post(API, json={"designation": "Developer", "department": "Development", "employee_group": "Apex", "station": "NTP", "headcount": 3}, headers=hr)
    assert client.post(API, json={"designation": " developer ", "department": "development", "employee_group": "apex", "station": "ntp", "headcount": 1}, headers=hr).status_code == 409
    position = client.get(API, headers=hr).json()["items"][0]
    assert client.put(f"{API}/{position['id']}", json={"designation": "Developer", "department": "Development", "employee_group": "Apex", "station": "NTP", "headcount": 6, "notes": "Hiring"}, headers=hr).json()["items"][0]["headcount"] == 6
    assert client.post(API, json={"designation": "", "headcount": 1}, headers=hr).status_code == 422
    assert client.post(API, json={"designation": "X", "headcount": -1}, headers=hr).status_code == 422
    assert client.delete(f"{API}/{position['id']}", headers=hr).json()["items"] == []
    assert client.delete(f"{API}/{position['id']}", headers=hr).status_code == 404


def test_only_hr_changes_positions(client, auth, db, people):
    staff_up(db, people)
    assert client.post(API, json={"designation": "Developer", "headcount": 1}, headers=auth("employee")).status_code == 403
    assert client.get(API, headers=auth("employee")).status_code == 200  # anybody who can see departments can see the plan
    assert client.get(API).status_code == 401
