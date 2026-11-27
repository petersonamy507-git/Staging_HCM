"""Amend Attendance, Amend Employee Shift, schedules, repost, close summary and approval effects."""

from datetime import date

from app.models import ListRecord

DAYS = "/api/v1/attendance/days"
SHIFTS = "/api/v1/attendance/shifts"


def add_shift(db, name="Day", start="09:00", end="18:00"):
    db.add(ListRecord(screen="catalog-shift", cells=[name, name, start, end, "", "", "No", "No", "No", "", "", "", ""], status="Active"))
    db.commit()


def schedule(client, headers, people, days):
    created = client.post("/api/v1/schedules", json={"name": "Office", "year": 2026, "month": 3, "days": days}, headers=headers)
    assert created.status_code == 201, created.text
    sid = created.json()["id"]
    assigned = client.put(f"/api/v1/schedules/{sid}/employees", json={"employee_ids": [people["staff"].id]}, headers=headers)
    assert assigned.status_code == 200 and assigned.json() == [people["staff"].id]
    return sid


def test_hr_only(client, auth):
    assert client.get(DAYS, params={"from_date": "2026-03-02", "to_date": "2026-03-02"}, headers=auth("employee")).status_code == 403


def test_amend_attendance_flags_and_statuses(client, auth, db, people):
    hr = auth("hr_admin")
    add_shift(db)
    schedule(client, hr, people, {"2": "Day", "3": "Day", "4": "Day", "7": "OFF"})
    saved = client.put(DAYS, json={"rows": [
        {"employee_id": people["staff"].id, "day": "2026-03-02", "time_in": "09:45", "time_out": "18:00"},
        {"employee_id": people["staff"].id, "day": "2026-03-03", "time_in": "09:00", "time_out": ""},
        {"employee_id": people["staff"].id, "day": "2026-03-07", "time_in": "10:00", "time_out": "14:00"},
    ]}, headers=hr)
    assert saved.status_code == 200, saved.text
    rows = client.get(DAYS, params={"from_date": "2026-03-02", "to_date": "2026-03-07", "code": "E-1"}, headers=hr).json()["items"]
    by_day = {row["day"]: row for row in rows}
    assert by_day["2026-03-02"]["status"] == "Present" and by_day["2026-03-02"]["flags"] == ["Late"]
    assert by_day["2026-03-02"]["schedule_in"] == "09:00"
    assert by_day["2026-03-03"]["status"] == "Missing Attendance"
    assert by_day["2026-03-04"]["status"] == "Absent"
    assert by_day["2026-03-07"]["status"] == "Present On Holiday"
    late = client.get(DAYS, params={"from_date": "2026-03-01", "to_date": "2026-03-31", "type": "Late"}, headers=hr).json()
    assert late["total"] == 1

    bad = client.put(DAYS, json={"rows": [{"employee_id": people["staff"].id, "day": "2026-03-02", "time_in": "25:00"}]}, headers=hr)
    assert bad.status_code == 422


def test_shift_override_and_reset(client, auth, db, people):
    hr = auth("hr_admin")
    add_shift(db)
    add_shift(db, "Night", "21:00", "06:00")
    schedule(client, hr, people, {"2": "Day"})
    params = {"from_date": "2026-03-02", "to_date": "2026-03-02", "code": "E-1"}
    assert client.put(SHIFTS, json={"rows": [{"employee_id": people["staff"].id, "day": "2026-03-02", "shift": "Night"}]}, headers=hr).status_code == 200
    row = client.get(SHIFTS, params=params, headers=hr).json()["items"][0]
    assert row["schedule_shift"] == "Day" and row["shift"] == "Night" and row["overridden"] is True
    assert client.put(SHIFTS, json={"rows": [{"employee_id": people["staff"].id, "day": "2026-03-02", "shift": None}]}, headers=hr).status_code == 200
    assert client.get(SHIFTS, params=params, headers=hr).json()["items"][0]["shift"] == "Day"
    unknown = client.put(SHIFTS, json={"rows": [{"employee_id": people["staff"].id, "day": "2026-03-02", "shift": "Nope"}]}, headers=hr)
    assert unknown.status_code == 422


