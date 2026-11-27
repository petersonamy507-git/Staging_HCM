"""Location Detail, Location Wise Activity and Machine Logs: raw device punches, and the attendance-day fallback before they are stored."""

from datetime import date, datetime

from sqlalchemy import func, select

from app.models import AttendanceDay, DevicePunch, ListRecord
from app.services import device_sync, punches as punches_service

DAY = {"from_date": "2026-03-02", "to_date": "2026-03-02"}


def get(client, headers, report_id, **params):
    return client.get(f"/api/v1/reports/{report_id}", params=params, headers=headers)


def feed(db, people):
    people["staff"].punch = "777"
    people["other"].punch = "888"
    db.commit()
    punches_service.ingest(db, [("777", datetime(2026, 3, 2, 9, 1, 5)), ("777", datetime(2026, 3, 2, 18, 3, 9)), ("888", datetime(2026, 3, 2, 9, 30, 0)), ("999", datetime(2026, 3, 2, 9, 0, 0))],
                           "Biometric device", "NTP ZEN")
    punches_service.ingest(db, [("777", datetime(2026, 3, 2, 13, 0, 0))], "Biometric device", "Gate 2")
    db.commit()


def test_ingest_keeps_every_raw_punch_once_with_its_device(db, people):
    feed(db, people)
    again = punches_service.ingest(db, [("777", datetime(2026, 3, 2, 9, 1, 5)), ("777", datetime(2026, 3, 2, 18, 3, 9))], "Biometric device", "NTP ZEN")
    db.commit()
    assert again["raw_punches_saved"] == 0
    assert db.scalar(select(func.count()).select_from(DevicePunch)) == 5
    unknown = db.scalar(select(DevicePunch).where(DevicePunch.punch_code == "999"))
    assert unknown.employee_id is None and unknown.device == "NTP ZEN"
    assert db.scalar(select(DevicePunch).where(DevicePunch.punch_code == "888")).employee_id == people["other"].id
    # the same punch reported by another device is a different record
    punches_service.ingest(db, [("777", datetime(2026, 3, 2, 9, 1, 5))], "Biometric device", "Gate 2")
    db.commit()
    assert db.scalar(select(func.count()).select_from(DevicePunch)) == 6
    day = db.scalar(select(AttendanceDay).where(AttendanceDay.employee_id == people["staff"].id, AttendanceDay.day == date(2026, 3, 2)))
    assert (day.time_in, day.time_out) == ("09:01", "18:03")


def test_a_device_read_passes_the_device_name(db, people):
    seen = []

    def save(_db, punches, by, device):
        seen.append(device)
        return {"days_saved": 0}

    named = ListRecord(screen="org-biometric-device", cells=["10.0.0.5", "4370", "ZKTeco", "HO", "", "", "NTP ZEN", ""], status="Active")
    bare = ListRecord(screen="org-biometric-device", cells=["10.0.0.6", "4370", "ZKTeco", "HO", "", "", "", ""], status="Active")
    punches = [("777", datetime(2026, 3, 2, 9, 0))]
    device_sync.sync_row(db, named, save, "x", punches)
    device_sync.sync_row(db, bare, save, "x", punches)
    assert seen == ["NTP ZEN", "10.0.0.6"]


def test_machine_logs_list_each_punch_with_its_machine(client, auth, db, people):
    feed(db, people)
    body = get(client, auth("hr_admin"), "machineLogReport", **DAY).json()
    assert body["supported"] and body["columns"] == ["S#", "Employee Code", "Employee Name", "Punch Code", "Date", "Time", "Machine", "Is Deleted"]
    assert body["rows"] == [
        ["1", "E-1", "Test Employee", "777", "02-Mar-2026", "09:01:05", "NTP ZEN", "No"], ["2", "E-1", "Test Employee", "777", "02-Mar-2026", "13:00:00", "Gate 2", "No"],
        ["3", "E-1", "Test Employee", "777", "02-Mar-2026", "18:03:09", "NTP ZEN", "No"], ["4", "E-2", "Other Employee", "888", "02-Mar-2026", "09:30:00", "NTP ZEN", "No"],
    ]
    assert "raw device punches" in body["note"]
    assert get(client, auth("employee"), "machineLogReport", **DAY).status_code == 403
    assert get(client, auth("hr_admin"), "machineLogReport", code="E-2", **DAY).json()["rows"][0][1] == "E-2"
    assert get(client, auth("hr_admin"), "machineLogReport", from_date="2026-03-03", to_date="2026-03-03").json()["rows"] == []


