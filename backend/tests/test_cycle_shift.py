"""A shift change applies to the whole 26th-to-25th attendance month (owner, 17 Nov 2026, decision 95).

When an employee is moved to another schedule part-way through the November cycle (26 Oct - 25 Nov), the days from 26 Oct are planned on the new
shift too and their stored status and flags are recomputed; days of the October cycle (to 25 Oct) keep the old shift. Night shifts keep their
next-day sign-out (rule 7)."""

from datetime import date, datetime

from sqlalchemy import select

from app.models import AttendanceDay, ListRecord, SettingValue
from app.services import attendance as att
from app.services import punches as punches_service

DAYS = "/api/v1/attendance/days"


def add_shift(db, name, start, end):
    db.add(ListRecord(screen="catalog-shift", cells=[name, name, start, end, "", "", "No", "Yes" if end <= start else "No", "No", "", "", "", ""], status="Active"))


def weekdays(year, month, last, shift):
    return {str(d): ("OFF" if date(year, month, d).weekday() >= 5 else shift) for d in range(1, last + 1)}


def put_on(client, hr, people, name, year, month, days):
    created = client.post("/api/v1/schedules", json={"name": name, "year": year, "month": month, "days": days}, headers=hr)
    assert created.status_code == 201, created.text
    assigned = client.put(f"/api/v1/schedules/{created.json()['id']}/employees", json={"employee_ids": [people["staff"].id]}, headers=hr)
    assert assigned.status_code == 200, assigned.text
    return created.json()["id"]


def stored(db, people):
    db.expire_all()
    rows = db.scalars(select(AttendanceDay).where(AttendanceDay.employee_id == people["staff"].id))
    return {row.day: row for row in rows}


def listed(client, hr, day):
    return client.get(DAYS, params={"from_date": str(day), "to_date": str(day), "code": "E-1"}, headers=hr).json()["items"][0]


def test_a_shift_changed_mid_month_applies_from_the_26th_and_the_days_are_recomputed(client, auth, db, people):
    hr = auth("hr_admin")
    db.add(SettingValue(screen="payroll-setup:Apex Solutions", field="monthStartDay", value="26"))
    add_shift(db, "Day", "09:00", "18:00")
    add_shift(db, "Late Day", "11:00", "20:00")
    db.commit()
    put_on(client, hr, people, "Office", 2026, 10, weekdays(2026, 10, 31, "Day"))
    put_on(client, hr, people, "Office", 2026, 11, weekdays(2026, 11, 30, "Day"))
    # In at 10:45 and out at 20:05: Late on the 09:00 shift, on time on the 11:00 one. 23 Oct is in the October cycle, 27 Oct and 3 Nov in November's.
    rows = [{"employee_id": people["staff"].id, "day": str(day), "time_in": "10:45", "time_out": "20:05"} for day in (date(2026, 10, 23), date(2026, 10, 27), date(2026, 11, 3))]
    assert client.put(DAYS, json={"rows": rows}, headers=hr).status_code == 200
    before = stored(db, people)
    assert all(before[day].flags == ["Late"] for day in before)

    # HR moves the person to the 11:00 shift for November, part-way through the month.
    put_on(client, hr, people, "Late Office", 2026, 11, weekdays(2026, 11, 30, "Late Day"))

    after = stored(db, people)
    for day in (date(2026, 10, 27), date(2026, 11, 3)):  # the whole November cycle, also the October days of it, is on the new shift and recomputed
        assert (after[day].status, after[day].flags) == ("Present", []), day
        assert listed(client, hr, day)["schedule_in"] == "11:00"
        assert (after[day].time_in, after[day].time_out, after[day].source) == ("10:45", "20:05", "amend")  # corrected punches are kept as they are
    assert after[date(2026, 10, 23)].flags == ["Late"] and listed(client, hr, date(2026, 10, 23))["schedule_in"] == "09:00"  # the October cycle keeps the old shift
    assert listed(client, hr, date(2026, 10, 25))["shift"] == "OFF" and listed(client, hr, date(2026, 10, 31))["shift"] == "OFF"  # weekends stay off by weekday
    assert listed(client, hr, date(2026, 10, 26))["shift"] == "Late Day"
    november = att.close_summary(db, [people["staff"]], 2026, 11, date(2026, 11, 4))[0]
    assert november.flags.get("Late", 0) == 0