def test_schedule_copy_upload_and_list(client, auth, db, people):
    hr = auth("hr_admin")
    add_shift(db)
    schedule(client, hr, people, {"31": "Day", "2": "Day"})
    copied = client.post("/api/v1/schedules/copy", json={"from_year": 2026, "from_month": 3, "to_year": 2026, "to_month": 4}, headers=hr).json()
    assert copied == {"schedules": 1, "employees": 1}
    april = client.get("/api/v1/schedules", params={"year": 2026, "month": 4}, headers=hr).json()
    assert april[0]["employees"] == 1 and "31" not in april[0]["days"]
    unscheduled = client.get("/api/v1/schedules/unscheduled", params={"year": 2026, "month": 4}, headers=hr).json()
    assert [row["EmployeeCode"] for row in unscheduled] == ["E-2"]
    up = client.post("/api/v1/schedules/upload", json={"year": 2026, "month": 4, "rows": [{"EmployeeCode": "E-2", "ScheduleName": "Office"}, {"EmployeeCode": "X", "ScheduleName": "Office"}]}, headers=hr).json()
    assert up["saved"] == 1 and len(up["skipped"]) == 1
    assert client.get("/api/v1/schedules", params={"year": 2026, "month": 4}, headers=hr).json()[0]["employees"] == 2
    # organisation filters keep only the schedules that hold a matching employee and count just those
    one = client.get("/api/v1/schedules", params={"year": 2026, "month": 4, "employee": people["staff"].name}, headers=hr).json()
    assert [(item["name"], item["employees"]) for item in one] == [("Office", 1)]
    assert client.get("/api/v1/schedules", params={"year": 2026, "month": 4, "station": "No Such Station"}, headers=hr).json() == []


def test_schedule_roster_lists_members_and_sets_shift(client, auth, db, people):
    hr = auth("hr_admin")
    add_shift(db)
    schedule(client, hr, people, {"2": "Day"})
    params = {"year": 2026, "month": 3, "name": "Office"}
    roster = client.get("/api/v1/schedules/roster", params=params, headers=hr).json()
    assert [row["code"] for row in roster["members"]] == ["E-1"]
    assert [row["code"] for row in roster["unscheduled"]] == ["E-2"]
    # the member is already scheduled, so only the unscheduled one is added
    body = {**params, "employee_ids": [people["staff"].id, people["other"].id]}
    assert client.post("/api/v1/schedules/roster", json=body, headers=hr).json() == {"saved": 1, "also": [], "missing": []}
    roster = client.get("/api/v1/schedules/roster", params=params, headers=hr).json()
    assert sorted(row["code"] for row in roster["members"]) == ["E-1", "E-2"] and roster["unscheduled"] == []
    assert client.post("/api/v1/schedules/roster", json={**body, "name": "Nope"}, headers=hr).status_code == 404
    # Unschedule takes the chosen people off again; they are unscheduled afterwards
    assert client.post("/api/v1/schedules/roster/unschedule", json={**params, "employee_ids": [people["other"].id]}, headers=hr).json() == {"removed": 1}
    roster = client.get("/api/v1/schedules/roster", params=params, headers=hr).json()
    assert [row["code"] for row in roster["members"]] == ["E-1"] and [row["code"] for row in roster["unscheduled"]] == ["E-2"]
    assert client.post("/api/v1/schedules/roster/unschedule", json={**params, "employee_ids": [people["other"].id]}, headers=auth("employee")).status_code == 403
    assert client.get("/api/v1/schedules/roster", params=params, headers=auth("employee")).status_code == 403


def test_set_shift_can_put_the_same_people_on_the_same_shift_in_more_months(client, auth, db, people):
    hr = auth("hr_admin")
    add_shift(db)
    schedule(client, hr, people, {"2": "Day"})  # Office, March 2026, with E-1
    client.post("/api/v1/schedules", json={"name": "Office", "year": 2026, "month": 4, "days": {"1": "Day"}}, headers=hr)
    other = people["other"].id
    body = {"year": 2026, "month": 3, "name": "Office", "employee_ids": [other], "also_months": ["2026-04", "2026-05", "2026-03", "2026-04"]}
    done = client.post("/api/v1/schedules/roster", json=body, headers=hr).json()
    # March (the shift's own month) and the repeats are not counted again; May has no "Office" schedule
    assert done == {"saved": 1, "also": [{"month": "2026-04", "saved": 1}], "missing": ["2026-05"]}
    april = client.get("/api/v1/schedules/roster", params={"year": 2026, "month": 4, "name": "Office"}, headers=hr).json()
    assert [row["code"] for row in april["members"]] == ["E-2"]
    assert client.post("/api/v1/schedules/roster", json={**body, "also_months": ["soon"]}, headers=hr).status_code == 422