def test_location_detail_summarises_or_pairs_the_punches(client, auth, db, people):
    feed(db, people)
    hr = auth("hr_admin")
    body = get(client, hr, "locationDetail", date="2026-03-02", code="E-1").json()
    assert body["columns"] == ["S#", "Employee", "Details", "Date", "Location", "In Time", "Out Time"]
    assert [(row[1], row[3], row[4], row[5], row[6]) for row in body["rows"]] == [("E-1 - Test Employee", "02-Mar-2026", "NTP ZEN", "09:01:05", "18:03:09"), ("E-1 - Test Employee", "02-Mar-2026", "Gate 2", "13:00:00", "--")]
    assert body["rows"][0][2].startswith("Station : --") and "Designation :" in body["rows"][0][2]
    detailed = get(client, hr, "locationDetail", date="2026-03-02", code="E-2", t_show_summarize_view="OFF").json()
    assert [(row[5], row[6]) for row in detailed["rows"]] == [("09:30:00", "--")]
    people["staff"].station = "HO"
    people["other"].station = "Plant"
    db.commit()
    grouped = get(client, hr, "locationDetail", date="2026-03-02", t_grouping_station_wise="ON").json()
    assert grouped["headers"] == {"0": "Station : HO", "2": "Station : Plant"}


def test_location_wise_activity_groups_by_device_and_date(client, auth, db, people):
    feed(db, people)
    body = get(client, auth("hr_admin"), "locationWiseActivityReport", **DAY).json()
    assert body["headers"] == {"0": "Location : Gate 2 | Employees : 1 | Punches : 1", "1": "Location : NTP ZEN | Employees : 2 | Punches : 3"}
    assert [(row[1], row[2], row[5], row[6], row[7]) for row in body["rows"]] == [("02-Mar-2026", "E-1", "13:00:00", "--", "1"), ("02-Mar-2026", "E-1", "09:01:05", "18:03:09", "2"), ("02-Mar-2026", "E-2", "09:30:00", "--", "1")]
    assert [row[2:4] for row in body["rows"]] == [["E-1", "Test Employee"], ["E-1", "Test Employee"], ["E-2", "Other Employee"]]


def test_without_raw_punches_the_reports_fall_back_to_attendance_days(client, auth, db, people):
    hr = auth("hr_admin")
    people["staff"].punch = "777"
    db.add(AttendanceDay(employee_id=people["staff"].id, day=date(2026, 3, 2), date_in=date(2026, 3, 2), time_in="09:02", date_out=date(2026, 3, 2), time_out="18:05", source="device"))
    db.add(AttendanceDay(employee_id=people["other"].id, day=date(2026, 3, 2), date_in=date(2026, 3, 2), time_in="10:00", date_out=date(2026, 3, 2), time_out="17:00", source="amend"))
    db.commit()
    logs = get(client, hr, "machineLogReport", **DAY).json()
    assert [(row[1], row[4], row[5], row[6]) for row in logs["rows"]] == [("E-1", "02-Mar-2026", "09:02", "Not recorded"), ("E-1", "02-Mar-2026", "18:05", "Not recorded")]
    assert "attendance_days" in logs["note"] and "No raw device punches" in logs["note"]
    detail = get(client, hr, "locationDetail", date="2026-03-02").json()
    assert [(row[4], row[5], row[6]) for row in detail["rows"]] == [("Not recorded", "09:02", "18:05")]
    activity = get(client, hr, "locationWiseActivityReport", **DAY).json()
    assert activity["headers"]["0"].startswith("Location : Not recorded") and activity["rows"][0][5:8] == ["09:02", "18:05", "2"]
    # once raw punches exist for that employee and day they replace the stored first and last punch
    punches_service.ingest(db, [("777", datetime(2026, 3, 2, 9, 2, 30)), ("777", datetime(2026, 3, 2, 18, 5, 40))], "Biometric device", "NTP ZEN")
    db.commit()
    after = get(client, hr, "machineLogReport", **DAY).json()
    assert [(row[5], row[6]) for row in after["rows"]] == [("09:02:30", "NTP ZEN"), ("18:05:40", "NTP ZEN")]


