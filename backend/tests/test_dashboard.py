"""Dashboard numbers: attendance of a day, payroll cards, headcount matrix, organogram and permissions."""

from datetime import date, timedelta

from app.models import Employee
from tests.test_attendance import add_shift
from tests.test_payroll import configure, salary


def get(client, headers, path, **params):
    return client.get(f"/api/v1/dashboard/{path}", params=params, headers=headers)


def weekday_today():
    day = date.today()
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def test_dashboards_are_hr_only_except_organogram(client, auth):
    assert get(client, auth("employee"), "attendance").status_code == 403
    assert get(client, auth("employee"), "matrix").status_code == 403
    assert get(client, auth("employee"), "payroll/yearly").status_code == 403
    assert get(client, auth("employee"), "organogram").status_code == 200


def test_attendance_overview_counts_a_day(client, auth, db, people):
    hr = auth("hr_admin")
    add_shift(db)
    day = weekday_today()
    today_year, today_month = day.year, day.month
    days = {str(d): "Day" for d in range(1, 32)}
    created = client.post("/api/v1/schedules", json={"name": "Office", "year": today_year, "month": today_month, "days": {k: v for k, v in days.items() if int(k) <= 28}}, headers=hr).json()
    client.put(f"/api/v1/schedules/{created['id']}/employees", json={"employee_ids": [people["staff"].id, people["other"].id]}, headers=hr)
    client.put("/api/v1/attendance/days", json={"rows": [{"employee_id": people["staff"].id, "day": str(day), "time_in": "10:30", "time_out": "" }]}, headers=hr)
    body = get(client, hr, "attendance", day="Today" if day == date.today() else "Yesterday").json()
    overall = dict(body["overall"])
    assert overall["Total Employees"] == 2
    assert [row[0] for row in body["in_out"]] == ["Test Employee"] and body["available"][0][0] == "Test Employee"
    assert "Test Employee Salary is not created yet!" in body["reminders"]["Salary of employee not created"]
    late = client.put("/api/v1/attendance/days", json={"rows": [{"employee_id": people["staff"].id, "day": str(day), "time_in": "10:30", "time_out": "19:00"}]}, headers=hr)
    assert late.status_code == 200
    quick = get(client, hr, "attendance", day="Today" if day == date.today() else "Yesterday", quick="Late").json()["quick"]
    assert quick and quick[0][0] == "Test Employee"
    filtered = get(client, hr, "attendance", station="Nowhere").json()
    assert dict(filtered["overall"])["Total Employees"] == 0
    entries = get(client, hr, "attendance/entries", from_date=str(day), to_date=str(day), kind="absent")
    assert entries.status_code == 200
    assert get(client, hr, "attendance/entries", from_date="2026-01-01", to_date="2026-12-31").status_code == 422


def test_payroll_cards(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="40000")
    people["staff"].station = "NTP INV"
    people["staff"].designation = "Engineer"
    db.commit()
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr)
    assert get(client, hr, "payroll/yearly").json()["rows"] == [["2026", "40000.00"]]
    assert get(client, hr, "payroll/monthly", year=2026).json()["rows"] == [["March", "40000.00"]]
    assert get(client, hr, "payroll/station-wise", year=2026, month=3).json()["rows"] == [["NTP INV", "40000.00"]]
    assert get(client, hr, "payroll/high-designation", year=2026).json()["rows"][0][0] == "Engineer"
    assert get(client, hr, "payroll/ranges").json()["rows"] == [["30000-60000", "1"]]
    assert get(client, hr, "payroll/statistics", year=2026).json()["rows"][0] == ["Greatest Paid Salary", "40000.00"]
    breakdown = dict(get(client, hr, "payroll/breakdown", year=2026).json()["rows"])
    assert breakdown["Basic Salary"] == "40000.00"
    assert get(client, hr, "payroll/nonsense").status_code == 422
    assert get(client, auth("hr_admin"), "payroll/yearly").status_code == 200


