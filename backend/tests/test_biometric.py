"""Biometric device punches: the key, the push endpoint and the log upload."""

from app.models import ListRecord
from tests.test_attendance import add_shift, schedule

PUSH = "/api/v1/attendance/device-punches"


def key_of(client, headers):
    """A new device key: it is shown only when it is created or replaced."""
    return client.post("/api/v1/attendance/device-key/rotate", headers=headers).json()["key"]


def test_the_device_key_is_shown_once_and_only_its_hash_is_kept(client, auth, db, people):
    from app.models import SettingValue

    admin = auth("super_admin")
    assert client.get("/api/v1/attendance/device-key", headers=admin).json() == {"exists": False, "hint": "", "path": PUSH}
    first = key_of(client, admin)
    state = client.get("/api/v1/attendance/device-key", headers=admin).json()
    assert len(first) >= 24 and state == {"exists": True, "hint": first[-4:], "path": PUSH}  # a read never gives the key back
    stored = " ".join(row.value for row in db.query(SettingValue).filter(SettingValue.screen == "biometric"))
    assert first not in stored  # only the SHA-256 and the last four characters are in the database
    second = key_of(client, admin)
    body = {"punches": []}
    assert second != first and client.post(PUSH, json=body, headers={"X-Device-Key": first}).status_code == 401  # the replaced key is dead
    assert client.post(PUSH, json=body, headers={"X-Device-Key": second}).status_code == 200
    assert client.get("/api/v1/attendance/device-key", headers=auth("employee")).status_code == 403
    assert client.post("/api/v1/attendance/device-key/rotate", headers=auth("employee")).status_code == 403


def test_a_key_stored_in_plain_text_by_an_earlier_version_keeps_working_and_is_hashed(client, auth, db, people):
    from app.models import SettingValue

    db.add(SettingValue(screen="biometric", field="deviceKey", value="legacy-plain-device-key-0001"))
    db.commit()
    assert client.post(PUSH, json={"punches": []}, headers={"X-Device-Key": "legacy-plain-device-key-0001"}).status_code == 200
    db.expire_all()
    stored = {row.field: row.value for row in db.query(SettingValue).filter(SettingValue.screen == "biometric")}
    assert stored["deviceKey"] == "" and len(stored["deviceKeyHash"]) == 64 and stored["deviceKeyHint"] == "0001"
    assert client.post(PUSH, json={"punches": []}, headers={"X-Device-Key": "legacy-plain-device-key-0001"}).status_code == 200


def test_too_many_wrong_device_keys_from_one_address_are_refused_for_a_while(client, auth, people):
    from app.services import punches

    punches._wrong_keys.clear()
    key = key_of(client, auth("super_admin"))
    try:
        for _ in range(punches.WRONG_KEY_LIMIT):
            assert client.post(PUSH, json={"punches": []}, headers={"X-Device-Key": "guess"}).status_code == 401
        locked = client.post(PUSH, json={"punches": []}, headers={"X-Device-Key": key})
        assert locked.status_code == 429 and "Retry-After" in locked.headers  # even the right key waits: the address is guessing
    finally:
        punches._wrong_keys.clear()