def test_till_yesterday_leaves_out_todays_punches(client, auth, db, people):
    people["staff"].punch = "777"
    db.commit()
    today = datetime.now().replace(microsecond=0)
    punches_service.ingest(db, [("777", today)], "Biometric device", "NTP ZEN")
    db.commit()
    window = {"from_date": today.strftime("%Y-%m-%d"), "to_date": today.strftime("%Y-%m-%d")}
    assert len(get(client, auth("hr_admin"), "machineLogReport", **window).json()["rows"]) == 1
    assert get(client, auth("hr_admin"), "machineLogReport", duration="Till Yesterday", **window).json()["rows"] == []


def test_the_duration_filter_cuts_the_range_at_yesterday_and_in_active_employees_lists_the_leavers(client, auth, db, people):
    from app.services.reports import Ctx

    asked = {"from_date": "2026-03-01", "to_date": "2026-03-10", "duration": "Till Yesterday"}
    ctx = Ctx(db=db, employees=[], p=asked, today=date(2026, 3, 5))
    assert ctx.period() == (date(2026, 3, 1), date(2026, 3, 4))  # every report that reads the range stops at yesterday
    assert Ctx(db=db, employees=[], p={**asked, "duration": "Today"}, today=date(2026, 3, 5)).period() == (date(2026, 3, 1), date(2026, 3, 10))
    assert Ctx(db=db, employees=[], p=asked, today=date(2026, 3, 20)).period() == (date(2026, 3, 1), date(2026, 3, 10))  # a range already over is left alone
    assert Ctx(db=db, employees=[], p=asked, today=date(2026, 3, 1)).period() == (date(2026, 3, 1), date(2026, 2, 28))  # starts today: nothing before yesterday

    hr = auth("hr_admin")
    people["other"].account_status = "Inactive"
    db.commit()
    everyone = get(client, hr, "attendanceRegister", from_date="2026-03-02", to_date="2026-03-02").json()["employees"]
    left = get(client, hr, "attendanceRegister", from_date="2026-03-02", to_date="2026-03-02", in_active_employees="inactive employees").json()["employees"]
    assert left == 1 and everyone >= 1  # only the inactive person


def test_the_in_active_employees_default_does_not_hide_everybody(client, auth, db, people):
    """The report forms send the In-Active Employees default "(blank) / --ALL--" as a value; it is not an employee name and must not filter anyone out."""
    plain = get(client, auth("hr_admin"), "attendancesummary", from_date="2026-03-02", to_date="2026-03-02")
    assert plain.status_code == 200 and plain.json()["employees"] > 0
    sent = get(client, auth("hr_admin"), "attendancesummary", from_date="2026-03-02", to_date="2026-03-02", inactive_employees="(blank) / --ALL--", in_active_employees="(blank) / --ALL--")
    assert sent.status_code == 200 and sent.json()["employees"] == plain.json()["employees"]


def test_attendance_summary_takes_an_employee_code(client, auth, db, people):
    """The Employee Code box of the Attendance Summary form sends `code`: only the employees whose code holds what was typed."""
    hr = auth("hr_admin")
    everyone = get(client, hr, "attendancesummary", **DAY).json()
    one = get(client, hr, "attendancesummary", **DAY, code="E-2").json()
    assert everyone["employees"] == 2 and one["employees"] == 1
    assert [row[1] for row in one["rows"]] == ["E-2"]
    assert get(client, hr, "attendancesummary", **DAY, code="nobody").json()["employees"] == 0


