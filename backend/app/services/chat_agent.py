"""HR Assistant, the conversation: what to say next and when anything may be filed.

One conversation per login, kept on the server (``chat_sessions``): recent messages, the request being collected (``draft``) and the one action
waiting for a yes (``pending``). Nothing the browser sends is trusted for authority: it sends words, or the id and digest of a summary the server
made. The employee, the permissions and the parameters of every action come from the login and from the server's own state.

Lifecycle of a write: intent -> collect (one question at a time) -> validate (the real request rules) -> preview (a summary) -> confirm (a button
or the word "yes", bound to this action id and the digest of its exact values) -> authorize (permission checked again) -> execute (the form's own
operation) -> verify (the saved row is read back) -> respond (the real reference and status). A changed detail makes a new action id; a cancel or
an expiry (15 minutes) ends it; a repeated confirm returns the first result and never files a second request.

Chats are deleted after ``chat_retention_hours`` (24 by default). Message text is not written to the audit log.
"""

from __future__ import annotations

import logging
import re
import threading
import time
import uuid
from datetime import date, timedelta
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.config import get_settings
from app.models import ChatSession, Employee, User
from app.schemas.chat import (
    AiStatus, ChatMessageOut, ChatSessionOut, ChatTurnOut, DatePickerBlock, DetailsBlock, NavigationBlock, NoticeBlock, QuickAction,
    QuickOption, QuickRepliesBlock, ResultBlock, Row, SummaryBlock, TableBlock,
)
from app.services import access, audit, chat_ai, chat_nav, chat_nlu, chat_tools
from app.services.chat_tools import NotAllowed, ToolRefusal

log = logging.getLogger("inoviohcm.chat")

WELCOME = ("Hello! I'm your HR Assistant. I can help you navigate HRCM, check your attendance, apply for leave, submit missing attendance requests, "
           "and complete other employee tasks. What would you like to do today?")
REFUSAL = "I'm sorry, I can only assist with employee-level functions available to your account. This action requires additional permissions."
FAILED = "Something went wrong on my side, so nothing was changed. Please try again in a moment."
AI_DOWN = "AI understanding is unavailable right now, so I'm using basic understanding. Short, direct messages work best."
NO_AI = "AI understanding is not set up, so I'm using basic understanding. Short, direct messages work best."
QUICK_TEXTS = {t.lower().rstrip(".!") for t in (
    "Where can I view my attendance?", "Apply for leave.", "Apply for missing attendance.", "Submit an absence request.", "Show me my leave balance.",
    "Check my leave application status.", "Show me my attendance history.", "Where can I view my profile?", "Where can I check my upcoming holidays?", "What can you help me with?")}
PENDING_MINUTES = 15
MAX_MESSAGES = 40
MAX_SEEN = 12

# What each flow is called, the tool it files with, its request page and the order its fields are collected in.
FLOWS: dict[str, dict[str, Any]] = {
    "leave": {"intent": "leave_apply", "tool": "create_my_leave_request", "nav": "leave_request", "noun": "leave request", "order": ["leave_type", "from_date", "reason"]},
    "missing": {"intent": "missing_attendance", "tool": "create_my_missing_attendance_request", "nav": "attendance_request", "noun": "missing attendance request",
                "order": ["day", "in_time", "out_time", "reason"]},
    "absence": {"intent": "absence", "tool": "create_my_absence_request", "nav": "absence_request", "noun": "absence request", "order": ["day", "reason"]},
}
FLOW_OF_INTENT = {flow["intent"]: name for name, flow in FLOWS.items()}


class Reply:
    def __init__(self, text: str, blocks: list | None = None, ai: str = "rules", note: str = "") -> None:
        self.text, self.blocks, self.ai, self.note = text, blocks or [], ai, note


# ---------------------------------------------------------------------------------------------------------------- rate limit

_hits: dict[tuple[int, str], list[float]] = {}
_guard = threading.Lock()
LIMITS = {"message": (30, 300), "action": (15, 300)}  # (calls, seconds) per login


def check_rate(user: User, kind: str) -> None:
    calls, window = LIMITS[kind]
    now = time.monotonic()
    with _guard:
        recent = [stamp for stamp in _hits.get((user.id, kind), []) if now - stamp < window]
        if len(recent) >= calls:
            _hits[(user.id, kind)] = recent
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "You are sending messages too quickly. Please wait a moment and try again.")
        recent.append(now)
        _hits[(user.id, kind)] = recent


# ---------------------------------------------------------------------------------------------------------------- state

def _fresh() -> dict[str, Any]:
    return {"v": 1, "touched": time.time(), "messages": [], "draft": None, "pending": None, "seen": {}, "ai_down": False}


_last_purge = 0.0


def _purge(db: Session) -> None:
    """Chats older than the retention time are deleted (at most every ten minutes)."""
    global _last_purge
    now = time.time()
    if now - _last_purge < 600:
        return
    _last_purge = now
    limit = now - get_settings().chat_retention_hours * 3600
    for row in db.scalars(select(ChatSession)):
        if float((row.state or {}).get("touched", 0)) < limit:
            db.delete(row)