def test_amend_attendance_lists_only_days_that_have_a_shift(client, auth, db, people):
    hr = auth("hr_admin")
    add_shift(db)
    schedule(client, hr, people, {"2": "Day", "3": "Day", "7": "OFF"})
    window = {"from_date": "2026-03-01", "to_date": "2026-03-07"}
    everything = client.get(DAYS, params={**window, "code": "E-1"}, headers=hr).json()
    assert everything["total"] == 7  # the plain list still has every day
    planned = client.get(DAYS, params={**window, "code": "E-1", "scheduled": "true"}, headers=hr).json()
    assert [row["day"] for row in planned["items"]] == ["2026-03-02", "2026-03-03", "2026-03-07"] and planned["total"] == 3  # OFF is a shift of its own
    assert client.get(DAYS, params={**window, "code": "E-2", "scheduled": "true"}, headers=hr).json() == {"items": [], "total": 0, "page": 1, "size": 30}  # no schedule: No Record Found

def test_close_summary_counts_and_penalty(client, auth, db, people):
    hr = auth("hr_admin")
    add_shift(db)
    db.add(ListRecord(screen="catalog-attendance-penalty-rule", cells=["Late rule", "--ALL--", "Late", "Deduct Leave based on Count", "2", "None", "0.5", "Every Time", "ALL", "ALL", "0", ["Full Day"], "No", "No", []], status=""))
    db.commit()
    schedule(client, hr, people, {str(day): "Day" for day in range(2, 7)})  # Mon 2 .. Fri 6 March 2026, rest unscheduled
    client.put(DAYS, json={"rows": [{"employee_id": people["staff"].id, "day": f"2026-03-0{day}", "time_in": "09:45", "time_out": "19:00"} for day in (2, 3, 4, 5)]}, headers=hr)
    row = client.get("/api/v1/attendance/close", params={"year": 2026, "month": 3, "code": "E-1"}, headers=hr).json()["items"][0]
    assert row["total_days"] == 30 and row["present"] == 4  # a month is always 30 paid days, also March with its 31 and row["irregular"] == 4
    assert "4 Late 1 Penalty" in row["penalties"]
    assert float(row["ot_weekday"]) == 1.0  # 15 minutes over the 9-hour shift on four days


def test_a_missing_punch_day_counts_as_present(client, auth, db, people):
    """One punch only (Missing Attendance) is a day the person was there: it is in Present and in paid days, and still counted under Missing."""
    hr = auth("hr_admin")
    add_shift(db)
    schedule(client, hr, people, {str(day): "Day" for day in range(2, 7)})
    client.put(DAYS, json={"rows": [
        {"employee_id": people["staff"].id, "day": "2026-03-02", "time_in": "09:00", "time_out": "18:00"},
        {"employee_id": people["staff"].id, "day": "2026-03-03", "time_in": "09:00", "time_out": ""},  # out missing
        {"employee_id": people["staff"].id, "day": "2026-03-04", "time_in": "", "time_out": "18:00"},  # in missing
    ]}, headers=hr)
    row = client.get("/api/v1/attendance/close", params={"year": 2026, "month": 3, "code": "E-1"}, headers=hr).json()["items"][0]
    assert row["present"] == 3 and row["missing"] == 2  # the full day and both one-punch days


def test_repost_records_history(client, auth, people):
    hr = auth("hr_admin")
    done = client.post("/api/v1/attendance/repost", json={"from_date": "2026-03-01", "to_date": "2026-03-31"}, headers=hr)
    assert done.status_code == 200 and done.json()["employees"] == 2
    assert len(client.get("/api/v1/attendance/reposts", headers=hr).json()) == 1