def test_pushed_punches_become_the_days_sign_in_and_out(client, auth, db, people):
    hr = auth("hr_admin")
    people["staff"].punch = "777"
    db.commit()
    add_shift(db)
    schedule(client, hr, people, {"2": "Day"})
    key = key_of(client, auth("super_admin"))
    body = {"punches": [
        {"punch_code": "777", "timestamp": "2026-03-02 18:05:00"}, {"punch_code": "777", "timestamp": "2026-03-02 09:02:10"}, {"punch_code": "777", "timestamp": "2026-03-02 12:30:00"},
        {"punch_code": "999", "timestamp": "2026-03-02 09:00:00"}, {"punch_code": "777", "timestamp": "not a time"},
    ]}
    assert client.post(PUSH, json=body).status_code == 401
    assert client.post(PUSH, json=body, headers={"X-Device-Key": "wrong"}).status_code == 401
    out = client.post(PUSH, json=body, headers={"X-Device-Key": key}).json()
    assert out["days_saved"] == 1 and out["unknown_codes"] == ["999"] and out["ignored"] == 1
    day = client.get("/api/v1/attendance/days", params={"from_date": "2026-03-02", "to_date": "2026-03-02", "code": "E-1"}, headers=hr).json()["items"][0]
    assert (day["time_in"], day["time_out"], day["status"]) == ("09:02", "18:05", "Present")

    # a day somebody corrected by hand is left alone
    client.put("/api/v1/attendance/days", json={"rows": [{"employee_id": people["staff"].id, "day": "2026-03-02", "time_in": "10:00", "time_out": "17:00"}]}, headers=hr)
    again = client.post(PUSH, json=body, headers={"X-Device-Key": key}).json()
    assert again["days_saved"] == 0 and again["kept_manual_days"] == 1


def test_an_hr_upload_reads_zkteco_style_lines(client, auth, db, people):
    hr = auth("hr_admin")
    people["staff"].punch = "5"
    db.commit()
    log = "5\t2026-03-03 09:10:00\t0\t1\n5\t2026-03-03 17:55:00\t0\t1\nbad line\n6\t2026-03-03 09:00:00\t0\t1\n"
    out = client.post(f"{PUSH}/upload", files={"file": ("punches.dat", log.encode(), "text/plain")}, headers=hr).json()
    assert out["days_saved"] == 1 and out["unknown_codes"] == ["6"] and out["from"] == out["to"] == "2026-03-03"
    day = client.get("/api/v1/attendance/days", params={"from_date": "2026-03-03", "to_date": "2026-03-03", "code": "E-1"}, headers=hr).json()["items"][0]
    assert (day["time_in"], day["time_out"]) == ("09:10", "17:55")
    assert client.post(f"{PUSH}/upload", files={"file": ("x.dat", b"nothing useful", "text/plain")}, headers=hr).status_code == 422
    assert client.post(f"{PUSH}/upload", files={"file": ("x.dat", log.encode(), "text/plain")}, headers=auth("employee")).status_code == 403


def test_a_device_can_be_read_over_the_network(client, auth, db, people, monkeypatch):
    from datetime import datetime

    from app.models import ListRecord
    from app.services import zk_device

    hr = auth("hr_admin")
    people["staff"].punch = "777"
    db.commit()
    add_shift(db)
    schedule(client, hr, people, {"2": "Day"})
    row = client.post("/api/v1/records/org-biometric-device", json={"cells": ["10.100.3.20", "4370", "901", "NTP ZEN", "", ""]}, headers=hr).json()
    seen = {}

    def fake(host, port, password):
        seen.update(host=host, port=port)
        return [("777", datetime(2026, 3, 2, 9, 1)), ("777", datetime(2026, 3, 2, 18, 3)), ("777", datetime(2000, 2, 1, 1, 12))]

    monkeypatch.setattr(zk_device, "fetch_punches", fake)
    out = client.post("/api/v1/attendance/devices/sync", json={"record_id": row["id"]}, headers=hr)
    assert out.status_code == 200 and out.json()["punches_read"] == 3 and out.json()["ignored"] == 1 and out.json()["days_saved"] == 1 and seen == {"host": "10.100.3.20", "port": 4370}
    assert db.get(ListRecord, row["id"]).cells[5]  # Last Sync Date is filled
    seen_clock = {}
    monkeypatch.setattr(zk_device, "set_clock", lambda host, port, password: seen_clock.update(host=host) or datetime(2026, 10, 23, 9, 0))
    assert client.post("/api/v1/attendance/devices/set-time", json={"record_id": row["id"]}, headers=hr).json() == {"time": "2026-10-23 09:00:00"} and seen_clock == {"host": "10.100.3.20"}
    assert client.post("/api/v1/attendance/devices/sync", json={"record_id": row["id"]}, headers=auth("employee")).status_code == 403
    assert client.post("/api/v1/attendance/devices/sync", json={"record_id": 999999}, headers=hr).status_code == 404