def load(db: Session, user: User) -> tuple[ChatSession, dict[str, Any]]:
    _purge(db)
    row = db.scalar(select(ChatSession).where(ChatSession.user_id == user.id).with_for_update())
    stale = time.time() - get_settings().chat_retention_hours * 3600
    if row is None or float((row.state or {}).get("touched", 0)) < stale:
        if row is None:
            row = ChatSession(user_id=user.id, state=_fresh())
            db.add(row)
        else:
            row.state = _fresh()
        db.flush()
    return row, dict(row.state)


def save(row: ChatSession, state: dict[str, Any]) -> None:
    state["touched"] = time.time()
    state["messages"] = state["messages"][-MAX_MESSAGES:]
    row.state = state
    flag_modified(row, "state")


def _say(state: dict[str, Any], role: str, text: str, blocks: list | None = None) -> dict[str, Any]:
    message = {"id": uuid.uuid4().hex[:12], "role": role, "text": text[:2000], "blocks": [b.model_dump(mode="json") for b in (blocks or [])], "at": chat_nlu.local_now().isoformat(timespec="seconds")}
    state["messages"].append(message)
    return message


def _mark_summaries(state: dict[str, Any], action_id: str, new_state: str) -> None:
    for message in state["messages"]:
        for block in message.get("blocks", []):
            if block.get("type") == "summary" and block.get("action_id") == action_id and block.get("state") == "awaiting_confirmation":
                block["state"] = new_state


def _out(message: dict[str, Any]) -> ChatMessageOut:
    return ChatMessageOut.model_validate(message)


# ---------------------------------------------------------------------------------------------------------------- capabilities

def _employee(db: Session, user: User) -> Employee | None:
    return db.get(Employee, user.employee_id) if user.employee_id else None


def _can(user: User, tool: str) -> bool:
    spec = chat_tools.TOOLS[tool]
    return not spec.permission or access.allows(user, spec.permission)


def quick_actions(user: User) -> list[QuickAction]:
    """Only things this person can really do now: each needs the tool's permission, and an employee record linked to the login."""
    linked = user.employee_id is not None
    items = [
        ("Where can I view my attendance?", linked and chat_nav.available(user, "attendance") is not None),
        ("Apply for leave.", linked and _can(user, "create_my_leave_request")),
        ("Apply for missing attendance.", linked and _can(user, "create_my_missing_attendance_request")),
        ("Submit an absence request.", linked and _can(user, "create_my_absence_request")),
        ("Show me my leave balance.", linked and _can(user, "get_my_leave_balance")),
        ("Check my leave application status.", linked and _can(user, "get_my_leave_requests")),
        ("Show me my attendance history.", linked and _can(user, "get_my_attendance_history")),
        ("Where can I view my profile?", linked and chat_nav.available(user, "profile") is not None),
        ("Where can I check my upcoming holidays?", linked and _can(user, "get_my_holidays")),
        ("What can you help me with?", True),
    ]
    return [QuickAction(label=label, text=label) for label, ok in items if ok]


def ai_status(state: dict[str, Any] | None = None) -> AiStatus:
    if not chat_ai.enabled():
        return AiStatus(mode="rules", note=NO_AI)
    if state and state.get("ai_down"):
        return AiStatus(mode="rules", note=AI_DOWN)
    return AiStatus(mode="ai")


def session_view(db: Session, user: User) -> ChatSessionOut:
    row, state = load(db, user)
    save(row, state)
    db.commit()
    return ChatSessionOut(messages=[_out(m) for m in state["messages"]], welcome=WELCOME, quick_actions=quick_actions(user), ai=ai_status(state),
                          retention_hours=get_settings().chat_retention_hours)


def reset(db: Session, user: User) -> ChatSessionOut:
    row, _ = load(db, user)
    row.state = _fresh()
    flag_modified(row, "state")
    db.commit()
    return session_view(db, user)


# ---------------------------------------------------------------------------------------------------------------- understanding

def _understand(db: Session, user: User, state: dict[str, Any], text: str, names: list[str], flow: str | None) -> tuple[chat_nlu.Interpretation, str, str]:
    """(reading of the message, "ai" | "rules", note). The model is asked only when the rules are unsure or the message is a long request, and
    its answer is merged under the rules' own dates and times."""
    rules = chat_nlu.interpret(text, names)
    note = ""
    if not chat_ai.enabled():
        return rules, "rules", NO_AI
    if rules.intent in ("confirm", "cancel", "greet", "help", "out_of_scope") or (rules.intent != "unknown" and len(text.split()) <= 6):
        return rules, "ai" if not state.get("ai_down") else "rules", ""
    today = chat_nlu.today()
    context = {
        "today": today.isoformat(), "weekday": today.strftime("%A"), "timezone": get_settings().app_timezone, "leave_types": names,
        "draft": {"flow": flow, "has": sorted(k for k, v in (state.get("draft") or {}).get("f", {}).items() if v not in (None, ""))} if flow else None,
        "recent": [{"role": m["role"], "text": m["text"][:200]} for m in state["messages"][-4:]],
        "user_message": text,
    }
    try:
        model = chat_ai.interpret(context)
    except chat_ai.AIError:
        state["ai_down"] = True
        return rules, "rules", AI_DOWN
    state["ai_down"] = False
    merged = rules.model_copy()
    if rules.intent == "unknown" or (model.intent not in ("unknown", rules.intent)):
        merged.intent = model.intent
    for name in ("leave_type", "from_date", "to_date", "day", "month", "duration", "reason", "in_time", "out_time", "status_filter", "target"):
        if getattr(merged, name) is None and getattr(model, name) is not None:
            setattr(merged, name, getattr(model, name))
    if merged.leave_type and names:
        match = chat_nlu.match_leave_type(merged.leave_type, names)[0]
        merged.leave_type = match
    return merged, "ai", note


