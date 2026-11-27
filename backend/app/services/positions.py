"""Positions and headcount: how many people each position is approved for, how many are in it, how many are still open.

A position is a designation, optionally narrowed by department, employee group (the entity) and station. It is kept as a record
under ``catalog-position``: ``[designation, department, employee group, station, approved headcount, notes]``. An active employee fills
the most specific position they match, so a position for "Developer" in one department does not also count that department's
people against the general "Developer" position.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Employee, ListRecord

SCREEN = "catalog-position"


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def rows(db: Session) -> list[ListRecord]:
    return list(db.scalars(select(ListRecord).where(ListRecord.screen == SCREEN, ListRecord.is_deleted.is_(False)).order_by(ListRecord.id)))


def to_cells(designation: str, department: str, group: str, station: str, headcount: int, notes: str) -> list[Any]:
    return [designation.strip(), department.strip(), group.strip(), station.strip(), str(headcount), notes.strip()]


def _cells(row: ListRecord) -> list[str]:
    return [str(c or "") for c in (row.cells if isinstance(row.cells, list) else [])] + [""] * 6


def same_position(a: list[str], b: list[str]) -> bool:
    return all(_norm(a[i]) == _norm(b[i]) for i in range(4))


def summary(db: Session) -> dict[str, Any]:
    positions = [(row, _cells(row)) for row in rows(db)]
    filled = {row.id: 0 for row, _ in positions}
    unplanned = 0
    for employee in db.scalars(select(Employee).where(Employee.account_status == "Active")):
        facts = (_norm(employee.designation), _norm(employee.department.name if employee.department else ""), _norm(employee.employee_group), _norm(employee.station))
        best, best_rank = None, -1
        for row, cells in positions:
            wanted = [_norm(c) for c in cells[:4]]
            if wanted[0] != facts[0] or any(wanted[i] and wanted[i] != facts[i] for i in (1, 2, 3)):
                continue
            rank = sum(1 for i in (1, 2, 3) if wanted[i])
            if rank > best_rank:
                best, best_rank = row.id, rank
        if best is None:
            unplanned += 1
        else:
            filled[best] += 1
    items = []
    for row, cells in positions:
        try:
            approved = max(0, int(float(cells[4] or 0)))
        except ValueError:
            approved = 0
        count = filled[row.id]
        items.append({"id": row.id, "designation": cells[0], "department": cells[1], "employee_group": cells[2], "station": cells[3], "headcount": approved, "filled": count,
                      "vacant": max(0, approved - count), "over": max(0, count - approved), "notes": cells[5]})
    return {"items": items, "totals": {"headcount": sum(i["headcount"] for i in items), "filled": sum(i["filled"] for i in items), "vacant": sum(i["vacant"] for i in items),
                                       "over": sum(i["over"] for i in items), "employees_without_a_position": unplanned}}