def test_matrix_and_organogram(client, auth, db, people):
    hr = auth("hr_admin")
    boss = Employee(code="B-1", name="Big Boss", designation="CEO", station="HQ", birthday="1980-05-01", employment_status="Permanent", joining_date="2020-01-01")
    db.add(boss)
    db.flush()
    people["staff"].reports_to = "Big Boss (B-1)"
    people["staff"].profile = {"Gender": "Female"}
    people["staff"].joining_date = "2024-02-01"
    people["staff"].birthday = "2000-01-01"
    db.commit()
    body = get(client, hr, "matrix").json()
    assert body["total"] == 3 and ["Female", 1] in body["gender"]
    assert any(label == "25-30" for label, _ in body["age"])
    assert body["years"][0]["year"] == date.today().year
    roots = get(client, hr, "organogram").json()
    assert any(node["code"] == "B-1" and node["reports"] == 1 for node in roots)
    boss_id = next(node["id"] for node in roots if node["code"] == "B-1")
    assert [node["code"] for node in get(client, hr, "organogram", parent=boss_id).json()] == ["E-1"]
    assert get(client, hr, "options").json()["station"] == ["HQ"]


def test_ess_dashboard_and_mark_attendance(client, auth, db, people):
    employee = auth("employee")
    start = get(client, employee, "ess").json()
    assert start["employee"]["code"] == "E-1" and start["signed"]["time_in"] == "" and start["signed"]["allowed"] is True
    first = client.post("/api/v1/dashboard/ess/mark", headers=employee).json()
    assert first["state"] == "in"
    second = client.post("/api/v1/dashboard/ess/mark", headers=employee).json()
    assert second["state"] == "out"
    after = get(client, employee, "ess").json()
    assert after["signed"]["time_in"] == first["time"] and after["signed"]["time_out"] == second["time"]
    assert any(row["day"] == date.today().day for row in after["days"])
    assert get(client, auth("developer"), "ess").json()["employee"] is None  # a login without an employee still loads

    people["staff"].web_attendance = False
    db.commit()
    assert client.post("/api/v1/dashboard/ess/mark", headers=employee).status_code == 422


def test_ess_attendance_cards_say_no_record_found_without_a_shift(client, auth, db, people):
    employee = auth("employee")
    plain = get(client, employee, "ess").json()
    assert plain["has_shift"] is False and plain["missing"] == []  # no schedule this month: nothing to miss
    add_shift(db)
    day = date.today()
    created = client.post("/api/v1/schedules", json={"name": "Office", "year": day.year, "month": day.month, "days": {str(day.day): "Day"}}, headers=auth("hr_admin")).json()
    client.put(f"/api/v1/schedules/{created['id']}/employees", json={"employee_ids": [people["staff"].id]}, headers=auth("hr_admin"))
    assert get(client, employee, "ess").json()["has_shift"] is True

def test_the_ess_month_is_the_pay_cycle_when_cycles_start_on_the_26th(client, auth, db, people):
    from app.models import SettingValue

    db.add(SettingValue(screen="payroll-setup:Apex Solutions", field="monthStartDay", value="26"))
    db.commit()
    body = get(client, auth("employee"), "ess", month="2026-03").json()
    assert (body["cycle_start"], body["month"], body["month_label"], body["period"]) == (26, "2026-03", "Mar 2026", ["2026-02-26", "2026-03-25"])
    assert [(row["month"], row["day"]) for row in body["days"]][:2] == [("Feb", 26), ("Feb", 27)] and len(body["days"]) == 28 and body["days"][-1]["day"] == 25
    assert body["days"][0]["weekday"] == "Thu"  # 26 February 2026
    # without a month it is the cycle that contains today: from the 26th on that is next month's
    current = get(client, auth("employee"), "ess").json()
    today = date.today()
    assert current["month"] == (f"{today.year + (today.month == 12)}-{today.month % 12 + 1:02d}" if today.day >= 26 else today.strftime("%Y-%m")) and current["is_current"] is True