def test_device_addresses_are_checked_and_a_public_fallback_is_tried_second():
    import pytest

    from app.models import ListRecord
    from app.services import device_sync, zk_device

    assert zk_device.check_address("10.100.3.20") == "10.100.3.20"
    assert zk_device.check_address("113.203.239.254") == "113.203.239.254"  # the address a site forwards to the device
    for bad in ("example.com", "", "0.0.0.0", "224.0.0.1", "10.100.1.255"):
        with pytest.raises(zk_device.DeviceError):
            zk_device.check_address(bad)
    row = ListRecord(screen="org-biometric-device", cells=["10.100.1.5", "4370", "ZKTeco", "", "1234", "", "INOVIOTECH - NASTP", "113.203.239.254:52561"], status="Active")
    assert device_sync.addresses_of(row) == [("10.100.1.5", 4370, "1234"), ("113.203.239.254", 52561, "1234")]
    tried = []

    def action(host, port, password):
        tried.append((host, port))
        if host.startswith("10."):
            raise zk_device.DeviceError("no answer")
        return "read"

    assert device_sync.with_each_address(row, action) == "read" and tried == [("10.100.1.5", 4370), ("113.203.239.254", 52561)]


def test_the_connection_of_each_device_is_reported(client, auth, people, monkeypatch):
    from app.services import zk_device

    hr = auth("hr_admin")
    up = client.post("/api/v1/records/org-biometric-device", json={"cells": ["10.100.1.5", "4370", "901", "NTP ZEN", "", "", "Up", "113.203.239.254:52561"]}, headers=hr).json()
    down = client.post("/api/v1/records/org-biometric-device", json={"cells": ["10.100.9.9", "4370", "901", "NTP ZEN", "", "", "Down", ""]}, headers=hr).json()

    def probe(host, port, password):
        if host == "10.100.9.9":
            raise zk_device.DeviceError("timed out")
        if host.startswith("10."):  # the network address is out of reach from here: the public address answers
            raise zk_device.DeviceError("no route")
        return {"serial": "A1B2", "device_time": "2026-10-26 09:00:00", "users": 12, "records": 340}

    monkeypatch.setattr(zk_device, "probe", probe)
    items = client.post("/api/v1/attendance/devices/status", json={}, headers=hr).json()["items"]
    assert items[str(up["id"])]["connected"] is True and items[str(up["id"])]["via"] == "113.203.239.254:52561" and items[str(up["id"])]["records"] == 340
    assert items[str(down["id"])]["connected"] is False and "timed out" in items[str(down["id"])]["message"]
    one = client.post("/api/v1/attendance/devices/status", json={"record_ids": [down["id"]]}, headers=hr).json()["items"]
    assert list(one) == [str(down["id"])]
    assert client.post("/api/v1/attendance/devices/status", json={}, headers=auth("employee")).status_code == 403


def test_a_device_read_keeps_what_an_earlier_read_saved(client, auth, db, people):
    from datetime import datetime

    from app.services import punches as punches_service

    people["staff"].punch = "777"
    db.commit()
    punches_service.ingest(db, [("777", datetime(2026, 3, 2, 9, 0)), ("777", datetime(2026, 3, 2, 12, 0))], "Biometric device")
    punches_service.ingest(db, [("777", datetime(2026, 3, 2, 18, 5))], "Biometric device")  # the device no longer reports the morning punches
    db.commit()
    day = client.get("/api/v1/attendance/days", params={"from_date": "2026-03-02", "to_date": "2026-03-02", "code": "E-1"}, headers=auth("hr_admin")).json()["items"][0]
    assert (day["time_in"], day["time_out"]) == ("09:00", "18:05")


