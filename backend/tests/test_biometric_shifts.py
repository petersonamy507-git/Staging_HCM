"""Biometric punches assigned to the employee's own scheduled shift: day, evening and night shifts, shifts that cross midnight, consecutive shifts,
missing punches, duplicate taps, and days the person corrected by hand."""

from datetime import datetime

from sqlalchemy import select

from app.models import AttendanceDay, ListRecord
from app.services import punches as punches_service
from tests.test_attendance import schedule


def shift(db, name, start, end):
    db.add(ListRecord(screen="catalog-shift", cells=[name, name, start, end, "", "", "No", "Yes" if end <= start else "No", "No", "", "", "", ""], status="Active"))
    db.commit()


def at(day: int, clock: str, month: int = 3) -> datetime:
    return datetime.strptime(f"2026-{month:02d}-{day:02d} {clock}", "%Y-%m-%d %H:%M" if len(clock) == 5 else "%Y-%m-%d %H:%M:%S")


def read(db, people):
    db.expire_all()
    rows = db.scalars(select(AttendanceDay).where(AttendanceDay.employee_id == people["staff"].id).order_by(AttendanceDay.day)).all()
    return {row.day.day: (row.date_in.day if row.date_in else None, row.time_in, row.date_out.day if row.date_out else None, row.time_out) for row in rows}


def run(db, stamps, code="777"):
    result = punches_service.ingest(db, [(code, stamp) for stamp in stamps], "Biometric device")
    db.commit()
    return result


def setup(client, auth, db, people, days, shifts):
    people["staff"].punch = "777"
    db.commit()
    for name, start, end in shifts:
        shift(db, name, start, end)
    schedule(client, auth("hr_admin"), people, days)


def test_the_first_and_last_valid_punch_are_the_day_and_the_rest_are_ignored(client, auth, db, people):
    setup(client, auth, db, people, {"2": "Day"}, [("Day", "09:00", "18:00")])
    run(db, [at(2, "18:07:30"), at(2, "09:01:02"), at(2, "09:01:02"), at(2, "12:30"), at(2, "12:31"), at(2, "15:00"), at(2, "09:01:40")])
    assert read(db, people) == {2: (2, "09:01", 2, "18:07")}


def test_a_single_punch_is_judged_by_which_end_of_its_shift_it_is_near(client, auth, db, people):
    setup(client, auth, db, people, {"2": "Day", "3": "Day", "4": "Night", "5": "Night"}, [("Day", "09:00", "18:00"), ("Night", "21:00", "06:00")])
    run(db, [at(2, "09:05")])            # only the arrival
    run(db, [at(3, "18:10")])            # only the departure: it is not a sign-in
    run(db, [at(4, "21:02")])            # night shift, only the arrival
    run(db, [at(6, "06:20")])            # the morning after the night shift of the 5th, only the departure
    assert read(db, people) == {2: (2, "09:05", None, ""), 3: (None, "", 3, "18:10"), 4: (4, "21:02", None, ""), 5: (None, "", 6, "06:20")}


def test_a_double_tap_is_one_punch_not_a_shift_of_a_few_minutes(client, auth, db, people):
    setup(client, auth, db, people, {"2": "Day"}, [("Day", "09:00", "18:00")])
    run(db, [at(2, "09:00:10"), at(2, "09:02:40")])
    assert read(db, people) == {2: (2, "09:00", None, "")}
    run(db, [at(2, "17:58")])  # the real departure arrives later
    assert read(db, people) == {2: (2, "09:00", 2, "17:58")}


def test_every_shift_type_gets_its_own_punches(client, auth, db, people):
    shifts = [("Early", "06:00", "14:00"), ("Day", "09:00", "18:00"), ("Evening", "15:00", "00:01"), ("Night", "21:00", "06:00"), ("Short", "20:00", "01:00")]
    setup(client, auth, db, people, {"2": "Early", "3": "Day", "4": "Evening", "5": "Night", "6": "Short"}, shifts)
    run(db, [at(2, "05:52"), at(2, "14:09"), at(3, "08:58"), at(3, "18:20"), at(4, "14:55"), at(5, "00:04"), at(5, "20:50"), at(6, "06:03"), at(6, "19:58"), at(7, "01:07")])
    assert read(db, people) == {
        2: (2, "05:52", 2, "14:09"), 3: (3, "08:58", 3, "18:20"), 4: (4, "14:55", 5, "00:04"), 5: (5, "20:50", 6, "06:03"), 6: (6, "19:58", 7, "01:07"),
    }