def test_ess_chart_uses_updated_cycle_shift_on_days_from_the_26th(client, auth, db, people):
    """November's 9 PM shift must drive Late/Scheduled Hrs for 26–31 Oct on the Nov 26→25 chart."""
    from app.models import AttendanceDay, ListRecord, SettingValue

    hr = auth("hr_admin")
    db.add(SettingValue(screen="payroll-setup:Apex Solutions", field="monthStartDay", value="26"))
    db.add(ListRecord(screen="catalog-shift", cells=["0800 PM 0500 AM", "0800 PM 0500 AM", "20:00", "05:00", "", "", "No", "Yes", "No", "", "", "", ""], status="Active"))
    db.add(ListRecord(screen="catalog-shift", cells=["0900 PM 0600 AM", "0900 PM 0600 AM", "21:00", "06:00", "", "", "No", "Yes", "No", "", "", "", ""], status="Active"))
    db.commit()
    oct_days = {str(d): ("OFF" if date(2026, 10, d).weekday() >= 5 else "0800 PM 0500 AM") for d in range(1, 32)}
    nov_days = {str(d): ("OFF" if date(2026, 11, d).weekday() >= 5 else "0900 PM 0600 AM") for d in range(1, 31)}
    for year, month, name, days in ((2026, 10, "Old Night", oct_days), (2026, 11, "New Night", nov_days)):
        created = client.post("/api/v1/schedules", json={"name": name, "year": year, "month": month, "days": days}, headers=hr)
        assert created.status_code == 201, created.text
        assert client.put(f"/api/v1/schedules/{created.json()['id']}/employees", json={"employee_ids": [people["staff"].id]}, headers=hr).status_code == 200
    # In at 21:13: Late on the old 8 PM October plan, on time for the updated 9 PM November cycle shift.
    db.add(AttendanceDay(employee_id=people["staff"].id, day=date(2026, 10, 26), date_in=date(2026, 10, 26), time_in="21:13",
                          date_out=date(2026, 10, 27), time_out="06:01", status="Present", source="device"))
    db.commit()
    row = next(day for day in get(client, auth("employee"), "ess", month="2026-11").json()["days"] if day["month"] == "Oct" and day["day"] == 26)
    assert row["status"] == "Present" and "Late" not in row["flags"]
    assert row["scheduled"] == 9.0

def test_probation_reminder_lists_those_due_soonest_first(client, auth, db, people):
    from datetime import date, timedelta

    staff, other = people["staff"], people["other"]
    staff.employment_status, staff.joining_date = "Probation", (date.today() - timedelta(days=95)).isoformat()  # over by 5 days
    other.employment_status, other.joining_date = "Probation", (date.today() - timedelta(days=10)).isoformat()  # 80 days left: not due yet
    db.commit()
    body = client.get("/api/v1/dashboard/attendance", headers=auth("hr_admin")).json()
    due = body["reminders"]["Confirmation of employee is pending"]
    assert len(due) == 1 and "Test Employee" in due[0] and "is over since" in due[0] and "5 day(s) ago" in due[0]


def load_attendance(db, people, day, extra=6):
    """Punches for the two fixture employees and enough others that `day` counts as a loaded attendance day."""
    from app.models import AttendanceDay

    staff = [people["staff"], people["other"]]
    for index in range(extra):
        person = Employee(code=f"L-{index}", name=f"Loaded {index}")
        db.add(person)
        staff.append(person)
    db.flush()
    for person in staff:
        db.add(AttendanceDay(employee_id=person.id, day=day, date_in=day, time_in="09:00", date_out=day, time_out="18:00", source="device"))
    db.commit()


