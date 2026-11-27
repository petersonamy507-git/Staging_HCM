"""Leave entitlements are allotted, pro-rated, when an employee is confirmed."""

from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.models import Employee, LeaveQuota, ListRecord
from app.services import leave as leave_service
from app.services import leave_quota

API = "/api/v1/employees"


def leave_type(db, name, days, gender="--ALL--"):
    cells = [name, str(days), [], [], [], gender, "Yes", "No", "No", "No", "No", "No", "No", "Full leaves quota will be assigned from the month of joining", "0", "From Joining Date", "0", "0", "Yes", "Yes", "No", "0"]
    db.add(ListRecord(screen=leave_service.LEAVE_TYPE_SCREEN, cells=cells, status="Active"))


def body(employee, **changes):
    base = {"code": employee.code, "name": employee.name, "account_status": "Active", "employment_status": "Probation", "profile": {}}
    return {**base, **changes}


def test_prorating_counts_the_month_of_confirmation():
    assert leave_quota.prorated(Decimal(10), 1) == Decimal("10")
    assert leave_quota.prorated(Decimal(10), 7) == Decimal("5")  # July to December
    assert leave_quota.prorated(Decimal(10), 10) == Decimal("2.5")
    assert leave_quota.prorated(Decimal(8), 12) == Decimal("0.5")


def test_confirming_an_employee_allots_the_leave_for_the_rest_of_the_year(client, auth, db, people):
    hr = auth("hr_admin")
    staff = people["staff"]
    staff.employment_status, staff.profile = "Probation", {"Gender": "Male"}
    for name, days, gender in (("Annual Leave", 10, "--ALL--"), ("Sick Leave", 8, "--ALL--"), ("Maternity Leave", 90, "Female")):
        leave_type(db, name, days, gender)
    db.commit()
    assert list(db.scalars(select(LeaveQuota))) == []  # nothing while on probation
    year = date.today().year
    saved = client.put(f"{API}/{staff.id}", json=body(staff, employment_status="Permanent", profile={"ConfirmationDate": f"{year}-07-10"}), headers=hr)
    assert saved.status_code == 200, saved.text
    db.expire_all()
    quotas = {q.leave_type: q for q in db.scalars(select(LeaveQuota).where(LeaveQuota.employee_id == staff.id))}
    assert set(quotas) == {"Annual Leave", "Sick Leave"}  # the female-only type is skipped
    assert quotas["Annual Leave"].allowed == Decimal("5.00") and quotas["Sick Leave"].allowed == Decimal("4.00")
    assert (quotas["Annual Leave"].quota_start, quotas["Annual Leave"].quota_end) == (date(year, 1, 1), date(year, 12, 31)) and quotas["Annual Leave"].source == f"confirmation:{year}"
    shown = {line.leave_type: line.entitled for line in leave_service.summary(db, staff.id, date(year, 8, 1))}
    assert shown == {"Annual Leave": Decimal("5.00"), "Sick Leave": Decimal("4.00")}
    # saving again, or another edit, does not double anything
    client.put(f"{API}/{staff.id}", json=body(staff, employment_status="Permanent", designation="Lead"), headers=hr)
    assert len(list(db.scalars(select(LeaveQuota).where(LeaveQuota.employee_id == staff.id)))) == 2


def test_an_existing_quota_is_kept_and_other_status_changes_give_nothing(client, auth, db, people):
    hr = auth("hr_admin")
    staff = people["staff"]
    staff.employment_status = "Probation"
    leave_type(db, "Annual Leave", 10)
    year = date.today().year
    db.add(LeaveQuota(employee_code=staff.code, employee_id=staff.id, source="import", leave_type="Annual Leave", quota_start=date(year, 1, 1), quota_end=date(year, 12, 31), allowed=Decimal(12)))
    db.commit()
    client.put(f"{API}/{staff.id}", json=body(staff, employment_status="Probation", designation="Dev"), headers=hr)  # still on probation
    assert len(list(db.scalars(select(LeaveQuota)))) == 1
    client.put(f"{API}/{staff.id}", json=body(staff, employment_status="Permanent"), headers=hr)
    rows = list(db.scalars(select(LeaveQuota)))
    assert len(rows) == 1 and rows[0].allowed == Decimal("12.00")


def test_a_confirmation_in_an_earlier_year_allots_the_whole_year(db):
    person = Employee(code="C-1", name="Late Update", profile={"ConfirmationDate": "2020-03-01"})
    db.add(person)
    leave_type(db, "Casual Leave", 10)
    db.commit()
    assert leave_quota.assign_on_confirmation(db, person, date(2026, 10, 22)) == ["Casual Leave"]
    assert db.scalar(select(LeaveQuota.allowed).where(LeaveQuota.employee_id == person.id)) == Decimal("10.00")