def test_consecutive_shifts_with_a_short_gap_do_not_steal_each_others_punches(client, auth, db, people):
    # a night shift ends at 07:00 and the next day's shift starts at 08:00: one hour apart
    setup(client, auth, db, people, {"2": "Night", "3": "Day"}, [("Night", "22:00", "07:00"), ("Day", "08:00", "17:00")])
    run(db, [at(2, "21:50"), at(3, "07:10"), at(3, "07:55"), at(3, "17:05")])
    assert read(db, people) == {2: (2, "21:50", 3, "07:10"), 3: (3, "07:55", 3, "17:05")}
    run(db, [at(2, "21:50"), at(3, "07:10"), at(3, "07:55"), at(3, "17:05")])  # reading again changes nothing
    assert read(db, people) == {2: (2, "21:50", 3, "07:10"), 3: (3, "07:55", 3, "17:05")}


def test_a_shift_that_starts_at_midnight_owns_the_punches_before_it(client, auth, db, people):
    setup(client, auth, db, people, {"2": "Midnight", "3": "Midnight"}, [("Midnight", "00:00", "08:00")])
    run(db, [at(1, "23:52"), at(2, "08:05"), at(2, "23:58"), at(3, "08:02")])
    assert read(db, people) == {2: (1, "23:52", 2, "08:05"), 3: (2, "23:58", 3, "08:02")}


def test_days_without_a_shift_use_the_calendar_day_and_hand_corrections_stay(client, auth, db, people):
    setup(client, auth, db, people, {"2": "Day", "4": "Day"}, [("Day", "09:00", "18:00")])
    run(db, [at(3, "10:00"), at(3, "16:00")])  # the 3rd has no shift
    assert read(db, people) == {3: (3, "10:00", 3, "16:00")}
    from app.models import AttendanceDay as Day

    db.add(Day(employee_id=people["staff"].id, day=at(4, "00:00").date(), date_in=at(4, "00:00").date(), time_in="10:15", date_out=at(4, "00:00").date(), time_out="17:30", source="amend", modified_by="HR"))
    db.commit()
    out = run(db, [at(4, "09:00"), at(4, "18:00")])
    assert out["kept_manual_days"] == 1 and read(db, people)[4] == (4, "10:15", 4, "17:30")


def marked(db, stamps, code="777"):
    result = punches_service.ingest(db, [(code, stamp, state) for stamp, state in stamps], "Biometric device")
    db.commit()
    return result


def test_the_sign_out_is_only_a_check_out_punch_of_the_device(client, auth, db, people):
    setup(client, auth, db, people, {"2": "Night", "3": "Day"}, [("Night", "21:00", "06:00"), ("Day", "09:00", "18:00")])
    # a night shift whose last punch is a second Check-In 85 minutes later: no sign-out, the day is Missing Attendance
    marked(db, [(at(2, "21:29"), "in"), (at(2, "22:54"), "in")])
    # a day shift with a real Check-Out
    marked(db, [(at(3, "09:02"), "in"), (at(3, "12:30"), "in"), (at(3, "18:10"), "out")])
    assert read(db, people) == {2: (2, "21:29", None, ""), 3: (3, "09:02", 3, "18:10")}


def test_a_check_out_arriving_later_completes_the_day_and_old_reads_learn_their_state(client, auth, db, people):
    setup(client, auth, db, people, {"2": "Day"}, [("Day", "09:00", "18:00")])
    run(db, [at(2, "09:01"), at(2, "17:59")])  # an older read that carried no states: first and last punch
    assert read(db, people) == {2: (2, "09:01", 2, "17:59")}
    marked(db, [(at(2, "09:01"), "in"), (at(2, "17:59"), "in")])  # the device now says the last one was a Check-In
    assert read(db, people) == {2: (2, "09:01", None, "")}
    marked(db, [(at(2, "09:01"), "in"), (at(2, "17:59"), "in"), (at(2, "18:20"), "out")])
    assert read(db, people) == {2: (2, "09:01", 2, "18:20")}
    marked(db, [(at(2, "09:01"), "in"), (at(2, "17:59"), "in"), (at(2, "18:20"), "out")])  # reading again changes nothing
    assert read(db, people) == {2: (2, "09:01", 2, "18:20")}