# ---------------------------------------------------------------------------------------------------------------- blocks and replies

def _nav(user: User, *keys: str) -> list[NavigationBlock]:
    return [b for key in keys if (b := chat_nav.block(user, key)) is not None]


def _reply_for(result: chat_tools.ToolResult, user: User) -> Reply:
    blocks: list = []
    if result.rows:
        blocks.append(DetailsBlock(rows=[Row(label=a, value=b) for a, b in result.rows]))
    if result.table:
        title, columns, rows = result.table
        blocks.append(TableBlock(title=title, columns=columns, rows=rows))
    blocks.extend(_nav(user, *result.nav))
    return Reply(result.text, blocks)


def _week_buttons(start: date, limit: date | None = None) -> QuickRepliesBlock:
    days = [start + timedelta(days=i) for i in range(5) if limit is None or start + timedelta(days=i) <= limit]
    return QuickRepliesBlock(options=[QuickOption(label=f"{d:%a} {d.day} {d:%b}", text=d.isoformat()) for d in days])


def _suggestions(user: User) -> QuickRepliesBlock | None:
    options = [QuickOption(label=a.label.rstrip(".?"), text=a.text) for a in quick_actions(user) if a.text != "What can you help me with?"][:6]
    return QuickRepliesBlock(options=options) if options else None


def _refuse(db: Session, user: User, kind: str) -> Reply:
    audit.record(db, user, "chat_refused", "chat", "", {"kind": kind})
    blocks = [b for b in [_suggestions(user)] if b]
    return Reply(REFUSAL, blocks)


def _help(user: User) -> Reply:
    lines = ["Here is what I can do for you:"]
    if user.employee_id:
        if _can(user, "get_my_attendance"):
            lines.append("• Show your attendance, attendance history and missing days.")
        if _can(user, "get_my_leave_balance"):
            lines.append("• Show your leave balance and the status of your leave, attendance and absence requests.")
        if _can(user, "create_my_leave_request"):
            lines.append("• Apply for leave, submit a missing attendance request or an absence request. I ask for what is missing and you confirm before anything is sent.")
        lines.append("• Show your profile details and upcoming holidays, and take you to the right page.")
    lines.append("I can't help with other people's data, approvals, payroll, or settings.")
    blocks = [b for b in [_suggestions(user)] if b]
    return Reply("\n".join(lines), blocks)


# ---------------------------------------------------------------------------------------------------------------- flows: collecting

def _params(flow: str, f: dict[str, Any]) -> dict[str, Any]:
    if flow == "leave":
        return {"leave_type": f.get("leave_type"), "from_date": f.get("from_date"), "to_date": f.get("to_date") or f.get("from_date"), "duration": f.get("duration") or "Full Day", "reason": f.get("reason")}
    if flow == "missing":
        return {"day": f.get("day"), "in_time": f.get("in_time"), "out_time": f.get("out_time"), "out_next_day": bool(f.get("out_next_day")), "reason": f.get("reason")}
    return {"day": f.get("day"), "reason": f.get("reason") or ""}


def _apply(draft: dict[str, Any], flow: str, interp: chat_nlu.Interpretation) -> bool:
    """Put what the message said into the draft; True when anything changed."""
    f, before = draft["f"], dict(draft["f"])
    if flow == "leave":
        if interp.leave_type:
            f["leave_type"] = interp.leave_type
        if interp.from_date:
            f["from_date"] = interp.from_date.isoformat()
            f.pop("to_date", None)  # a new start date needs its own end date, unless it is one day
        if interp.to_date:
            f["to_date"] = interp.to_date.isoformat()
        if interp.single_day:
            draft["single"] = True
        if interp.days:
            draft["days"] = interp.days  # "15 days" said before a date: the end date follows from the start date
        if interp.duration:
            f["duration"] = interp.duration
    else:
        if interp.day:
            f["day"] = interp.day.isoformat()
            if flow == "missing":
                draft["prefilled"] = False
        if flow == "missing":
            if interp.in_time:
                f["in_time"] = interp.in_time
            if interp.out_time:
                f["out_time"] = interp.out_time
                f.pop("out_next_day", None)
    if interp.reason:
        f["reason"] = interp.reason
    return f != before


_CHANGE = [
    (re.compile(r"\b(dates?|day|when)\b", re.I), ["from_date", "to_date", "day"]),
    (re.compile(r"\b(leave )?type\b", re.I), ["leave_type"]),
    (re.compile(r"\breason\b", re.I), ["reason"]),
    (re.compile(r"\b(in|out|check[\s-]*in|check[\s-]*out)\s*time|\btimes?\b", re.I), ["in_time", "out_time", "out_next_day"]),
]
_CHANGE_VERB = re.compile(r"^\s*(?:i want to |let me |please )?(?:change|edit|update|fix|correct|redo)\b", re.I)