def test_register_upload_codes(client, auth, db, people):
    hr = auth("hr_admin")
    add_shift(db)
    schedule(client, hr, people, {"2": "Day", "3": "Day"})
    result = client.post("/api/v1/attendance/register", json={"from_date": "2026-03-01", "to_date": "2026-03-31", "rows": [{"code": "E-1", "days": {"2026-03-02": "P", "2026-03-03": "P(L)"}}]}, headers=hr).json()
    assert result["saved"] == 2
    rows = {r["day"]: r for r in client.get(DAYS, params={"from_date": "2026-03-02", "to_date": "2026-03-03", "code": "E-1"}, headers=hr).json()["items"]}
    assert rows["2026-03-02"]["time_in"] == "09:00" and rows["2026-03-03"]["flags"] == ["Late"]


def test_approved_attendance_and_shift_requests_take_effect(client, auth, db, people):
    hr = auth("hr_admin")
    add_shift(db)
    add_shift(db, "Night", "21:00", "06:00")
    req = client.post("/api/v1/requests/attendance-request", json={"data": {"employeeId": people["staff"].id, "values": {
        "AttendanceDate": "2026-03-02", "InDate": "2026-03-02", "InTime": "09:00", "OutDate": "2026-03-02", "OutTime": "18:00"}}}, headers=auth("employee")).json()
    client.patch(f"/api/v1/requests/attendance-request/{req['id']}/decision", json={"decision": "Approved"}, headers=hr)
    day = client.get(DAYS, params={"from_date": "2026-03-02", "to_date": "2026-03-02", "code": "E-1"}, headers=hr).json()["items"][0]
    assert day["time_in"] == "09:00" and day["time_out"] == "18:00"

    shift = client.post("/api/v1/requests/shift-request", json={"data": {"employeeId": people["staff"].id, "values": {"ShiftDate": "2026-03-03", "DesiredShift": "Night"}}}, headers=auth("employee")).json()
    client.patch(f"/api/v1/requests/shift-request/{shift['id']}/decision", json={"decision": "Approved"}, headers=hr)
    row = client.get(SHIFTS, params={"from_date": "2026-03-03", "to_date": "2026-03-03", "code": "E-1"}, headers=hr).json()["items"][0]
    assert row["shift"] == "Night"
    assert date(2026, 3, 3).weekday() == 1


def test_signed_in_today_is_present_not_missing(client, auth, db, people):
    from datetime import date

    hr = auth("hr_admin")
    add_shift(db)
    today = date.today()
    days = {str(d): "Day" for d in range(1, 29)}
    created = client.post("/api/v1/schedules", json={"name": "Office", "year": today.year, "month": today.month, "days": days}, headers=hr).json()
    client.put(f"/api/v1/schedules/{created['id']}/employees", json={"employee_ids": [people["staff"].id]}, headers=hr)
    client.put(DAYS, json={"rows": [{"employee_id": people["staff"].id, "day": str(today), "time_in": "10:00", "time_out": ""}]}, headers=hr)
    row = client.get(DAYS, params={"from_date": str(today), "to_date": str(today), "code": "E-1"}, headers=hr).json()["items"][0]
    if today.day <= 28:
        assert row["status"] == "Present" and row["flags"] == ["Late"]


def test_punches_must_make_sense(client, auth, db, people):
    hr, staff = auth("hr_admin"), people["staff"]
    put = lambda **row: client.put("/api/v1/attendance/days", json={"rows": [{"employee_id": staff.id, "day": "2026-03-02", **row}]}, headers=hr)
    assert put(time_in="18:00", time_out="09:00").status_code == 422  # out before in on the same date
    assert put(date_in="2026-03-03", time_in="09:00", date_out="2026-03-02", time_out="10:00").status_code == 422
    assert put(time_in="22:00", date_out="2026-03-03", time_out="06:00").status_code == 200  # night shift
    future = client.put("/api/v1/attendance/days", json={"rows": [{"employee_id": staff.id, "day": "2999-01-01", "time_in": "09:00"}]}, headers=hr)
    assert future.status_code == 422 and "future" in future.json()["detail"]