def test_dashboards_use_the_last_loaded_day_when_nothing_newer_is_there(client, auth, db, people):
    through = date.today() - timedelta(days=10)
    while through.weekday() > 4:  # a Saturday or Sunday shows as "Present On Holiday": the test would fail on every day whose date minus ten is a weekend
        through -= timedelta(days=1)
    load_attendance(db, people, through)
    hr = auth("hr_admin")
    attendance = get(client, hr, "attendance", day="Today").json()
    assert attendance["day"] == str(through) and "loaded up to" in attendance["note"]
    assert dict((name, value) for name, value in attendance["overall"])["Present Employees"] == 8

    ess = get(client, auth("employee"), "ess").json()
    assert ess["data_through"] == str(through) and ess["month"] == through.strftime("%Y-%m") and ess["is_current"] == (through.month == date.today().month)
    statuses = {row["day"]: row["status"] for row in ess["days"]}
    assert statuses[through.day] == "Present"
    later = [day for day, status in statuses.items() if date(through.year, through.month, day) > through]
    assert all(statuses[day] == "" for day in later)  # not loaded yet: neither present nor absent
    assert not any(row[0] == (through + timedelta(days=1)).strftime("%d-%b-%Y") for row in ess["missing"])

    other_month = get(client, auth("employee"), "ess", month=(through.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")).json()
    assert other_month["month"] != ess["month"] and other_month["days"]
    assert get(client, auth("employee"), "ess", month="not-a-month").status_code == 422


def test_dashboards_show_today_when_attendance_is_current(client, auth, db, people):
    load_attendance(db, people, date.today() - timedelta(days=1))
    attendance = get(client, auth("hr_admin"), "attendance", day="Today").json()
    assert attendance["day"] == str(date.today()) and attendance["note"] == ""
    ess = get(client, auth("employee"), "ess").json()
    assert ess["data_through"] == "" and ess["is_current"] is True


def test_ess_team_people_and_other_employees(client, auth, db, people):
    staff, other = people["staff"], people["other"]
    other.reports_to = f"Test Employee ({staff.code})"
    staff.reports_to = "Boss Person (B-1)"
    db.add(Employee(code="B-1", name="Boss Person", designation="Director"))
    db.commit()
    ess = get(client, auth("employee"), "ess").json()
    assert ess["team"]["manager"]["name"] == "Boss Person" and [m["code"] for m in ess["team"]["members"]] == ["E-2"]
    assert [row[1] for row in ess["people"]] == ["Test Employee (E-1)", "Other Employee (E-2)"]  # herself and her team
    team_view = get(client, auth("employee"), "ess", employee_id=other.id).json()
    assert team_view["viewing"]["code"] == "E-2" and team_view["employee"]["code"] == "E-1"  # the graph is theirs, the rest stays hers
    assert get(client, auth("employee"), "ess", employee_id=db.scalar(__import__("sqlalchemy").select(Employee.id).where(Employee.code == "B-1"))).status_code == 422
    hr = get(client, auth("hr_admin"), "ess")
    assert hr.status_code == 200 and hr.json()["employee"] is None


def test_ess_summary_requests_and_photo(client, auth, db, people):
    employee = auth("employee")
    for kind in ("Casual Leave", "Sick Leave"):
        client.post("/api/v1/requests/leave-request", json={"data": {"employeeId": str(people["staff"].id), "values": {"LeaveType": kind, "FromDate": "2026-03-16", "ToDate": "2026-03-16", "Duration": "Quarter Day"}}}, headers=employee)
    ess = get(client, employee, "ess").json()
    names = [row[0] for row in ess["summary"]]
    assert names == ["Present Days", "Absent Days", "Leave Days", "Half Day Leave", "Quarter Day Leave", "Off Days", "Late Arrivals", "Early Departures", "Missing Entries"]
    assert all({"day", "weekday", "hours", "shift_hours", "scheduled", "status", "in", "out"} <= set(day) for day in ess["days"])
    assert all(len(row) == 5 for row in ess["missing"])
    stats = {row["screen"]: row for row in ess["request_stats"]}
    assert stats["leave-request"]["applied"] >= 1
    assert client.put("/api/v1/dashboard/ess/photo", json={"image": "data:image/png;base64,iVBORw0KGgoAAAA="}, headers=employee).status_code == 200
    assert get(client, employee, "ess").json()["employee"]["photo"] == "data:image/png;base64,iVBORw0KGgoAAAA="
    assert client.put("/api/v1/dashboard/ess/photo", json={"image": "http://evil/x.png"}, headers=employee).status_code == 422
    assert client.put("/api/v1/dashboard/ess/photo", json={"image": ""}, headers=employee).status_code == 200
    assert get(client, employee, "ess").json()["employee"]["photo"] == ""
    assert client.put("/api/v1/dashboard/ess/photo", json={"image": ""}, headers=auth("developer")).status_code == 422  # no employee linked


def test_polls_can_be_voted_in_and_counted(client, auth, db, people):
    from app.models import Poll

    poll = Poll(title="Shift preference", ends_on=(date.today() + timedelta(days=3)).isoformat(), status="Open", options=["Day", "Night"])
    closed = Poll(title="Old", ends_on="2020-01-01", status="Open", options=["A", "B"])
    plain = Poll(title="No options", ends_on="", status="Open", options=None)
    db.add_all([poll, closed, plain])
    db.commit()
    employee, other = auth("employee"), auth("hr_admin")
    listed = {p["title"]: p for p in client.get("/api/v1/polls", headers=employee).json()}
    assert listed["Shift preference"]["can_vote"] is True and listed["Shift preference"]["votes"] == {"Day": 0, "Night": 0}
    assert listed["Old"]["can_vote"] is False and listed["No options"]["can_vote"] is False
    vote = client.post(f"/api/v1/polls/{poll.id}/vote", json={"option": "Night"}, headers=employee)
    assert vote.status_code == 200 and vote.json()["my_vote"] == "Night" and vote.json()["votes"] == {"Day": 0, "Night": 1}
    client.post(f"/api/v1/polls/{poll.id}/vote", json={"option": "Day"}, headers=employee)  # a changed mind replaces the vote
    client.post(f"/api/v1/polls/{poll.id}/vote", json={"option": "Day"}, headers=other)
    after = client.get("/api/v1/polls", headers=employee).json()
    mine = next(p for p in after if p["title"] == "Shift preference")
    assert mine["votes"] == {"Day": 2, "Night": 0} and mine["my_vote"] == "Day"
    assert client.post(f"/api/v1/polls/{poll.id}/vote", json={"option": "Maybe"}, headers=employee).status_code == 422
    assert client.post(f"/api/v1/polls/{closed.id}/vote", json={"option": "A"}, headers=employee).status_code == 409
    assert client.post("/api/v1/polls/999/vote", json={"option": "A"}, headers=employee).status_code == 404
    assert client.post(f"/api/v1/polls/{poll.id}/vote", json={"option": "Day"}).status_code == 401


def test_quick_view_has_its_own_day_and_the_employee_list_is_complete(client, auth, db, people):
    load_attendance(db, people, date.today() - timedelta(days=1))
    hr = auth("hr_admin")
    both = get(client, hr, "attendance", day="Today", quick_day="Yesterday", quick="Absent").json()
    assert both["day"] == str(date.today())
    # yesterday everybody who punched is present; today nobody has punched yet, so everyone is absent on a working day
    names_yesterday = {row[0] for row in both["quick"]}
    same = get(client, hr, "attendance", day="Yesterday", quick="Absent").json()
    assert names_yesterday == {row[0] for row in same["quick"]}
    assert set(both["people"]) >= {"Test Employee", "Other Employee", "Loaded 0"}  # every employee in scope can be picked, not only those with punches


def test_reminders_include_documents_and_contracts_that_are_expiring(client, auth, db, people):
    staff = people["staff"]
    soon = (date.today() + timedelta(days=10)).strftime("%d-%b-%Y")
    old = (date.today() - timedelta(days=5)).isoformat()
    staff.profile = {"CnicExpiryDate": soon, "VisaExpiryDate": old, "PassportExpiryDate": (date.today() + timedelta(days=400)).isoformat()}
    db.commit()
    reminders = get(client, auth("hr_admin"), "attendance").json()["reminders"]
    assert any("Test Employee CNIC expires on" in line and "10 day(s) left" in line for line in reminders["CNIC expired"])
    assert any("Test Employee Visa expired on" in line for line in reminders["VISA expired"])
    assert not reminders["Passport expired"]  # more than 30 days away
    assert list(reminders)[:3] == ["Salary of employee not created", "Absent for consecutive 3 days", "Schedule of month is not created"] and "PF Contribution Pending" in reminders


def test_ess_lists_the_approvals_waiting_for_me(client, auth, db, people):
    staff, other = people["staff"], people["other"]
    other.reports_to = f"Test Employee ({staff.code})"  # the manager of E-2 is E-1, who has a login
    db.commit()
    asked = client.post("/api/v1/requests/leave-request", json={"data": {"employeeId": str(other.id), "values": {"LeaveType": "Casual Leave", "FromDate": "2026-03-16", "ToDate": "2026-03-16", "Duration": "Full Day"}}}, headers=auth("hr_admin"))
    assert asked.status_code == 201, asked.text
    assert {"screen": "leave-request", "count": 1} in get(client, auth("employee"), "ess").json()["approvals"]
    hr = get(client, auth("hr_admin"), "ess").json()["approvals"]
    assert not [row for row in hr if row["screen"] == "leave-request"]  # the manager is the current approver, not HR
    assert {"screen": "payslips", "count": 0} in hr  # a payroll approver also sees the payslips waiting



def test_a_poll_is_for_its_audience_and_can_be_edited_and_deleted(client, auth, db, people):
    staff, other = people["staff"], people["other"]
    staff.station, staff.employee_group = "NTP", "Apex"
    other.station, other.employee_group = "ALP", "Apex"
    db.commit()
    hr = auth("hr_admin")
    body = {"title": "Office move", "start_date": "2026-01-01", "ends_on": (date.today() + timedelta(days=5)).isoformat(), "question": "Where should we sit?",
            "options": ["Floor 1", "Floor 2"], "audience": {"station": ["NTP"], "gender": "ALL", "exempted": [], "send_email": "No"}}
    made = client.post("/api/v1/polls", json=body, headers=hr)
    assert made.status_code == 201 and made.json()["question"] == "Where should we sit?" and made.json()["audience"]["station"] == ["NTP"]
    poll_id = made.json()["id"]
    assert "Office move" in [p["title"] for p in client.get("/api/v1/polls", headers=auth("employee")).json()]  # staff (NTP) is in the audience
    assert client.post(f"/api/v1/polls/{poll_id}/vote", json={"option": "Floor 1"}, headers=auth("employee")).status_code == 200
    assert client.get("/api/v1/notifications", headers=auth("employee")).json()["items"][0]["title"] == "New poll: Office move"

    # exempting a person, or choosing another station, takes the poll away from them
    body["audience"]["exempted"] = [staff.code]
    client.put(f"/api/v1/polls/{poll_id}", json=body, headers=hr)
    assert "Office move" not in [p["title"] for p in client.get("/api/v1/polls", headers=auth("employee")).json()]
    assert client.post(f"/api/v1/polls/{poll_id}/vote", json={"option": "Floor 1"}, headers=auth("employee")).status_code == 403
    assert "Office move" in [p["title"] for p in client.get("/api/v1/polls", headers=hr).json()]  # HR sees every poll

    # an option that goes takes its votes with it
    body["audience"]["exempted"] = []
    client.post(f"/api/v1/polls/{poll_id}/vote", json={"option": "Floor 1"}, headers=hr)
    body["options"] = ["Floor 2", "Floor 3"]
    updated = client.put(f"/api/v1/polls/{poll_id}", json=body, headers=hr).json()
    assert updated["votes"] == {"Floor 2": 0, "Floor 3": 0}
    assert client.get("/api/v1/polls", params={"q": "move"}, headers=hr).json()[0]["id"] == poll_id and client.get("/api/v1/polls", params={"q": "zzz"}, headers=hr).json() == []
    assert client.post("/api/v1/polls", json={**body, "options": ["A", "A"]}, headers=hr).status_code == 422
    assert client.delete(f"/api/v1/polls/{poll_id}", headers=auth("employee")).status_code == 403
    assert client.delete(f"/api/v1/polls/{poll_id}", headers=hr).status_code == 204
    assert client.delete(f"/api/v1/polls/{poll_id}", headers=hr).status_code == 404


def test_the_matrix_counts_exits_by_leaving_date_and_lists_unset_values_last(client, auth, db, people):
    staff, other = people["staff"], people["other"]
    staff.designation, other.designation = "--", "Lead"
    other.account_status, other.joining_date, other.profile = "Inactive", "2020-02-01", {"LeavingDate": "2025-03-04"}
    db.commit()
    data = get(client, auth("hr_admin"), "matrix").json()
    by_year = {row["year"]: row for row in data["years"]}
    assert by_year[2025]["exits"] == 1 and by_year[2025]["joined"] == 0
    assert data["designation"][-1][0] == "Not Set"