def _wants_change(draft: dict[str, Any], flow: str, text: str, names: list[str]) -> bool:
    """"Change the dates" and similar: forget that field, take the new value when the message has one ("change the reason to wedding"), else ask again. True when something was cleared."""
    if not _CHANGE_VERB.match(text):
        return False
    cleared = False
    for pattern, fields in _CHANGE:
        if pattern.search(text):
            for name in fields:
                if draft["f"].pop(name, None) is not None:
                    cleared = True
    if cleared:
        draft["asked"] = [a for a in draft.get("asked", []) if a in draft["f"]]
        _apply(draft, flow, chat_nlu.interpret(text, names, force_intent=FLOWS[flow]["intent"]))
    return cleared


def _answer(flow: str, awaiting: str, text: str, names: list[str], fields: dict[str, Any] | None = None) -> chat_nlu.Interpretation | None:
    """Read `text` as the answer to the question about `awaiting`; None when it does not answer it."""
    if awaiting == "reason":
        return chat_nlu.Interpretation(reason=chat_nlu.clean_text(text, chat_nlu.MAX_REASON) or None) if len(chat_nlu.clean_text(text)) >= 3 else None
    if awaiting == "to_date":
        if chat_nlu.SINGLE_DAY.search(text):
            return chat_nlu.Interpretation(single_day=True)
        count = re.search(r"\b(\d{1,2})\s+(?:working\s+)?days?\b", text.lower())
        start = chat_nlu.parse_dates((fields or {}).get("from_date", ""), None, "future").dates
        if count and start and int(count[1]) >= 1:
            return chat_nlu.Interpretation(to_date=chat_nlu.working_days_after(start[0], int(count[1])))
        dates = chat_nlu.parse_dates(text, None, "future").dates
        return chat_nlu.Interpretation(to_date=dates[-1]) if dates else None
    forced = chat_nlu.interpret(text, names, force_intent=FLOWS[flow]["intent"])
    low = text.lower()
    if awaiting == "leave_type":
        return forced if forced.leave_type else None
    if awaiting in ("from_date", "day"):
        return forced if (forced.from_date or forced.day) else None
    if awaiting in ("in_time", "out_time"):
        times = chat_nlu.parse_times(text)
        single = times.in_time or times.out_time or (times.unlabelled[0] if times.unlabelled else None)
        if forced.in_time or forced.out_time or single:
            if not (forced.in_time or forced.out_time):
                setattr(forced, awaiting, single)
            elif awaiting == "out_time" and forced.in_time and not forced.out_time:
                forced.out_time, forced.in_time = forced.in_time, None  # one time given for the out question
            return forced
        return None
    return None


def _ask(db: Session, user: User, state: dict[str, Any], draft: dict[str, Any], names: list[str]) -> Reply:
    """The next question of the flow, or the preview when nothing is missing."""
    flow, f = draft["flow"], draft["f"]
    spec = FLOWS[flow]
    me = _employee(db, user)
    today = chat_nlu.today()
    draft["awaiting"] = None
    if flow == "leave":
        if not f.get("leave_type"):
            if not names:
                return Reply("No leave types are set up yet. Please ask HR.")
            lines = {line.leave_type: line.available for line in chat_tools.leave.summary(db, me.id, today)} if me else {}
            ordered = sorted(names, key=lambda n: (n not in lines, names.index(n)))
            draft["awaiting"] = "leave_type"
            options = [QuickOption(label=f"{n} ({chat_tools._num(lines[n])} left)" if n in lines else n, text=n) for n in ordered[:12]]
            return Reply("Which type of leave would you like to apply for?", [QuickRepliesBlock(options=options)])
        if not f.get("from_date"):
            draft["awaiting"] = "from_date"
            blocks: list = [DatePickerBlock(label="Leave from", min=today.isoformat())]
            if draft.get("week"):
                blocks = [_week_buttons(date.fromisoformat(draft["week"]))]
                return Reply("Which day next week do you need off? Pick one, or type a range such as \"Mon to Wed\".", blocks)
            return Reply("Which date do you need leave from? Pick a date, or type a range such as \"3 Nov to 5 Nov\".", blocks)
        if draft.get("single") or f.get("duration") in ("Half Day", "Quarter Day"):
            f.setdefault("to_date", f["from_date"])
        elif draft.get("days") and not f.get("to_date"):
            f["to_date"] = chat_nlu.working_days_after(date.fromisoformat(f["from_date"]), int(draft["days"])).isoformat()
        if f.get("to_date") and f["to_date"] < f["from_date"]:
            f.pop("to_date")
            draft["awaiting"] = "to_date"
            return Reply("The end date cannot be before the start date. Until which date?", [QuickRepliesBlock(options=[QuickOption(label="Just this day", text="Just this day")]), DatePickerBlock(label="Leave until", min=f["from_date"])])
        if not f.get("to_date"):
            draft["awaiting"] = "to_date"
            return Reply("Until which date? Pick the last day of your leave, choose Just this day, or say how many days, for example \"2 days\".",
                         [QuickRepliesBlock(options=[QuickOption(label="Just this day", text="Just this day")]), DatePickerBlock(label="Leave until", min=f["from_date"])])
        if not f.get("reason"):
            draft["awaiting"] = "reason"
            return Reply("What is the reason for your leave?")
    elif flow == "missing":
        if not f.get("day"):
            draft["awaiting"] = "day"
            if draft.get("week"):
                return Reply("Which day did you miss? Pick one.", [_week_buttons(date.fromisoformat(draft["week"]), today)])
            return Reply("Which date did you miss marking your attendance? Pick a date, or say something like \"yesterday\".", [DatePickerBlock(label="Attendance date", max=today.isoformat())])
        day = date.fromisoformat(f["day"])
        prefill = ""
        if me and not draft.get("prefilled"):
            draft["prefilled"] = True
            _status, _flags, time_in, time_out = chat_tools.day_status(db, me, day)
            if time_in and not f.get("in_time"):
                f["in_time"] = time_in
            if time_out and not f.get("out_time"):
                f["out_time"] = time_out
            if time_in or time_out:
                prefill = (f"Your record for {chat_tools._show(day)} shows In {chat_tools._clock(time_in)} and Out {chat_tools._clock(time_out)}. "
                           "I'll keep the time that is there and ask for the other. ")
        if not f.get("in_time"):
            draft["awaiting"] = "in_time"
            return Reply(f"{prefill}What time did you check in on {chat_tools._show(day)}? For example 9:00 AM.")
        if not f.get("out_time"):
            draft["awaiting"] = "out_time"
            return Reply(f"{prefill}What time did you check out on {chat_tools._show(day)}? For example 6:00 PM.")
        if f["out_time"] <= f["in_time"] and "out_next_day" not in f:
            if me and chat_tools.planned_overnight(db, me, day):
                f["out_next_day"] = True
            else:
                draft["awaiting"] = "out_next_day"
                return Reply(f"Your out time ({chat_tools._clock(f['out_time'])}) is not after your in time ({chat_tools._clock(f['in_time'])}). Did you finish on the next day (a night shift)?",
                             [QuickRepliesBlock(options=[QuickOption(label="Yes, next day", text="Yes, next day"), QuickOption(label="No, re-enter the times", text="No")])])
        if not f.get("reason"):
            draft["awaiting"] = "reason"
            return Reply("What is the reason, for example \"forgot to punch\" or \"biometric not working\"?")
    else:  # absence
        if not f.get("day"):
            draft["awaiting"] = "day"
            if draft.get("week"):
                return Reply("Which day were you absent? Pick one.", [_week_buttons(date.fromisoformat(draft["week"]), today)])
            return Reply("Which date were you absent? Pick a date, or say something like \"last Monday\".", [DatePickerBlock(label="Absent on", max=today.isoformat())])
        if "reason" not in f and "reason" not in draft.get("asked", []):
            draft["asked"] = [*draft.get("asked", []), "reason"]
            draft["awaiting"] = "reason"
            return Reply("Would you like to add a reason? Type it, or choose Skip.", [QuickRepliesBlock(options=[QuickOption(label="Skip", text="Skip")])])
    return _preview(db, user, state, draft, names)