def test_inactive_employees_lists_somebody_whose_final_settlement_is_still_open(client, auth, db, people):
    """An exit makes the person Inactive at once and keeps them out of the employee lists until the settlement; a report asked for the inactive employees still shows them."""
    from app.services import separation

    hr = auth("hr_admin")
    people["other"].account_status = "Inactive"
    db.add(ListRecord(screen=separation.EXIT, cells=[{"employeeId": people["other"].id, "status": "Approved"}], status="Approved", created_by="HR"))
    db.commit()
    assert people["other"].id in separation.open_exit_ids(db)
    assert get(client, hr, "attendancesummary", **DAY, code="E-2").json()["employees"] == 0  # not among the active employees
    left = get(client, hr, "attendancesummary", **DAY, code="E-2", in_active_employees="inactive employees", inactive_employees="inactive employees").json()
    assert left["employees"] == 1 and [row[1] for row in left["rows"]] == ["E-2"]


def test_every_list_asked_for_inactive_people_holds_the_open_exits_but_the_monthly_payroll_never_does(db, people):
    from app.api.v1.endpoints.attendance import OrgFilter
    from app.api.v1.endpoints.payroll import PreviewIn, _run_list
    from app.services import separation

    people["other"].account_status = "Inactive"
    db.add(ListRecord(screen=separation.EXIT, cells=[{"employeeId": people["other"].id, "status": "Approved"}], status="Approved", created_by="HR"))
    db.commit()
    assert [e.code for e in OrgFilter().employees(db)] == ["E-1"]  # the active employees
    assert sorted(e.code for e in OrgFilter(inactive=True).employees(db)) == ["E-1", "E-2"]  # In-Active Employees = Yes on the attendance screens
    assert [e.code for e in _run_list(PreviewIn(year=2026, month=3), OrgFilter(inactive=True), db)] == ["E-1"]
    assert [e.code for e in _run_list(PreviewIn(year=2026, month=3, move_to_fnf="Yes"), OrgFilter(), db)] == ["E-2"]


def test_till_yesterday_from_today_says_why_it_is_empty(client, auth, db, people):
    today = date.today().isoformat()
    body = get(client, auth("hr_admin"), "attendancedetail", from_date=today, to_date=today, duration="Till Yesterday").json()
    assert body["rows"] == [] and "Till Yesterday" in body["note"]


def test_attendance_detail_for_inactive_people_stops_at_their_leaving_date(client, auth, db, people):
    """An inactive person is listed only from the joining date to the leaving date, not for every day of the range."""
    other = people["other"]
    other.account_status, other.joining_date = "Inactive", "2026-03-01"
    other.profile = {**(other.profile or {}), "LeavingDate": "2026-03-03"}
    db.commit()
    body = get(client, auth("hr_admin"), "attendancedetail", from_date="2026-03-01", to_date="2026-03-10", in_active_employees="inactive employees")
    assert body.status_code == 200
    days = [row[18] for row in body.json()["rows"] if row[3] == other.name]
    assert len(days) == 3


def test_a_filter_with_several_values_picked_matches_any_of_them(db):
    """The filter drop-downs are multi-select: "Karachi|Lahore" lists the people of either, "--ALL--" and a blank stay everybody."""
    from app.api.v1.endpoints.attendance import OrgFilter
    from app.models import Employee

    db.add_all([Employee(code="901", name="Anna", city="Karachi", employee_group="A"), Employee(code="902", name="Bilal", city="Lahore", employee_group="B"),
                Employee(code="903", name="Chand", city="Multan", employee_group="A")])
    db.commit()
    names = lambda **filters: [e.name for e in OrgFilter(**filters).employees(db)]  # noqa: E731
    assert names(city="Karachi|Lahore") == ["Anna", "Bilal"]
    assert names(city="Karachi|Lahore", employee_group="A") == ["Anna"]
    assert names(employee="Anna|Chand") == ["Anna", "Chand"]
    assert names(city="--ALL--") == names() == ["Anna", "Bilal", "Chand"]
    assert OrgFilter(employee_group="A|B").single("employee_group") == "" and OrgFilter(employee_group="A").single("employee_group") == "A"