def test_register_skips_unknown_marks_and_keeps_punches(client, auth, db, people):
    hr = auth("hr_admin")
    client.put("/api/v1/attendance/days", json={"rows": [{"employee_id": people["staff"].id, "day": "2026-03-02", "time_in": "09:00", "time_out": "18:00"}]}, headers=hr)
    result = client.post("/api/v1/attendance/register", json={"from_date": "2026-03-01", "to_date": "2026-03-31", "rows": [{"code": "E-1", "days": {"2026-03-02": "Present"}}]}, headers=hr).json()
    assert result["saved"] == 0 and "unknown mark" in result["skipped"][0]
    day = client.get("/api/v1/attendance/days", params={"from_date": "2026-03-02", "to_date": "2026-03-02", "code": "E-1"}, headers=hr).json()["items"][0]
    assert day["time_in"] == "09:00"


def test_attendance_requests_are_validated_and_not_duplicated(client, auth, people):
    employee = auth("employee")
    mk = lambda **values: client.post("/api/v1/requests/attendance-request", json={"data": {"employeeId": people["staff"].id, "values": values}}, headers=employee)
    assert mk(AttendanceDate="2026-03-02", InTime="18:00", OutTime="09:00").status_code == 422
    assert mk(AttendanceDate="2999-01-01", InTime="09:00", OutTime="18:00").status_code == 422
    assert mk(AttendanceDate="2026-03-02", InTime="09:00", OutTime="18:00").status_code == 201
    assert mk(AttendanceDate="2026-03-02", InTime="09:30", OutTime="18:00").status_code == 409  # same day still pending
    assert mk(AttendanceDate="2026-03-03", InTime="09:00", OutTime="18:00").status_code == 201
    sheet = lambda start, end: client.post("/api/v1/requests/worksheet", json={"data": {"employeeId": people["staff"].id, "values": {"Title": "t", "StartTime": start, "EndTime": end}}}, headers=employee).status_code
    assert sheet("17:00", "09:00") == 422 and sheet("09:00", "17:00") == 201


def test_today_without_a_punch_is_not_absent_yet(client, auth, db, people):
    hr = auth("hr_admin")
    add_shift(db)
    today = date.today()
    rows = client.get("/api/v1/attendance/days", params={"from_date": today.isoformat(), "to_date": today.isoformat(), "code": "E-1"}, headers=hr).json()["items"]
    assert rows[0]["status"] != "Absent"


def test_a_holiday_can_be_limited_to_stations(client, auth, db, people):
    hr = auth("hr_admin")
    people["staff"].station, people["other"].station = "KHI", "LHE"
    db.add(ListRecord(screen="gazettedHolidays", cells=["Sindh Day", "2026-03-04", "KHI", "Active"], status="Active"))
    db.add(ListRecord(screen="gazettedHolidays", cells=["National Day", "2026-03-05", "ALL", "Active"], status="Active"))
    db.commit()
    add_shift(db)
    schedule(client, hr, people, {"4": "Day", "5": "Day"})
    status = lambda code, day: client.get("/api/v1/attendance/days", params={"from_date": day, "to_date": day, "code": code}, headers=hr).json()["items"][0]["status"]
    assert status("E-1", "2026-03-04") == "Gazetted Holiday"  # Karachi has the day off
    assert status("E-2", "2026-03-04") == "Absent"  # Lahore does not
    assert status("E-1", "2026-03-05") == status("E-2", "2026-03-05") == "Gazetted Holiday"


def test_late_grace_is_thirty_minutes_unless_changed(client, auth, db, people):
    from app.models import SettingValue

    hr = auth("hr_admin")
    add_shift(db)
    schedule(client, hr, people, {"2": "Day", "3": "Day"})
    put = lambda day, time_in: client.put("/api/v1/attendance/days", json={"rows": [{"employee_id": people["staff"].id, "day": day, "time_in": time_in, "time_out": "18:00"}]}, headers=hr)
    flags = lambda day: client.get(DAYS, params={"from_date": day, "to_date": day, "code": "E-1"}, headers=hr).json()["items"][0]["flags"]
    put("2026-03-02", "09:30")
    put("2026-03-03", "09:31")
    assert "Late" not in flags("2026-03-02") and "Late" in flags("2026-03-03")  # 30 minutes of grace
    db.add(SettingValue(screen="attendance-general", field="lateGraceMinutes", value="0"))
    db.commit()
    assert "Late" in flags("2026-03-02")