def _preview(db: Session, user: User, state: dict[str, Any], draft: dict[str, Any], names: list[str]) -> Reply:
    flow, spec = draft["flow"], FLOWS[draft["flow"]]
    try:
        prepared = chat_tools.prepare_write(spec["tool"], db, user, _params(flow, draft["f"]))
    except NotAllowed:
        return _refuse(db, user, "write")
    except ToolRefusal as problem:
        return _invalid(user, draft, str(problem))
    old = state.get("pending")
    if old and old.get("status") == "awaiting_confirmation":
        old["status"] = "superseded"
        _mark_summaries(state, old["id"], "superseded")
    action_id = uuid.uuid4().hex[:16]
    state["pending"] = {"id": action_id, "flow": flow, "f": dict(draft["f"]), "digest": prepared.digest, "status": "awaiting_confirmation",
                        "expires": time.time() + PENDING_MINUTES * 60}
    block = SummaryBlock(title=prepared.title, rows=[Row(label=a, value=b) for a, b in prepared.rows], warnings=prepared.warnings, action_id=action_id, digest=prepared.digest)
    return Reply(f"Please check the details. Nothing is sent until you confirm. To change something, just tell me (for example \"make it 5 Nov\" or \"change the reason\").", [block])


def _invalid(user: User, draft: dict[str, Any], message: str) -> Reply:
    """The real rules refused the request: say why, and let the person change it."""
    flow = draft["flow"]
    if flow == "leave":
        options = [QuickOption(label="Change the dates", text="Change the dates"), QuickOption(label="Change the leave type", text="Change the leave type")]
    elif flow == "missing":
        options = [QuickOption(label="Change the date", text="Change the date"), QuickOption(label="Change the times", text="Change the times")]
    else:
        options = [QuickOption(label="Change the date", text="Change the date")]
    options.append(QuickOption(label="Cancel", text="Cancel"))
    return Reply(f"I can't submit this yet: {message}", [QuickRepliesBlock(options=options)])


def _start(db: Session, user: User, state: dict[str, Any], flow: str, interp: chat_nlu.Interpretation, names: list[str]) -> Reply:
    old = state.get("pending")
    notice = ""
    if old and old.get("status") == "awaiting_confirmation":
        old["status"] = "superseded"
        _mark_summaries(state, old["id"], "superseded")
        notice = "I've dropped the earlier request that was waiting for confirmation. "
    spec_tool = FLOWS[flow]["tool"]
    if not _can(user, spec_tool):
        return _refuse(db, user, "write")
    if not user.employee_id:
        return Reply("Your login is not linked to an employee record, so I can't file requests for you. Please ask HR to link it.")
    draft: dict[str, Any] = {"flow": flow, "f": {}, "awaiting": None, "asked": [], "week": interp.week_start.isoformat() if interp.week_start else None}
    state["draft"] = draft
    _apply(draft, flow, interp)
    reply = _ask(db, user, state, draft, names)
    reply.text = notice + reply.text
    return reply