def test_a_day_with_no_check_out_is_missing_attendance(client, auth, db, people):
    from app.services import attendance as att

    setup(client, auth, db, people, {"2": "Night"}, [("Night", "21:00", "06:00")])
    result = marked(db, [(at(2, "21:29"), "in"), (at(2, "22:54"), "in")])
    att.refresh_status(db, result["ids"], at(2, "00:00").date(), at(3, "00:00").date())
    db.commit()
    db.expire_all()
    row = db.scalar(select(AttendanceDay).where(AttendanceDay.employee_id == people["staff"].id, AttendanceDay.day == at(2, "00:00").date()))
    assert row.time_out == "" and row.status == "Missing Attendance"


def test_a_read_of_one_device_does_not_damage_days_other_devices_made(client, auth, db, people):
    setup(client, auth, db, people, {"2": "Night", "3": "Night", "5": "Night", "6": "Night"}, [("Night", "21:00", "06:00")])
    punches_service.ingest(db, [("777", at(2, "21:23"), "in"), ("777", at(3, "09:29"), "out"), ("777", at(3, "21:27"), "in"), ("777", at(4, "07:04"), "out")], "Biometric device", "Device A")
    db.commit()
    assert read(db, people) == {2: (2, "21:23", 3, "09:29"), 3: (3, "21:27", 4, "07:04")}
    # device B reports only a later punch: the 3rd's morning Check-Out lies inside its read window but the evening before it does not
    punches_service.ingest(db, [("777", at(6, "08:00"), "out")], "Biometric device", "Device B")
    punches_service.ingest(db, [("777", at(3, "09:29"), "out")], "Biometric device", "Device B")  # a lone Check-Out that another device also holds
    db.commit()
    assert read(db, people)== {2: (2, "21:23", 3, "09:29"), 3: (3, "21:27", 4, "07:04"), 5: (None, "", 6, "08:00")}


def test_a_late_check_out_on_the_day_off_after_a_night_shift_is_that_shifts_out(client, auth, db, people):
    setup(client, auth, db, people, {"6": "Night"}, [("Night", "21:00", "06:00")])  # the 7th (a Saturday) has no shift
    # past the usual five hours after the shift's end, with no Check-In on the day off before it: the 7th gets no row and stays a weekend
    marked(db, [(at(6, "21:26"), "in"), (at(7, "10:55"), "in"), (at(7, "11:36"), "out")])
    assert read(db, people) == {6: (6, "21:26", 7, "11:36")}
    marked(db, [(at(6, "21:26"), "in"), (at(7, "10:55"), "in"), (at(7, "11:36"), "out")])  # reading again changes nothing
    assert read(db, people) == {6: (6, "21:26", 7, "11:36")}


def test_work_on_the_day_off_after_a_night_shift_stays_on_the_day_off(client, auth, db, people):
    setup(client, auth, db, people, {"6": "Night"}, [("Night", "21:00", "06:00")])
    marked(db, [(at(6, "21:00"), "in"), (at(7, "06:10"), "out"), (at(7, "12:00"), "in"), (at(7, "13:30"), "out")])  # a Check-In comes first: real work on the day off
    assert read(db, people) == {6: (6, "21:00", 7, "06:10"), 7: (7, "12:00", 7, "13:30")}


def test_a_check_out_long_after_the_night_shift_is_the_day_offs_own(client, auth, db, people):
    setup(client, auth, db, people, {"6": "Night"}, [("Night", "21:00", "06:00")])
    marked(db, [(at(6, "21:00"), "in"), (at(7, "06:10"), "out"), (at(7, "15:00"), "out")])  # nine hours after the shift ended
    assert read(db, people) == {6: (6, "21:00", 7, "06:10"), 7: (None, "", 7, "15:00")}


def test_a_late_check_out_does_not_make_a_day_off_row_when_the_night_was_amended(client, auth, db, people):
    setup(client, auth, db, people, {"6": "Night"}, [("Night", "21:00", "06:00")])
    marked(db, [(at(7, "11:36"), "out")])
    assert read(db, people) == {6: (None, "", 7, "11:36")}
    row = db.scalar(select(AttendanceDay).where(AttendanceDay.employee_id == people["staff"].id))
    row.date_in, row.time_in, row.time_out, row.source = at(6, "00:00").date(), "21:26", "10:41", "amend"
    db.commit()
    out = marked(db, [(at(7, "11:36"), "out")])
    assert out["kept_manual_days"] == 1 and read(db, people) == {6: (6, "21:26", 7, "10:41")}