def test_current_shift_lookup_is_private_to_the_employee(client, auth, db, people):
    add_shift(db)
    hr = auth("hr_admin")
    schedule(client, hr, people, {"2": "Day"})
    ask = lambda role, employee, day="2026-03-02": client.get("/api/v1/attendance/shift-of", params={"employee_id": employee, "day": day}, headers=auth(role))
    assert ask("employee", people["staff"].id).json() == {"shift": "Day"}
    assert ask("employee", people["other"].id).status_code == 403
    assert ask("hr_admin", people["staff"].id).json() == {"shift": "Day"}
    assert ask("hr_admin", people["staff"].id, "nonsense").status_code == 422


def test_shift_timing_change_applies_across_open_pay_cycle(client, auth, db, people):
    """Editing Shift Plan times updates the open 26→25 cycle; only days before that cycle keep the old window."""
    from datetime import timedelta

    from app.models import ScheduleTemplate, SettingValue
    from app.services import attendance as att
    from sqlalchemy import select

    hr = auth("hr_admin")
    db.add(SettingValue(screen="payroll-setup:Apex Solutions", field="monthStartDay", value="26"))
    db.commit()
    today = date.today()
    cycle = att.cycle_start_day(db)
    if cycle > 1 and today.day >= cycle:
        end_year, end_month = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
    else:
        end_year, end_month = today.year, today.month
    cycle_first, _ = att.period_of(cycle, end_year, end_month)
    before_cycle = cycle_first - timedelta(days=1)
    in_cycle = cycle_first
    future = today + timedelta(days=1)
    add_shift(db, "Day", "09:00", "18:00")

    def put_month(year: int, month: int, day_nums: list[int]) -> None:
        days = {str(d): "Day" for d in day_nums}
        created = client.post("/api/v1/schedules", json={"name": f"Office-{year}-{month}", "year": year, "month": month, "days": days}, headers=hr)
        assert created.status_code == 201, created.text
        assert client.put(f"/api/v1/schedules/{created.json()['id']}/employees", json={"employee_ids": [people["staff"].id]}, headers=hr).status_code == 200

    months: dict[tuple[int, int], list[int]] = {}
    for day in (before_cycle, in_cycle, today, future):
        months.setdefault((day.year, day.month), []).append(day.day)
    for (year, month), nums in months.items():
        put_month(year, month, sorted(set(nums)))

    shift_row = db.scalar(select(ListRecord).where(ListRecord.screen == "catalog-shift", ListRecord.is_deleted.is_(False)))
    cells = list(shift_row.cells)
    cells[3] = "17:00"
    assert client.put(f"/api/v1/records/catalog-shift/{shift_row.id}", json={"cells": cells, "status": "Active"}, headers=hr).status_code == 200

    old = client.get(DAYS, params={"from_date": str(before_cycle), "to_date": str(before_cycle), "code": "E-1"}, headers=hr).json()["items"][0]
    assert old["schedule_out"] == "18:00"
    for day in (in_cycle, today, future):
        row = client.get(DAYS, params={"from_date": str(day), "to_date": str(day), "code": "E-1"}, headers=hr).json()["items"][0]
        assert row["schedule_out"] == "17:00", day

    snap = f"Day · until {cycle_first.isoformat()}"
    db.expire_all()
    rows = list(db.scalars(select(ListRecord).where(ListRecord.screen == "catalog-shift", ListRecord.is_deleted.is_(False))))
    assert next(r for r in rows if r.cells and r.cells[0] == "Day").cells[3] == "17:00"
    assert next(r for r in rows if r.cells and r.cells[0] == snap).cells[3] == "18:00"
    template = db.scalar(select(ScheduleTemplate).where(ScheduleTemplate.year == before_cycle.year, ScheduleTemplate.month == before_cycle.month))
    assert template.days[str(before_cycle.day)] == snap


def test_an_employee_reads_only_their_own_day_times(client, auth, db, people):
    from datetime import date as _date
    from app.models import AttendanceDay
    db.add(AttendanceDay(employee_id=people["staff"].id, day=_date(2026, 4, 6), date_in=_date(2026, 4, 6), time_in="21:10", date_out=None, time_out="", status="Missing Attendance", source="device"))
    db.commit()
    mine = client.get("/api/v1/attendance/day-times", params={"employee_id": people["staff"].id, "day": "2026-04-06"}, headers=auth("employee")).json()
    assert mine == {"date_in": "2026-04-06", "time_in": "21:10", "date_out": "", "time_out": ""}
    assert client.get("/api/v1/attendance/day-times", params={"employee_id": people["other"].id, "day": "2026-04-06"}, headers=auth("employee")).status_code == 403
    assert client.get("/api/v1/attendance/day-times", params={"employee_id": people["staff"].id, "day": "2026-04-06"}, headers=auth("hr_admin")).status_code == 200