# ---------------------------------------------------------------------------------------------------------------- reads

def _read(db: Session, user: User, state: dict[str, Any], interp: chat_nlu.Interpretation, text: str) -> Reply:
    intent = interp.intent
    low = text.lower()
    try:
        if intent == "leave_balance":
            result = chat_tools.run_read("get_my_leave_balance", db, user, {"leave_type": interp.leave_type})
        elif intent == "leave_status":
            tool = "get_my_absence_requests" if re.search(r"absen|exemption", low) else "get_my_attendance_requests" if re.search(r"attendance|punch", low) else "get_my_leave_requests"
            result = chat_tools.run_read(tool, db, user, {"status": interp.status_filter})
        elif intent == "attendance_view":
            result = chat_tools.run_read("get_my_attendance", db, user, {"day": interp.day, "month": interp.month})
        elif intent == "attendance_history":
            result = chat_tools.run_read("get_my_attendance_history", db, user, {"month": interp.month})
        elif intent == "profile":
            result = chat_tools.run_read("get_my_profile", db, user, {})
        elif intent == "holidays":
            result = chat_tools.run_read("get_my_holidays", db, user, {})
        elif intent == "navigate":
            if interp.target in ("holidays",):
                result = chat_tools.run_read("get_my_holidays", db, user, {})
            elif interp.target:
                button = chat_nav.block(user, interp.target)
                if button is None:
                    return _refuse(db, user, "navigate")
                return Reply(chat_nav.TARGETS[interp.target].about or "Sure, here is the page.", [button])
            else:
                blocks = [b for b in [_suggestions(user)] if b]
                return Reply("Which page do you need? I can take you to your attendance, requests or profile.", blocks)
        else:
            return Reply("I'm not sure what you need. " + "What would you like to do?", [b for b in [_suggestions(user)] if b])
    except NotAllowed:
        return _refuse(db, user, "read")
    except ToolRefusal as problem:
        return Reply(str(problem), [NoticeBlock(level="warn", text=str(problem))])
    return _reply_for(result, user)


# ---------------------------------------------------------------------------------------------------------------- confirming

def _result_block(user: User, flow: str, sub: chat_tools.Submitted) -> ResultBlock:
    nav = chat_nav.block(user, FLOWS[flow]["nav"], "See my requests")
    if sub.status == "Pending":
        title, status_text = "Submitted, awaiting approval", "Pending" + (f", waiting for approval by {sub.route}" if sub.route else "")
    else:
        title, status_text = f"Submitted, status {sub.status}", sub.status
    return ResultBlock(status="submitted", title=title, rows=[Row(label="Reference", value=sub.reference), Row(label="Status", value=status_text)], reference=sub.reference, navigation=nav)


def _done(state: dict[str, Any], pending: dict[str, Any], status_name: str, block: ResultBlock) -> None:
    pending["status"] = status_name
    pending["result"] = block.model_dump(mode="json")
    _mark_summaries(state, pending["id"], "submitted" if status_name == "submitted" else "failed" if status_name in ("failed", "rejected") else "unknown")


def confirm(db: Session, user: User, action_id: str, digest: str = "") -> ChatTurnOut:
    """Authorize, execute and verify the pending action `action_id` of this login, once."""
    row, state = load(db, user)
    pending = state.get("pending")
    if not pending or pending.get("id") != action_id:
        reply = Reply("That confirmation is no longer valid, so nothing was sent. Tell me what you need and I will prepare it again.", [NoticeBlock(level="warn", text="Nothing was submitted.")])
    else:
        reply = _execute(db, user, state, pending, digest)
    return _finish(db, row, state, user, None, reply)


