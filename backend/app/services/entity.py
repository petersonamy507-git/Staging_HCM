"""The Processing Entity of an employee: the company that pays their salary (Inovio, Orion, Apex, PSEB ...).

It is part of Employee information (Additional Information > Payroll Information) and is kept in the employee's profile, so changing it there
changes it everywhere it is shown: the Payroll Summary sheet and the bank advice. A salary that was imported with an entity before the field
existed keeps it as a fallback until somebody sets it on the employee.
"""

from __future__ import annotations

from typing import Any

PROFILE_KEY = "ProcessingEntity"


def processing_entity(employee: Any, salary: Any = None) -> str:
    own = str((getattr(employee, "profile", None) or {}).get(PROFILE_KEY) or "").strip()
    if own:
        return own
    return str(((getattr(salary, "details", None) or {}) if salary is not None else {}).get("processingEntity") or "").strip()
