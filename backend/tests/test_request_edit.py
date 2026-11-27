"""Edit and delete on soft payroll requests (Tax Adjustment, Deduction, ...) after Approve."""

from tests.test_payroll import approve, configure, salary


def test_hr_can_edit_and_delete_an_approved_tax_adjustment(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="50000")
    request_id = approve(client, hr, "tax-adjustment", people["staff"].id, {
        "Year": "2026", "Month": "March", "Amount": "500", "Category": "Tax Adjustment", "Description": "test",
        "Lines": '[{"date":"2026-03-10","type":"Others","amount":"500","note":"test"}]',
    })
    listed = client.get("/api/v1/requests/tax-adjustment", headers=hr).json()["items"][0]
    assert listed["id"] == request_id
    assert listed["can_edit"] is True and listed["can_delete"] is True
    assert listed["status"] in ("Approved", "Forcefully Approved")
    updated = client.put(f"/api/v1/requests/tax-adjustment/{request_id}", headers=hr, json={
        "data": {"values": {**(listed["data"]["values"] or {}), "Amount": "1500"}},
    })
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["values"]["Amount"] == "1500"
    assert client.delete(f"/api/v1/requests/tax-adjustment/{request_id}", headers=hr).status_code == 204


def test_hr_can_edit_and_delete_an_approved_deduction(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="50000")
    request_id = approve(client, hr, "deduction", people["staff"].id, {
        "Title": "Income Tax", "DeductionType": "Income Tax", "Date": "2026-03-10", "Amount": "521", "IsTaxable": "No",
    })
    listed = client.get("/api/v1/requests/deduction", headers=hr).json()["items"][0]
    assert listed["can_edit"] is True and listed["can_delete"] is True
    updated = client.put(f"/api/v1/requests/deduction/{request_id}", headers=hr, json={
        "data": {"values": {**(listed["data"]["values"] or {}), "Amount": "600"}},
    })
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["values"]["Amount"] == "600"
