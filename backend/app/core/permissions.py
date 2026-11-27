"""Role to permission map. Permissions are verb:resource strings checked by API dependencies."""

SUPER_ADMIN = "super_admin"
HR_ADMIN = "hr_admin"
DEVELOPER = "developer"
SYSTEM_DEVELOPER = "system_developer"  # the hidden developer login: every permission, the Database screen, invisible to everybody else (decision 65)
EMPLOYEE = "employee"
FINANCE = "finance"  # sees salary data and approves and disburses payslips, nothing else beyond an employee's own rights

ALL_ROLES = (SUPER_ADMIN, HR_ADMIN, FINANCE, DEVELOPER, EMPLOYEE)

RESOURCES = (
    "employee",
    "department",
    "announcement",
    "poll",
    "attendance",
    "leave",
    "record",
    "setting",
    "staffing",  # company-wide leave quota / balance / work schedule reports
    "request",  # employee self-service requests (transfer, resignation, profile change, ...)
    "sensitive",  # CNIC, Emirates ID and the personal/banking profile of employees
    "payroll",  # salaries, payroll setups, payslips and the per-employee payroll lists (records under payroll-*)
    "letter",  # letters issued to employees
    "ticket",  # Help Desk
    "user",
    "audit",
    "datalog",  # Organization > System Logs > Data Logs tab
    "lastlogin",  # Organization > System Logs > User Last Login tab
    "access",  # Role Templates, who has which template and each person's own permissions
    "payrollunlock",  # Approve = change a payroll after its lock day (unsave, delete, run again, tax adjustments); only the system administrator holds it and may give it
)

_HR = {
    f"{verb}:{res}"
    for res in RESOURCES
    if res not in ("user", "audit", "datalog", "lastlogin", "access", "payrollunlock")
    for verb in ("read", "write", "delete", "approve")
}
_EMPLOYEE = {
    "read:employee",
    "read:department",
    "read:announcement",
    "read:poll",
    "read:attendance",
    "write:attendance",
    "read:leave",
    "write:leave",
    "read:request",
    "write:request",
    "read:letter",  # their own issued letters
    "read:ticket",
    "write:ticket",  # raise and discuss their own issues
}
_FINANCE = _EMPLOYEE | {"read:payroll", "approve:payroll"}
_DEVELOPER = {"read:audit", "read:datalog", "read:lastlogin", "read:user", "read:employee", "read:department", "read:record", "read:setting"}

ROLE_PERMISSIONS: dict[str, set[str]] = {
    SUPER_ADMIN: {"*"},
    HR_ADMIN: _HR | {"read:user"},
    FINANCE: _FINANCE,
    DEVELOPER: _DEVELOPER,
    SYSTEM_DEVELOPER: {"*"},
    EMPLOYEE: _EMPLOYEE,
}


def role_allows(role: str, permission: str) -> bool:
    granted = ROLE_PERMISSIONS.get(role, set())
    return "*" in granted or permission in granted


VERBS = (("read", "View"), ("write", "Add / Edit"), ("delete", "Delete"), ("approve", "Approve / Manage"))

# What the Role Template screen shows: the permissions grouped as the menus are, each a resource with the four verbs.
GROUPS: tuple[tuple[str, tuple[tuple[str, str, str], ...]], ...] = (
    ("Employee", (
        ("employee", "Employee records", "Employee list and profile, transfers, changes and the employee dashboards."),
        ("sensitive", "Personal and banking details", "CNIC, Emirates ID, bank account and the rest of the personal profile."),
        ("department", "Departments", "Departments and sub departments."),
        ("request", "Employee requests", "Transfer, resignation, profile, info and other self-service requests; Approve lets the person decide anyone's request."),
        ("letter", "Letters", "Letters issued to employees, templates and registers."),
    )),
    ("Attendance", (("attendance", "Attendance", "Attendance, schedules, shifts, amendments and closing; Approve is the HR side (amend, close, approve for others)."),)),
    ("Leave", (("leave", "Leave", "Leave requests, quotas, balances and encashment; Approve lets the person decide anyone's leave."),)),
    ("Payroll", (
        ("payroll", "Payroll", "Salaries, payroll setups, payslips and the payroll lists; Approve is payslip approval and disbursement."),
        ("payrollunlock", "Closed payroll", "Approve lets the person unsave, delete or run again a payroll after its lock day (the 8th of the next month by default) and file tax adjustments for it. Only the system administrator has it and can give it."),
    )),
    ("Organization", (
        ("record", "Organization setup", "Stations, vendors, constants, designations and the other lists on the Organization menu."),
        ("setting", "Company and system settings", "Company settings, rules, switches and module settings."),
        ("staffing", "Company-wide staffing reports", "Leave quota, leave balance and work schedule reports for everybody."),
        ("announcement", "Announcements", "Company announcements."),
        ("poll", "Polls", "Company polls."),
    )),
    ("Help Desk", (("ticket", "Help Desk", "Raise and discuss issues; Approve lets the person work every ticket."),)),
    ("Administration", (
        ("user", "Login accounts", "The list of logins."),
        ("audit", "Audit log", "Who changed what."),
        ("datalog", "System Logs: Data Logs", "The Data Logs tab of Organization > System Logs: sign-ins, sign-outs and what people did."),
        ("lastlogin", "System Logs: User Last Login", "The User Last Login tab of Organization > System Logs: each login's latest successful sign-in."),
        ("access", "Roles and permissions", "Create Role Templates, set their permissions, give a template to an employee and set a person's own permissions."),
    )),
)

ALL_PERMISSIONS = tuple(f"{verb}:{resource}" for resource in RESOURCES for verb, _label in VERBS)

# "Complete but no Organization Edit rights": everything can be seen and the people side can be worked in full, but the Organization menu (its lists, company and
# system settings, announcements, polls) is read-only, and so are the login accounts and the roles themselves.
ORGANIZATION_EDIT = {f"{verb}:{res}" for res in ("record", "setting", "staffing", "announcement", "poll") for verb in ("write", "delete", "approve")}
ADMINISTRATION_EDIT = {f"{verb}:{res}" for res in ("user", "audit", "datalog", "lastlogin", "access", "payrollunlock") for verb in ("write", "delete", "approve")}
COMPLETE_NO_ORGANIZATION_EDIT = frozenset(set(ALL_PERMISSIONS) - ORGANIZATION_EDIT - ADMINISTRATION_EDIT)
# "HR Manager(Limited Access)": the HR permissions plus Roles and permissions, so an HR manager can make Role Templates and give them to new employees on the Employee Role screen.
# What they can give is still only what they hold themselves (``access.may_hand_out``), so this is not a way up.
HR_MANAGER = frozenset(ROLE_PERMISSIONS[HR_ADMIN] | {"read:access", "write:access"})


def clean_permissions(values) -> list[str]:
    """The known permissions among `values`, in catalog order ("*" stands for all of them and is kept alone)."""
    wanted = {str(value) for value in values or []}
    if "*" in wanted:
        return ["*"]
    return [permission for permission in ALL_PERMISSIONS if permission in wanted]