def test_an_attendance_request_cannot_put_the_punch_weeks_away(client, auth, db, people):
    """A mistyped Out Date (a month later) made one day 730 hours and flattened the dashboard chart: it is refused when the request is made."""
    def ask(**values):
        return client.post("/api/v1/requests/attendance-request", json={"data": {"employeeId": people["staff"].id, "values": {"AttendanceDate": "2026-03-02", "InDate": "2026-03-02", "InTime": "22:00", **values}}}, headers=auth("employee"))
    assert ask(OutDate="2026-04-02", OutTime="07:00").status_code == 422
    assert ask(OutDate="2026-03-03", OutTime="07:00").status_code == 201  # a night shift ends the next day
    assert ask(OutDate="2026-04-02").status_code == 422  # the Out Date alone is checked too


def test_an_approved_attendance_request_replaces_the_times_the_system_already_holds(client, auth, db, people):
    """The In and Out Time of the form are not locked: an employee may change what the system shows, and on approval the day takes the new times."""
    from app.models import AttendanceDay

    hr = auth("hr_admin")
    add_shift(db)
    db.add(AttendanceDay(employee_id=people["staff"].id, day=date(2026, 3, 2), date_in=date(2026, 3, 2), time_in="09:40", date_out=date(2026, 3, 2), time_out="17:00", status="Present", source="device"))
    db.commit()
    req = client.post("/api/v1/requests/attendance-request", json={"data": {"employeeId": people["staff"].id, "values": {
        "AttendanceDate": "2026-03-02", "InDate": "2026-03-02", "InTime": "09:00", "OutDate": "2026-03-02", "OutTime": "18:00", "Reason": "device was down"}}}, headers=auth("employee"))
    assert req.status_code == 201
    client.patch(f"/api/v1/requests/attendance-request/{req.json()['id']}/decision", json={"decision": "Approved"}, headers=hr)
    day = client.get(DAYS, params={"from_date": "2026-03-02", "to_date": "2026-03-02", "code": "E-1"}, headers=hr).json()["items"][0]
    assert day["time_in"] == "09:00" and day["time_out"] == "18:00"


def test_an_attendance_request_keeps_what_the_day_held_before_whoever_files_it(client, auth, db, people):
    """"Previous Data" of the Attendance Request Comparison: written by the server from the day, also when the employee files for themselves; never taken from the form."""
    from app.models import AttendanceDay

    add_shift(db)
    db.add(AttendanceDay(employee_id=people["staff"].id, day=date(2026, 3, 3), date_in=date(2026, 3, 3), time_in="21:05", status="Missing Attendance", source="device"))
    db.commit()
    req = client.post("/api/v1/requests/attendance-request", json={"data": {"employeeId": people["staff"].id, "values": {
        "AttendanceDate": "2026-03-03", "InDate": "2026-03-03", "InTime": "21:00", "OutDate": "2026-03-04", "OutTime": "06:00", "Reason": "forgot to clock out",
        "PreviousOutDate": "2026-03-04", "PreviousOutTime": "05:00"}}}, headers=auth("employee"))
    assert req.status_code == 201, req.text
    values = req.json()["data"]["values"]
    assert (values["PreviousInDate"], values["PreviousInTime"]) == ("2026-03-03", "21:05")
    assert "PreviousOutTime" not in values and "PreviousOutDate" not in values  # the day has no sign out; what the form claimed is dropped
    client.patch(f"/api/v1/requests/attendance-request/{req.json()['id']}/decision", json={"decision": "Approved"}, headers=auth("hr_admin"))
    kept = client.get("/api/v1/requests/attendance-request", headers=auth("hr_admin")).json()["items"][0]["data"]["values"]
    assert kept["PreviousInTime"] == "21:05" and kept["OutTime"] == "06:00"  # still the old sign in after the approval replaced the day

