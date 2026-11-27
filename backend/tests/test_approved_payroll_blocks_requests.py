"""Once a Salary payslip is Saved on Process Payroll, Tax Adjustment / Deduction / similar cannot be filed until Unsave."""

from app.models import Payslip
from tests.test_payroll import configure, salary


def test_cannot_file_tax_adjustment_or_deduction_when_payslip_is_saved(client, auth, db, people):
    """Save alone (Pending) is enough: Edit / Delete / Apply stay blocked until Unsave."""
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="50000")
    year, month = 2026, 3
    client.post("/api/v1/payroll/save", json={"year": year, "month": month, "employee_ids": [people["staff"].id]}, headers=hr)
    assert db.query(Payslip).one().status in ("Pending", "Approved", "Forcefully Approved")

    tax = client.post("/api/v1/requests/tax-adjustment", headers=hr, json={"data": {
        "employeeId": people["staff"].id,
        "values": {"Year": "2026", "Month": "March", "Amount": "500", "Category": "Tax Adjustment", "Description": "late"},
    }})
    assert tax.status_code == 409 and "already saved" in tax.json()["detail"]

    deduction = client.post("/api/v1/requests/deduction", headers=hr, json={"data": {
        "employeeId": people["staff"].id,
        "values": {"Title": "Income Tax", "DeductionType": "Income Tax", "Date": "2026-03-15", "Amount": "100", "IsTaxable": "No"},
    }})
    assert deduction.status_code == 409 and "already saved" in deduction.json()["detail"]


def test_cannot_edit_or_delete_deduction_while_payslip_is_saved(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="50000")
    made = client.post("/api/v1/requests/deduction", headers=hr, json={"data": {
        "employeeId": people["staff"].id,
        "values": {"Title": "Car Dep", "DeductionType": "Car Dep", "Date": "2026-03-10", "Amount": "200", "IsTaxable": "No"},
    }})
    assert made.status_code == 201, made.text
    request_id = made.json()["id"]
    if made.json()["status"] == "Pending":
        client.patch(f"/api/v1/requests/deduction/{request_id}/decision", json={"decision": "Approved"}, headers=hr)
    client.post("/api/v1/payroll/save", json={"year": 2026, "month": 3, "employee_ids": [people["staff"].id]}, headers=hr)

    listed = client.get("/api/v1/requests/deduction", headers=hr).json()["items"][0]
    assert listed["can_edit"] is False and listed["can_delete"] is False
    assert client.put(f"/api/v1/requests/deduction/{request_id}", headers=hr, json={
        "data": {"values": {**(listed["data"]["values"] or {}), "Amount": "999"}},
    }).status_code == 409
    assert client.delete(f"/api/v1/requests/deduction/{request_id}", headers=hr).status_code == 409


def test_can_file_tax_adjustment_for_a_month_without_a_saved_payslip(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="50000")
    ok = client.post("/api/v1/requests/tax-adjustment", headers=hr, json={"data": {
        "employeeId": people["staff"].id,
        "values": {"Year": "2026", "Month": "April", "Amount": "200", "Category": "Tax Adjustment", "Description": "ok"},
    }})
    assert ok.status_code == 201, ok.text