def test_a_rehired_person_is_on_the_device_under_the_old_punch_code_and_the_active_record_owns_it(client, auth, db, people):
    from datetime import datetime

    from app.services import punches as punches_service

    people["other"].punch, people["other"].account_status = "777", "Inactive"  # the former record of the same person
    people["staff"].punch = "777"
    db.commit()
    punches_service.ingest(db, [("777", datetime(2026, 3, 2, 9, 0)), ("777", datetime(2026, 3, 2, 18, 5))], "Biometric device")
    db.commit()
    staff = client.get("/api/v1/attendance/days", params={"from_date": "2026-03-02", "to_date": "2026-03-02", "code": "E-1"}, headers=auth("hr_admin")).json()["items"]
    former = client.get("/api/v1/attendance/days", params={"from_date": "2026-03-02", "to_date": "2026-03-02", "code": "E-2"}, headers=auth("hr_admin")).json()["items"]
    assert (staff[0]["time_in"], staff[0]["time_out"]) == ("09:00", "18:05") and former == []


def test_a_night_shifts_punches_stay_on_the_day_it_started(client, auth, db, people):
    hr = auth("hr_admin")
    people["staff"].punch = "888"
    db.commit()
    db.add(ListRecord(screen="catalog-shift", cells=["Night", "Night", "21:00", "06:00", "", "", "No", "Yes", "No", "", "", "", ""], status="Active"))
    db.commit()
    schedule(client, hr, people, {"2": "Night", "3": "Night"})
    key = key_of(client, auth("super_admin"))
    stamps = ["2026-03-02 21:30:00", "2026-03-03 06:29:00", "2026-03-03 21:12:00", "2026-03-04 06:05:00"]
    body = {"punches": [{"punch_code": "888", "timestamp": stamp} for stamp in stamps]}
    out = client.post(PUSH, json=body, headers={"X-Device-Key": key}).json()
    assert out["days_saved"] == 2
    days = client.get("/api/v1/attendance/days", params={"from_date": "2026-03-02", "to_date": "2026-03-04", "code": "E-1"}, headers=hr).json()["items"]
    by_day = {row["day"]: row for row in days}
    assert (by_day["2026-03-02"]["time_in"], by_day["2026-03-02"]["date_out"], by_day["2026-03-02"]["time_out"]) == ("21:30", "2026-03-03", "06:29")
    assert (by_day["2026-03-03"]["time_in"], by_day["2026-03-03"]["date_out"], by_day["2026-03-03"]["time_out"]) == ("21:12", "2026-03-04", "06:05")
    # reading the same device again changes nothing
    assert client.post(PUSH, json=body, headers={"X-Device-Key": key}).json()["days_saved"] == 2


def test_a_short_or_long_shift_is_judged_by_its_own_hours(client, auth, db, people):
    hr = auth("hr_admin")
    people["staff"].punch = "999"
    db.commit()
    db.add(ListRecord(screen="catalog-shift", cells=["Late", "Late", "15:00", "00:00", "", "", "No", "Yes", "No", "", "", "", ""], status="Active"))
    db.commit()
    schedule(client, hr, people, {"2": "Late", "3": "Late"})
    key = key_of(client, auth("super_admin"))
    # the 2nd: in 03:10 PM, out 12:32 AM on the 3rd; the 3rd: in 02:58 PM, out 11:02 PM
    stamps = ["2026-03-02 15:10:00", "2026-03-03 00:32:00", "2026-03-03 14:58:00", "2026-03-03 23:02:00"]
    out = client.post(PUSH, json={"punches": [{"punch_code": "999", "timestamp": stamp} for stamp in stamps]}, headers={"X-Device-Key": key}).json()
    assert out["days_saved"] == 2
    items = client.get("/api/v1/attendance/days", params={"from_date": "2026-03-02", "to_date": "2026-03-03", "code": "E-1"}, headers=hr).json()["items"]
    by_day = {row["day"]: row for row in items}
    assert (by_day["2026-03-02"]["time_in"], by_day["2026-03-02"]["date_out"], by_day["2026-03-02"]["time_out"]) == ("15:10", "2026-03-03", "00:32")
    assert (by_day["2026-03-03"]["time_in"], by_day["2026-03-03"]["time_out"]) == ("14:58", "23:02")