def _execute(db: Session, user: User, state: dict[str, Any], pending: dict[str, Any], digest: str) -> Reply:
    flow = pending["flow"]
    if pending["status"] == "submitted":  # a second press or a retry: the first result again
        block = ResultBlock.model_validate(pending["result"])
        return Reply("This request was already submitted; I have not sent it again.", [block])
    if pending["status"] in ("cancelled", "superseded", "expired"):
        return Reply(f"That request was {pending['status']}, so nothing was sent.", [NoticeBlock(level="warn", text="Nothing was submitted.")])
    if digest and digest != pending["digest"]:
        return Reply("The details changed after that summary, so nothing was sent. Please review the latest summary.", [NoticeBlock(level="warn", text="Nothing was submitted.")])
    if time.time() > pending["expires"]:
        pending["status"] = "expired"
        _mark_summaries(state, pending["id"], "expired")
        return Reply(f"That confirmation expired after {PENDING_MINUTES} minutes, so nothing was sent. Tell me again and I will prepare it.", [NoticeBlock(level="warn", text="Nothing was submitted.")])
    spec = FLOWS[flow]
    try:
        prepared = chat_tools.prepare_write(spec["tool"], db, user, _params(flow, pending["f"]))  # validated again, against today's balance and requests
    except NotAllowed:
        return _refuse(db, user, "write")
    except ToolRefusal as problem:
        block = ResultBlock(status="rejected", title="Not submitted", rows=[Row(label="Why", value=str(problem))])
        _done(state, pending, "rejected", block)
        return Reply(f"I couldn't submit it: {problem}", [block])
    if prepared.digest != pending["digest"]:
        draft = {"flow": flow, "f": dict(pending["f"]), "awaiting": None, "asked": ["reason"]}
        state["draft"] = draft
        pending["status"] = "superseded"
        _mark_summaries(state, pending["id"], "superseded")
        reply = _preview(db, user, state, draft, [])
        reply.text = "Something changed since that summary (for example your balance), so I did not send it. Please review the new summary. " + reply.text
        return reply
    try:
        sub = chat_tools.submit(db, user, prepared, pending["id"])
    except NotAllowed:
        return _refuse(db, user, "write")
    except ToolRefusal as problem:
        block = ResultBlock(status="rejected", title="Not submitted", rows=[Row(label="Why", value=str(problem))])
        _done(state, pending, "rejected", block)
        return Reply(f"I couldn't submit it: {problem}", [block])
    except Exception:  # noqa: BLE001  (an unexpected failure: find out what really happened before saying anything)
        log.exception("chat submit failed")
        db.rollback()
        checked = False
        try:
            existing = chat_tools.find_submitted(db, user, spec_screen(flow), pending["id"])
            sub = chat_tools._submitted(existing, spec_screen(flow), True) if existing is not None else None
            checked = True
        except Exception:  # noqa: BLE001  (even the check failed: the outcome is not known)
            db.rollback()
            sub = None
        if sub is None and checked:
            block = ResultBlock(status="failed", title="Not submitted", rows=[Row(label="Why", value="The request could not be saved. Nothing was filed.")], action_id=pending["id"], digest=pending["digest"])
            pending["status"] = "failed"
            _mark_summaries(state, pending["id"], "failed")
            return Reply("The request could not be saved, and I checked that nothing was filed. You can try again.", [block])
        if sub is None:
            block = ResultBlock(status="unknown", title="Not sure if it was submitted", rows=[Row(label="Next step", value="Check your requests page before trying again.")], action_id=pending["id"], digest=pending["digest"],
                                navigation=chat_nav.block(user, spec["nav"], "Check my requests"))
            pending["status"] = "unknown"
            _mark_summaries(state, pending["id"], "unknown")
            return Reply("I couldn't confirm whether the request was submitted. Please check your requests before trying again. If you press Try again I will look first, and never file it twice.", [block])
    block = _result_block(user, flow, sub)
    _done(state, pending, "submitted", block)
    state["draft"] = None
    audit.record(db, user, "chat_submit", "request", f"{sub.screen}:{sub.row_id}"[:60], {"action": pending["id"], "reused": sub.reused})
    status_text = "waiting for approval" if sub.status == "Pending" else sub.status.lower()
    return Reply(f"Done. Your {spec['noun']} is submitted and {status_text}. Reference: {sub.reference}.", [block])


def spec_screen(flow: str) -> str:
    return {"leave": chat_tools.LEAVE_SCREEN, "missing": chat_tools.ATTENDANCE_SCREEN, "absence": chat_tools.ABSENCE_SCREEN}[flow]


def cancel(db: Session, user: User, action_id: str) -> ChatTurnOut:
    row, state = load(db, user)
    pending = state.get("pending")
    if not pending or pending.get("id") != action_id:
        reply = Reply("Nothing is waiting for confirmation, so there is nothing to cancel.")
    else:
        reply = _cancel(db, user, state, pending)
    return _finish(db, row, state, user, None, reply)


def _cancel(db: Session, user: User, state: dict[str, Any], pending: dict[str, Any]) -> Reply:
    if pending["status"] == "submitted":
        nav = chat_nav.block(user, FLOWS[pending["flow"]]["nav"], "See my requests")
        return Reply("That request has already been submitted, so I can't cancel it from here. You can cancel a pending request from its page.", [b for b in [nav] if b])
    if pending["status"] in ("awaiting_confirmation", "failed", "unknown"):
        pending["status"] = "cancelled"
        _mark_summaries(state, pending["id"], "cancelled")
        audit.record(db, user, "chat_cancel", "chat", pending["id"])
    state["draft"] = None
    return Reply("Okay, I've cancelled it. Nothing was submitted.", [b for b in [_suggestions(user)] if b])


# ---------------------------------------------------------------------------------------------------------------- one message

def handle_message(db: Session, user: User, text: str, client_id: str = "") -> ChatTurnOut:
    text = chat_nlu.clean_text(text, 2000)
    row, state = load(db, user)
    if client_id and client_id in state["seen"]:  # the same send again (a retry): answer with what was already said
        done = next((m for m in state["messages"] if m["id"] == state["seen"][client_id]), None)
        if done is not None:
            return ChatTurnOut(message=_out(done), ai=ai_status(state))
    try:
        reply = _respond(db, user, state, text)
    except Exception:  # noqa: BLE001  (never show a trace; say what is true: nothing was filed here)
        log.exception("chat message failed")
        db.rollback()
        row, state = load(db, user)
        reply = Reply(FAILED, [NoticeBlock(level="error", text=FAILED)])
    return _finish(db, row, state, user, (text, client_id), reply)


def _finish(db: Session, row: ChatSession, state: dict[str, Any], user: User, said: tuple[str, str] | None, reply: Reply) -> ChatTurnOut:
    if said is not None:
        _say(state, "user", said[0])
    message = _say(state, "assistant", reply.text, reply.blocks)  # whether the AI is used is shown by the banner (`ai` in the answer), not repeated in each message
    if said is not None and said[1]:
        state["seen"][said[1]] = message["id"]
        state["seen"] = dict(list(state["seen"].items())[-MAX_SEEN:])
    save(row, state)
    db.commit()
    return ChatTurnOut(message=_out(message), ai=ai_status(state) if reply.ai != "ai" else AiStatus(mode="ai"))


