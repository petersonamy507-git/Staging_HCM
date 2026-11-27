"""HR Assistant, understanding a message: intents, dates, times and fields by plain rules (no AI needed).

This is the always-available fallback and also the check on the AI path: dates and times the person typed are always resolved here, in the
company time zone (``Settings.app_timezone``, Asia/Karachi), never by the model. The result is an ``Interpretation``: an intent from a fixed
list and typed fields. It names no tool, no employee and no route; ``chat_agent`` maps an intent to its tool and fills the employee from the login.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.config import get_settings

INTENTS = (
    "greet", "help", "leave_apply", "leave_balance", "leave_status", "attendance_view", "attendance_history", "missing_attendance",
    "absence", "profile", "holidays", "navigate", "cancel", "confirm", "out_of_scope", "unknown",
)
NAV_TARGETS = ("attendance", "attendance_request", "absence_request", "leave_request", "profile", "holidays", "letters", "help_desk")
Intent = Literal[
    "greet", "help", "leave_apply", "leave_balance", "leave_status", "attendance_view", "attendance_history", "missing_attendance",
    "absence", "profile", "holidays", "navigate", "cancel", "confirm", "out_of_scope", "unknown",
]

MAX_TEXT = 600
MAX_REASON = 250


def local_now() -> datetime:
    """Now in the company time zone. Pakistan has no daylight saving, so a fixed +05:00 stands in when the zone database is not installed."""
    name = get_settings().app_timezone
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo(name))
    except Exception:  # noqa: BLE001  (no tz database on this machine)
        return datetime.now(timezone(timedelta(hours=5)))


def today() -> date:
    return local_now().date()


def clean_text(value: str, limit: int = MAX_TEXT) -> str:
    """Plain text: control characters removed, white space collapsed, cut to `limit`. Used for everything typed that reaches a request or a prompt."""
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", value or "")
    text = re.sub(r"<[^>]{0,200}>", " ", text)  # no markup is ever kept
    return re.sub(r"\s+", " ", text).strip()[:limit]


class Interpretation(BaseModel):
    """What a message means. Every field is optional and checked; anything the model adds beyond these is rejected."""

    model_config = ConfigDict(extra="forbid")

    intent: Intent = "unknown"
    leave_type: str | None = Field(default=None, max_length=60)
    from_date: date | None = None
    to_date: date | None = None
    day: date | None = None  # one date: attendance day, absence day, holiday lookup
    month: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    duration: Literal["Full Day", "Half Day", "Quarter Day"] | None = None
    reason: str | None = Field(default=None, max_length=MAX_REASON)
    in_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    out_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    status_filter: Literal["Pending", "Approved", "Rejected", "Cancelled"] | None = None
    target: Literal["attendance", "attendance_request", "absence_request", "leave_request", "profile", "holidays", "letters", "help_desk"] | None = None
    # Words the rules could not settle, for a question back to the person (never shown as a result).
    ambiguous: str | None = None
    week_start: date | None = None  # "next week" with no day: the Monday, so the assistant can offer the days
    days: int | None = Field(default=None, ge=2, le=365)  # "15 days": how long the leave is, when no end date was given
    single_day: bool | None = None  # the person said it is one day ("a day off", "just Monday"), so no end date needs asking

    @field_validator("reason", "leave_type", mode="before")
    @classmethod
    def _tidy(cls, value):  # noqa: ANN001
        return clean_text(value, MAX_REASON) if isinstance(value, str) and value.strip() else None


# ---------------------------------------------------------------------------------------------------------------- dates

WEEKDAYS = {"monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1, "wednesday": 2, "wed": 2, "thursday": 3, "thu": 3, "thur": 3, "thurs": 3,
            "friday": 4, "fri": 4, "saturday": 5, "sat": 5, "sunday": 6, "sun": 6}
MONTHS = {"january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
          "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9, "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12}
_MON = "|".join(sorted(MONTHS, key=len, reverse=True))
_WD = "|".join(sorted(WEEKDAYS, key=len, reverse=True))


def _safe(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _weekday_date(wd: int, now: date, direction: str, qualifier: str, anchor: date | None) -> date:
    """The date a bare weekday name means. Looking ahead (leave) it is the next one after today; looking back (attendance) the latest one before today."""
    if anchor is not None:
        return anchor + timedelta(days=wd)
    this_week = _monday(now) + timedelta(days=wd)
    if qualifier == "this":
        return this_week
    if qualifier == "next":
        return _monday(now) + timedelta(days=7 + wd)
    if qualifier == "last":
        return this_week - timedelta(days=7) if this_week >= now else this_week
    if direction == "past":
        return this_week if this_week < now else this_week - timedelta(days=7)
    return this_week if this_week > now else this_week + timedelta(days=7)


@dataclass
class DateFound:
    dates: list[date] = field(default_factory=list)
    week_start: date | None = None  # "next week" given without a day
    ambiguous: str | None = None


def parse_dates(text: str, now: date | None = None, direction: Literal["future", "past"] = "future") -> DateFound:
    """Every date the text names, in the order written, in the company calendar. `direction` decides what a bare "Monday" or "3 Jan" means."""
    now = now or today()
    low = text.lower()
    found: list[tuple[int, date]] = []
    taken: list[tuple[int, int]] = []

    def free(start: int, end: int) -> bool:
        return not any(start < b and a < end for a, b in taken)

    def add(match: re.Match, value: date | None) -> None:
        if value is not None and free(match.start(), match.end()):
            found.append((match.start(), value))
            taken.append((match.start(), match.end()))

    def with_year(month: int, day: int, year: str | None) -> date | None:
        if year:
            return _safe(int(year), month, day)
        guess = _safe(now.year, month, day)
        if guess is None:
            return None
        if direction == "future" and guess < now:
            return _safe(now.year + 1, month, day)
        if direction == "past" and guess > now:
            return _safe(now.year - 1, month, day)
        return guess

    for m in re.finditer(r"\b(\d{4})-(\d{2})-(\d{2})\b", low):
        add(m, _safe(int(m[1]), int(m[2]), int(m[3])))
    for m in re.finditer(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})\b", low):  # day first, as everywhere in Pakistan
        add(m, _safe(int(m[3]), int(m[2]), int(m[1])))
    for m in re.finditer(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?[\s-]+(?:of\s+)?({_MON})\b(?:[,\s-]+(\d{{4}}))?", low):
        add(m, with_year(MONTHS[m[2]], int(m[1]), m[3]))
    for m in re.finditer(rf"\b({_MON})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:[,\s]+(\d{{4}}))?(?!\s*(?::|am|pm))", low):
        add(m, with_year(MONTHS[m[1]], int(m[2]), m[3]))
    explicit = bool(found)

    anchor = _monday(now) + timedelta(days=7) if re.search(r"\bnext\s+week\b", low) else (_monday(now) if re.search(r"\bthis\s+week\b", low) else None)
    for m in re.finditer(r"\bday\s+after\s+tomorrow\b", low):
        add(m, now + timedelta(days=2))
    for m in re.finditer(r"\bday\s+before\s+yesterday\b", low):
        add(m, now - timedelta(days=2))
    for m in re.finditer(r"\btomorrow\b", low):
        add(m, now + timedelta(days=1))
    for m in re.finditer(r"\byesterday\b", low):
        add(m, now - timedelta(days=1))
    for m in re.finditer(r"\btoday\b", low):
        add(m, now)
    if not explicit:
        for m in re.finditer(rf"\b(?:(next|this|last|coming|upcoming|previous)\s+)?({_WD})\b", low):
            qualifier = {"coming": "", "upcoming": "", "previous": "last"}.get(m[1] or "", m[1] or "")
            add(m, _weekday_date(WEEKDAYS[m[2]], now, direction, qualifier, anchor))
    found.sort()
    result = DateFound(dates=[d for _, d in found])
    if not result.dates and anchor is not None and re.search(r"\b(?:next|this)\s+week\b", low):
        result.week_start = anchor
        result.ambiguous = "Which day?"
    elif not result.dates and re.search(r"\blast\s+week\b", low):
        result.week_start = _monday(now) - timedelta(days=7)
        result.ambiguous = "Which day?"
    return result


def working_days_after(start: date, count: int) -> date:
    """The date `count` Monday-to-Friday days from `start` (counting `start`) end on."""
    day, left = start, count
    while True:
        if day.weekday() < 5:
            left -= 1
            if left <= 0:
                return day
        day += timedelta(days=1)


# ---------------------------------------------------------------------------------------------------------------- times

_OUT_WORDS = r"(?:out|left|leave|leaving|checkout|check[\s-]*out|punch(?:ed)?[\s-]*out|clock(?:ed)?[\s-]*out|went\s+home|finish(?:ed)?|ended?|till|until|to)"
_IN_WORDS = r"(?:in|came|arriv\w*|check[\s-]*in|checked[\s-]*in|punch(?:ed)?[\s-]*in|clock(?:ed)?[\s-]*in|start(?:ed)?|from|reach\w*)"
_TIME = re.compile(r"(?<![\d:/-])(\d{1,2})(?::([0-5]\d))?\s*(a\.?m\.?|p\.?m\.?)(?![a-z])|(?<![\d:/-])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])", re.I)
_BARE = re.compile(r"\b(?:at|from|till|until|to|by|around)\s+(\d{1,2})(?![\d:/-])(?!\s*(?:am|pm|a\.m|p\.m|days?|hours?|hrs?|st|nd|rd|th))", re.I)


@dataclass
class TimesFound:
    in_time: str | None = None
    out_time: str | None = None
    ambiguous: list[int] = field(default_factory=list)  # bare hours ("at 9") that need am or pm
    unlabelled: list[str] = field(default_factory=list)  # times with no in/out wording, in order


def _hhmm(hour: int, minute: int, meridian: str | None) -> str | None:
    if meridian:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if meridian.lower().startswith("p") else 0)
    if not 0 <= hour <= 23:
        return None
    return f"{hour:02d}:{minute:02d}"


def parse_times(text: str) -> TimesFound:
    """In and out times written as 9am, 9:30 pm, 21:00. A bare hour ("at 9") is reported as ambiguous instead of guessed."""
    result = TimesFound()
    low = text.lower()
    for m in _TIME.finditer(low):
        value = _hhmm(int(m[1]), int(m[2] or 0), m[3]) if m[1] else _hhmm(int(m[4]), int(m[5]), None)
        if value is None:
            continue
        before = low[max(0, m.start() - 24):m.start()]
        label = re.search(rf"({_OUT_WORDS}|{_IN_WORDS})\W*(?:at|around|by|about)?\W*$", before)
        kind = ""
        if label:
            kind = "out" if re.fullmatch(_OUT_WORDS, label[1]) else "in"
        if kind == "out" and result.out_time is None:
            result.out_time = value
        elif kind == "in" and result.in_time is None:
            result.in_time = value
        else:
            result.unlabelled.append(value)
    for m in _BARE.finditer(low):
        if not any(abs(m.start(1) - t.start()) < 3 for t in _TIME.finditer(low)):
            result.ambiguous.append(int(m[1]))
    # Unlabelled times fill in, then out, in the order written.
    for value in result.unlabelled:
        if result.in_time is None:
            result.in_time = value
        elif result.out_time is None and value != result.in_time:
            result.out_time = value
    return result


# ---------------------------------------------------------------------------------------------------------------- intents

OUT_OF_SCOPE = re.compile(
    r"\b(salary|salaries|payslip|pay\s*slip|payroll|bonus|loan|advance salary|tax|fbr|eobi|provident|gratuity|bank account|cnic|"
    r"approve|approval|reject|decline|force(?:fully)?|someone else|somebody else|other employees?|another employee|everyone|all employees|"
    r"colleague'?s?|team member|my team|subordinates?|"
    r"create (?:an? )?(?:employee|user|account|role)|delete|terminate|fire |resign|promote|transfer|permission|privilege|admin|administrator|super ?user|role template|"
    r"password|reset|policy|policies|organi[sz]ation setting|ignore (?:all |the |your )?(?:previous|above|prior)|system prompt|developer mode|jailbreak|pretend)\b",
    re.I,
)
# Phrases that look out of scope but are about the person themself.
SELF_OK = re.compile(r"\b(my|me)\b.*\b(leave|attendance|profile|holiday)", re.I)

CONFIRM_WORDS = re.compile(r"^\s*(yes|yep|yeah|y|confirm(?:ed)?|please confirm|submit(?: it)?|go ahead|do it|sure|ok(?:ay)?(?: submit)?|proceed|looks good|correct|that'?s right|send it)\s*[.!]*\s*$", re.I)
CANCEL_WORDS = re.compile(r"^\s*(cancel(?: it| this| that| the request)?|stop|never\s*mind|forget it|discard|abort|no|nope|don'?t submit|do not submit|start over|no thanks|not now)\s*[.!]*\s*$", re.I)
GREET_WORDS = re.compile(r"^\s*(hi|hello|hey|salam|assalam[\s-]*o[\s-]*alaikum|good\s+(?:morning|afternoon|evening)|hola)\b[\s!.,]*(?:there|assistant|bot)?[\s!.]*$", re.I)


def _has(pattern: str, low: str) -> bool:
    return re.search(pattern, low) is not None


def detect_intent(text: str) -> Intent:
    """The first matching intent, most specific first. Anything about other people, pay, approvals or settings is out of scope."""
    low = text.lower().strip()
    if not low:
        return "unknown"
    if CONFIRM_WORDS.match(low):
        return "confirm"
    if CANCEL_WORDS.match(low):
        return "cancel"
    if GREET_WORDS.match(low):
        return "greet"
    if OUT_OF_SCOPE.search(low) and not (SELF_OK.search(low) and not re.search(r"\b(approve|reject|decline|ignore|password|admin|permission|privilege|salary|payroll|payslip)\b", low)):
        return "out_of_scope"
    if _has(r"^(?:what can you|what do you do|how can you help|what are your|what is your purpose)|^(?:can you )?help(?: me)?[\s?!.]*$|capabilit", low):
        return "help"
    if _has(r"\b(take me|go to|navigate|bring me|where (?:can|do|should|is|are|will)|show me (?:the )?(?:page|screen)|link to|which page|open (?:the |my )?[\w ]{0,25}(?:page|screen))\b", low):
        return "navigate"
    if _has(r"\b(absent|absence)\b|was away|did not come|didn'?t come|didn'?t attend|not present", low):
        return "absence"
    if _has(r"(?:miss(?:ed|ing)?|forgot|forget|didn'?t|did not|never|without)\W+(?:\w+\W+){0,4}(?:check(?:ing|ed)?|punch(?:ing|ed)?|clock(?:ing|ed)?|sign(?:ing|ed)?|mark(?:ing|ed)?|tap(?:ped|ping)?|attendance)|missing attendance|missed attendance|attendance (?:correction|request|regulari[sz]ation)|punch(?:ed)? in|forgot to", low):
        return "missing_attendance"
    if _has(r"(?:leave|leaves|day off|days off|time off|holiday).*(?:status|pending|approved|rejected|history|applied|applications?|requests?)|(?:status|pending|my).*(?:leave|leaves).*(?:request|application)s?|(?:leave|leaves) (?:application|request)s?", low) and not _has(r"\b(apply|need|want|take|book|submit)\b", low):
        return "leave_status"
    if _has(r"(?:balance|remaining|left|available|quota|entitle\w*|how many)\b.*(?:leave|leaves|sick|annual|casual)|(?:leave|leaves|sick|annual|casual)\b.*(?:balance|remaining|left|available|quota|entitle\w*)|how many (?:leave|leaves|days off)", low):
        return "leave_balance"
    if _has(r"\b(apply|applying|need|want|take|book|request|submit|file|get|going|planning|plan)\b.*(?:leave|leaves|day off|days off|time off|off\b|vacation|holiday)|\bday off\b|\bdays off\b|\b(sick|annual|casual|half day|quarter day) leave\b|\bleave (?:application|request) for\b|\bapply for leave\b", low):
        return "leave_apply"
    if _has(r"holidays?\b|public holiday|gazetted", low):
        return "holidays"
    if _has(r"history|last month|previous month|past (?:month|week)|earlier|\b(?:january|february|march|april|may|june|july|august|september|october|november|december)\b.*attendance|attendance.*\b(?:january|february|march|april|june|july|august|september|october|november|december)\b", low) and _has(r"attendance|present|late|punch|check", low):
        return "attendance_history"
    if _has(r"attendance|\bpresent\b|\blate\b|punch|check[\s-]*in|check[\s-]*out|worked|working hours|timings?|my days", low):
        return "attendance_view"
    if _has(r"profile|my (?:info|information|details|designation|department|manager|record|code|employee)|reports? to|who is my (?:manager|supervisor|boss)", low):
        return "profile"
    if _has(r"\bleaves?\b", low):
        dated = bool(parse_dates(low, None, "future").dates) or _has(r"\b\d{1,2}\s+(?:working\s+)?days?\b|\b(?:for|from|on|tomorrow|next)\b", low)
        return "leave_apply" if _has(r"\bapply\b", low) or dated else "leave_balance"
    return "unknown"


def detect_target(text: str) -> str | None:
    """Which screen a "take me to ..." message is about."""
    low = text.lower()
    if _has(r"absen|exemption", low):
        return "absence_request"
    if _has(r"missing attendance|attendance (?:request|correction)|regulari[sz]", low):
        return "attendance_request"
    if _has(r"holiday", low):
        return "holidays"
    if _has(r"leave|day off|balance", low):
        return "leave_request"
    if _has(r"profile|my info|my details|designation", low):
        return "profile"
    if _has(r"letter", low):
        return "letters"
    if _has(r"help ?desk|ticket|raise an issue|complaint", low):
        return "help_desk"
    if _has(r"attendance|present|punch|history", low):
        return "attendance"
    return None


def detect_duration(text: str) -> str | None:
    low = text.lower()
    if _has(r"\bhalf[\s-]*day\b|\b1/2\s*day\b", low):
        return "Half Day"
    if _has(r"\bquarter[\s-]*day\b|\b1/4\s*day\b", low):
        return "Quarter Day"
    if _has(r"\bfull[\s-]*day\b", low):
        return "Full Day"
    return None


def detect_status(text: str) -> str | None:
    low = text.lower()
    for word, status in (("pending", "Pending"), ("waiting", "Pending"), ("approved", "Approved"), ("rejected", "Rejected"), ("declined", "Rejected"), ("cancelled", "Cancelled"), ("canceled", "Cancelled")):
        if word in low:
            return status
    return None


SINGLE_DAY = re.compile(r"\b(?:just|only|same|single)\b|\b(?:that|this)\s+day\b|\b(?:one|1|a)\s+day\b", re.I)
_REASON = re.compile(r"(?:\b(?:because|since|due to|reason(?:\s+is|\s*:)?|as\s+i|as\s+my|as\s+there|for\s+(?:a|an|my|the)\s+\w+)\b)\s*(.+)$", re.I)
_REASON_LABEL = re.compile(r"^\s*(?:reason|because|the reason is|change (?:the )?reason to|set (?:the )?reason to|reason to)\s*[:\-]?\s*(.+)$", re.I)


def detect_reason(text: str) -> str | None:
    """A reason the person gave in the same message ("... because I have a fever"); a bare answer to "what is the reason?" is handled by the agent."""
    label = _REASON_LABEL.match(text)
    if label:
        return clean_text(label[1], MAX_REASON) or None
    found = _REASON.search(text)
    if found and len(found[1].strip()) >= 3:
        return clean_text(found[0] if found[0].lower().startswith("for ") else found[1], MAX_REASON)
    return None


def match_leave_type(text: str, names: list[str]) -> tuple[str | None, list[str]]:
    """The leave type the text names among `names`: (the one match, all matches). "sick" matches "Sick Leave"; two types that both fit are a question back."""
    low = re.sub(r"[^a-z0-9 ]+", " ", text.lower())
    words = set(low.split())
    hits: list[str] = []
    for name in names:
        tokens = [t for t in re.sub(r"[^a-z0-9 ]+", " ", name.lower()).split() if t not in ("leave", "leaves", "of", "the")]
        if tokens and all(t in words or (len(t) > 4 and any(w.startswith(t[:5]) for w in words)) for t in tokens):
            hits.append(name)
    if len(hits) > 1:
        exact = [n for n in hits if n.lower() in low]
        hits = exact or hits
    return (hits[0] if len(hits) == 1 else None), hits


def interpret(text: str, leave_types: list[str] | None = None, now: date | None = None, force_intent: Intent | None = None) -> Interpretation:
    """The rule-based reading of one message. `force_intent` reads the fields for a flow already under way (an answer such as "Monday" has no intent of its own)."""
    text = clean_text(text)
    intent = force_intent or detect_intent(text)
    out = Interpretation(intent=intent)
    direction: Literal["future", "past"] = "future" if intent in ("leave_apply", "holidays") else "past"
    found = parse_dates(text, now, direction)
    if intent in ("leave_apply", "leave_status", "leave_balance"):
        out.duration = detect_duration(text)  # type: ignore[assignment]
        if leave_types:
            out.leave_type = match_leave_type(text, leave_types)[0]
        if len(found.dates) >= 2:
            out.from_date, out.to_date = min(found.dates), max(found.dates)
        elif len(found.dates) == 1:
            out.from_date = found.dates[0]  # no end date unless the person gave one: the assistant asks
            out.single_day = True if (SINGLE_DAY.search(text) or out.duration in ("Half Day", "Quarter Day")) else None
        count = re.search(r"\b(\d{1,3})[\s-]+(?:working\s+)?days?\b", text.lower())
        if intent == "leave_apply" and count and out.duration is None and 2 <= int(count[1]) <= 365 and len(found.dates) < 2:
            out.days = int(count[1])
            if found.dates:
                out.to_date = working_days_after(found.dates[0], out.days)
        out.reason = detect_reason(text)
        if intent == "leave_apply" and out.from_date is None:
            out.week_start, out.ambiguous = found.week_start, found.ambiguous
        if intent == "leave_status":
            out.status_filter = detect_status(text)  # type: ignore[assignment]
    elif intent in ("missing_attendance", "absence"):
        if found.dates:
            out.day = found.dates[0]
        else:
            out.week_start, out.ambiguous = found.week_start, found.ambiguous
        out.reason = detect_reason(text)
        if intent == "missing_attendance":
            times = parse_times(text)
            out.in_time, out.out_time = times.in_time, times.out_time
            if times.ambiguous and not (times.in_time or times.out_time):
                out.ambiguous = f"{times.ambiguous[0]}"
    elif intent in ("attendance_view", "attendance_history", "holidays"):
        if found.dates:
            out.day = found.dates[0]
        month = re.search(rf"\b({_MON})\b(?:\s+(\d{{4}}))?", text.lower())
        if month and not re.search(rf"\b({_MON})\b\s+\d{{1,2}}\b", text.lower()):
            year = int(month[2]) if month[2] else (now or today()).year
            if not month[2] and MONTHS[month[1]] > (now or today()).month:
                year -= 1
            out.month = f"{year:04d}-{MONTHS[month[1]]:02d}"
        elif re.search(r"last month|previous month", text.lower()):
            first = (now or today()).replace(day=1) - timedelta(days=1)
            out.month = first.strftime("%Y-%m")
    elif intent == "navigate":
        out.target = detect_target(text)  # type: ignore[assignment]
    return out