def test_a_day_override_still_wins_and_without_a_next_month_schedule_the_day_keeps_its_own(client, auth, db, people):
    hr = auth("hr_admin")
    db.add(SettingValue(screen="payroll-setup:Apex Solutions", field="monthStartDay", value="26"))
    add_shift(db, "Day", "09:00", "18:00")
    add_shift(db, "Late Day", "11:00", "20:00")
    db.commit()
    put_on(client, hr, people, "Office", 2026, 11, weekdays(2026, 11, 30, "Day"))
    put_on(client, hr, people, "Late Office", 2026, 12, weekdays(2026, 12, 31, "Late Day"))
    assert client.put("/api/v1/attendance/shifts", json={"rows": [{"employee_id": people["staff"].id, "day": "2026-11-27", "shift": "Day"}]}, headers=hr).status_code == 200
    plans = att.plan(db, [people["staff"].id], date(2026, 11, 26), date(2026, 11, 30))
    sid = people["staff"].id
    assert plans[(sid, date(2026, 11, 26))].shift == "Late Day"  # December's shift from 26 Nov
    assert plans[(sid, date(2026, 11, 27))].shift == "Day" and plans[(sid, date(2026, 11, 27))].overridden  # the day's own override wins
    # No October schedule here: 26-31 Oct follow November. With no schedule in the next month a day keeps its own month's plan.
    assert att.plan(db, [sid], date(2026, 10, 30), date(2026, 10, 30))[(sid, date(2026, 10, 30))].shift == "Day"
    assert att.plan(db, [people["other"].id], date(2026, 11, 26), date(2026, 11, 26))[(people["other"].id, date(2026, 11, 26))].shift is None


def test_cycles_before_the_rule_and_calendar_month_cycles_are_unchanged(client, auth, db, people):
    hr = auth("hr_admin")
    add_shift(db, "Day", "09:00", "18:00")
    add_shift(db, "Late Day", "11:00", "20:00")
    db.commit()
    put_on(client, hr, people, "Office", 2026, 9, weekdays(2026, 9, 30, "Day"))
    put_on(client, hr, people, "Late Office", 2026, 10, weekdays(2026, 10, 31, "Late Day"))
    put_on(client, hr, people, "Office", 2026, 11, weekdays(2026, 11, 30, "Day"))
    sid = people["staff"].id
    # Month Start Day 1 (the default): every day follows its own calendar month.
    assert att.plan(db, [sid], date(2026, 10, 27), date(2026, 10, 27))[(sid, date(2026, 10, 27))].shift == "Late Day"
    db.add(SettingValue(screen="payroll-setup:Apex Solutions", field="monthStartDay", value="26"))
    db.commit()
    # 28 Sep is in the October cycle, which was closed and paid before the rule: it keeps September's shift.
    assert att.plan(db, [sid], date(2026, 9, 28), date(2026, 9, 28))[(sid, date(2026, 9, 28))].shift == "Day"
    assert att.plan(db, [sid], date(2026, 10, 27), date(2026, 10, 27))[(sid, date(2026, 10, 27))].shift == "Day"
    assert att.schedule_reach(db, 2026, 11) == (date(2026, 10, 26), date(2026, 11, 30))
    assert att.schedule_reach(db, 2026, 10) == (date(2026, 10, 1), date(2026, 10, 31))


def test_a_night_shift_changed_mid_month_regroups_the_october_days_with_a_next_day_sign_out(client, auth, db, people):
    hr = auth("hr_admin")
    db.add(SettingValue(screen="payroll-setup:Apex Solutions", field="monthStartDay", value="26"))
    add_shift(db, "Night 9", "21:00", "06:00")
    add_shift(db, "Night 10", "22:00", "07:00")
    people["staff"].punch = "777"
    db.commit()
    put_on(client, hr, people, "Nights", 2026, 10, weekdays(2026, 10, 31, "Night 9"))
    put_on(client, hr, people, "Nights", 2026, 11, weekdays(2026, 11, 30, "Night 9"))

    def read_device():
        stamps = [("777", datetime(2026, 10, 29, 21, 50), "in"), ("777", datetime(2026, 10, 30, 7, 10), "out"),  # Thursday night, November cycle
                  ("777", datetime(2026, 10, 22, 21, 50), "in"), ("777", datetime(2026, 10, 23, 7, 10), "out")]  # Thursday night, October cycle
        result = punches_service.ingest(db, stamps, "Biometric device")
        att.refresh_status(db, result["ids"], result["from"], result["to"])
        db.commit()

    read_device()
    thursday, earlier = date(2026, 10, 29), date(2026, 10, 22)
    assert stored(db, people)[thursday].flags == ["Late"]  # 21:50 on a 21:00 shift

    put_on(client, hr, people, "Late Nights", 2026, 11, weekdays(2026, 11, 30, "Night 10"))
    read_device()  # the device reader groups the punches again on its next round

    days = stored(db, people)
    row = days[thursday]
    assert (row.date_in, row.time_in, row.date_out, row.time_out) == (thursday, "21:50", date(2026, 10, 30), "07:10")  # rule 7: the sign-out is the next day
    assert (row.status, row.flags) == ("Present", [])  # on time for 22:00, out after 07:00
    assert date(2026, 10, 30) not in days and date(2026, 10, 31) not in days  # the morning punch is not a day of its own; Saturday stays off
    assert days[earlier].flags == ["Late"]  # the October cycle keeps the 21:00 shift
