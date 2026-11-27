API = "/api/v1"


def _attendance(employee_id: int, **extra):
    return {"employee_id": employee_id, "request_date": "2026-10-19", "change_type": "Missing Entry", "reason": "Forgot", **extra}


def _leave(employee_id: int, **extra):
    return {"employee_id": employee_id, "leave_type": "Casual", "from_date": "2026-10-20", "to_date": "2026-10-21", **extra}


def test_employee_can_only_request_for_self(client, auth, people):
    emp = auth("employee")
    own = client.post(f"{API}/attendance-requests", json=_attendance(people["staff"].id), headers=emp)
    assert own.status_code == 201 and own.json()["status"] == "Pending"
    other = client.post(f"{API}/attendance-requests", json=_attendance(people["other"].id), headers=emp)
    assert other.status_code == 403
    assert client.post(f"{API}/leave-requests", json=_leave(people["other"].id), headers=emp).status_code == 403
    assert client.post(f"{API}/leave-requests", json=_leave(9999), headers=emp).status_code == 422


def test_employee_only_sees_own_requests(client, auth, people):
    hr, emp = auth("hr_admin"), auth("employee")
    client.post(f"{API}/leave-requests", json=_leave(people["staff"].id), headers=emp)
    client.post(f"{API}/leave-requests", json=_leave(people["other"].id), headers=hr)
    assert client.get(f"{API}/leave-requests", headers=emp).json()["total"] == 1
    assert client.get(f"{API}/leave-requests", headers=hr).json()["total"] == 2
    assert client.get(f"{API}/leave-requests?employee_id={people['other'].id}", headers=emp).json()["total"] == 1


def test_leave_date_order_is_validated(client, auth, people):
    hr = auth("hr_admin")
    bad = client.post(f"{API}/leave-requests", json=_leave(people["staff"].id, from_date="2026-10-22", to_date="2026-10-20"), headers=hr)
    assert bad.status_code == 422


def test_approval_workflow_is_one_way(client, auth, people):
    hr, emp = auth("hr_admin"), auth("employee")
    leave = client.post(f"{API}/leave-requests", json=_leave(people["staff"].id), headers=emp).json()
    assert client.patch(f"{API}/leave-requests/{leave['id']}/decision", json={"status": "Approved"}, headers=emp).status_code == 403
    approved = client.patch(f"{API}/leave-requests/{leave['id']}/decision", json={"status": "Approved"}, headers=hr)
    assert approved.status_code == 200 and approved.json()["status"] == "Approved"
    again = client.patch(f"{API}/leave-requests/{leave['id']}/decision", json={"status": "Rejected"}, headers=hr)
    assert again.status_code == 409
    assert client.patch(f"{API}/leave-requests/{leave['id']}/decision", json={"status": "Pending"}, headers=hr).status_code == 422

    att = client.post(f"{API}/attendance-requests", json=_attendance(people["staff"].id), headers=emp).json()
    rejected = client.patch(f"{API}/attendance-requests/{att['id']}/decision", json={"status": "Rejected"}, headers=hr)
    assert rejected.json()["status"] == "Rejected"
    assert client.get(f"{API}/attendance-requests?status=Rejected", headers=hr).json()["total"] == 1
    assert client.patch(f"{API}/attendance-requests/9999/decision", json={"status": "Approved"}, headers=hr).status_code == 404


def test_records_keep_structured_cells_and_audit_names(client, auth):
    hr = auth("hr_admin")
    cells = ["Papa Jones", ["www.papajones.com.pk", "www.papajones.com"]]
    created = client.post(f"{API}/records/constant-client-customer", json={"cells": cells, "status": ""}, headers=hr).json()
    assert created["cells"] == cells
    assert created["created_by"] and created["modified_by"] == ""
    updated = client.put(f"{API}/records/constant-client-customer/{created['id']}", json={"cells": cells, "status": "Inactive"}, headers=hr).json()
    assert updated["status"] == "Inactive" and updated["modified_by"] == created["created_by"]
    # Inactive rows stay in the list so the screen can offer "Active" again.
    assert client.get(f"{API}/records/constant-client-customer", headers=hr).json()["total"] == 1


def test_records_crud_soft_delete_and_permissions(client, auth):
    hr, emp = auth("hr_admin"), auth("employee")
    created = client.post(f"{API}/records/gazettedHolidays", json={"cells": ["Eid", "2026-03-20"], "status": "Active"}, headers=hr)
    assert created.status_code == 201
    rid = created.json()["id"]
    assert client.get(f"{API}/records/gazettedHolidays", headers=emp).status_code == 403
    assert client.get(f"{API}/records/gazettedHolidays", headers=hr).json()["total"] == 1
    assert client.get(f"{API}/records/otherScreen", headers=hr).json()["total"] == 0
    updated = client.put(f"{API}/records/gazettedHolidays/{rid}", json={"cells": ["Eid ul Fitr", "2026-03-20"], "status": "Active"}, headers=hr)
    assert updated.json()["cells"][0] == "Eid ul Fitr"
    assert client.put(f"{API}/records/otherScreen/{rid}", json={"cells": []}, headers=hr).status_code == 404
    assert client.delete(f"{API}/records/gazettedHolidays/{rid}", headers=hr).status_code == 204
    assert client.get(f"{API}/records/gazettedHolidays", headers=hr).json()["total"] == 0
    assert client.delete(f"{API}/records/gazettedHolidays/{rid}", headers=hr).status_code == 404


def test_settings_roundtrip_and_permissions(client, auth):
    hr, emp = auth("hr_admin"), auth("employee")
    saved = client.put(f"{API}/settings/OrganizationSetting", json={"values": {"Company": "The Apex Solutions", "Week start": "Monday"}}, headers=hr)
    assert saved.json() == {"Company": "The Apex Solutions", "Week start": "Monday"}
    client.put(f"{API}/settings/OrganizationSetting", json={"values": {"Week start": "Sunday"}}, headers=hr)
    assert client.get(f"{API}/settings/OrganizationSetting", headers=hr).json() == {"Company": "The Apex Solutions", "Week start": "Sunday"}
    assert client.put(f"{API}/settings/OrganizationSetting", json={"values": {"a": "b"}}, headers=emp).status_code == 403
    assert client.get(f"{API}/settings/OrganizationSetting", headers=emp).status_code == 403


def test_actions_are_audited(client, auth, people):
    hr, dev = auth("hr_admin"), auth("developer")
    client.post(f"{API}/departments", json={"name": "Audit Dept"}, headers=hr)
    client.post(f"{API}/leave-requests", json=_leave(people["staff"].id), headers=hr)
    logs = client.get(f"{API}/audit-logs?size=50", headers=dev).json()
    pairs = {(row["action"], row["resource"]) for row in logs["items"]}
    assert ("create", "department") in pairs and ("create", "leave_request") in pairs and ("login", "user") in pairs
    only = client.get(f"{API}/audit-logs?resource=department", headers=dev).json()
    assert only["total"] == 1
    assert "password" not in str(logs).lower()


def test_records_can_be_created_in_bulk(client, auth):
    hr = auth("hr_admin")
    created = client.post(f"{API}/records/org-day-close/bulk", json={"items": [{"cells": ["A (1)", "2026-10-20"]}, {"cells": ["B (2)", "2026-10-20"]}]}, headers=hr)
    assert created.status_code == 201 and created.json() == {"created": 2}
    assert client.get(f"{API}/records/org-day-close", headers=hr).json()["total"] == 2
    assert client.post(f"{API}/records/org-day-close/bulk", json={"items": []}, headers=hr).status_code == 422