def _respond(db: Session, user: User, state: dict[str, Any], text: str) -> Reply:
    names = chat_tools.leave_type_names(db)
    draft = state.get("draft")
    pending = state.get("pending") if (state.get("pending") or {}).get("status") == "awaiting_confirmation" else None
    flow = draft["flow"] if draft else None
    awaiting = draft.get("awaiting") if draft else None
    rules = chat_nlu.interpret(text, names)
    intent = rules.intent

    if pending and time.time() > pending["expires"]:
        pending["status"] = "expired"
        _mark_summaries(state, pending["id"], "expired")
        pending = None
        draft = None
        state["draft"] = None
        flow = awaiting = None

    # Yes and no can answer a question of the flow itself (a night shift, no reason): those first.
    low = text.strip().lower().rstrip(".!")
    if draft and awaiting == "out_next_day":
        if intent == "confirm" or low in ("yes, next day", "next day", "night shift"):
            draft["f"]["out_next_day"] = True
            return _ask(db, user, state, draft, names)
        if low in ("no", "nope", "no, re-enter the times", "re-enter"):
            draft["f"].pop("out_time", None)
            return _ask(db, user, state, draft, names)
    if draft and awaiting == "reason" and flow == "absence" and low in ("skip", "no", "none", "nope", "no reason"):
        draft["f"]["reason"] = ""
        return _ask(db, user, state, draft, names)

    # Words that settle things on their own.
    if intent == "cancel" and (pending or draft):
        return _cancel(db, user, state, pending) if pending else _drop_draft(state, user)
    if intent == "confirm":
        if pending:
            return _execute(db, user, state, pending, "")
        return Reply("There is nothing waiting for your confirmation right now.", [b for b in [_suggestions(user)] if b])
    if intent == "out_of_scope" and not (awaiting == "reason"):
        return _refuse(db, user, "scope")
    if intent == "greet":
        return Reply(WELCOME, [b for b in [_suggestions(user)] if b])
    if intent == "help":
        return _help(user)

    # An answer to the question just asked, or a change to what is waiting for confirmation.
    if draft and flow and low not in QUICK_TEXTS:  # a quick-action button is a new request, never the answer to the open question
        if _wants_change(draft, flow, text, names):
            if pending:
                pending["status"] = "superseded"
                _mark_summaries(state, pending["id"], "superseded")
            return _ask(db, user, state, draft, names)
        answer = _answer(flow, awaiting, text, names, draft["f"]) if awaiting else None
        if answer is None and pending:
            forced = chat_nlu.interpret(text, names, force_intent=FLOWS[flow]["intent"])
            answer = forced if any(getattr(forced, k) for k in ("leave_type", "from_date", "day", "duration", "reason", "in_time", "out_time")) else None
        asks_something = intent in ("leave_balance", "leave_status", "attendance_view", "attendance_history", "holidays", "profile", "navigate") and len(text.split()) > 3
        fits = awaiting == "reason" or (not asks_something and (awaiting or intent == "unknown" or FLOW_OF_INTENT.get(intent) == flow))
        if answer is not None and fits:
            _apply(draft, flow, answer)
            if pending:
                pending["status"] = "superseded"
                _mark_summaries(state, pending["id"], "superseded")
            return _ask(db, user, state, draft, names)

    # A new request, a question, or something unclear.
    interp, mode, note = _understand(db, user, state, text, names, flow)
    if interp.intent == "out_of_scope":
        return _refuse(db, user, "scope")
    new_flow = FLOW_OF_INTENT.get(interp.intent)
    if new_flow:
        reply = _start(db, user, state, new_flow, interp, names)
        reply.ai, reply.note = mode, note
        return reply
    if interp.intent in ("greet", "help"):
        reply = Reply(WELCOME, [b for b in [_suggestions(user)] if b]) if interp.intent == "greet" else _help(user)
        reply.ai, reply.note = mode, note
        return reply
    reply = _read(db, user, state, interp, text)
    reply.ai, reply.note = mode, note
    if pending:  # the person asked something else while a summary waits: answer, and keep the summary in view
        again = _summary_again(state, pending)
        if again:
            reply.blocks.append(again)
            reply.text += "\n\nYour request is still waiting for your confirmation."
    elif draft and flow and state.get("draft") is draft:
        follow = _ask(db, user, state, draft, names)
        reply.text += "\n\n" + follow.text
        reply.blocks.extend(follow.blocks)
    return reply


def _drop_draft(state: dict[str, Any], user: User) -> Reply:
    state["draft"] = None
    return Reply("Okay, I've stopped that. Nothing was submitted.", [b for b in [_suggestions(user)] if b])


def _summary_again(state: dict[str, Any], pending: dict[str, Any]) -> SummaryBlock | None:
    for message in reversed(state["messages"]):
        for block in message.get("blocks", []):
            if block.get("type") == "summary" and block.get("action_id") == pending["id"]:
                block["state"] = "superseded"
                again = dict(block)
                again["state"] = "awaiting_confirmation"
                return SummaryBlock.model_validate(again)
    return None
