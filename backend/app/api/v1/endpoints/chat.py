"""HR Assistant (employee-level chat). Rules and lifecycle: ``services/chat_agent.py``; tools: ``services/chat_tools.py``.

Any signed-in login may chat; what the assistant will actually do for that login is decided by the permission of each tool, server-side, and
only ever for the employee linked to the login. The browser sends words, or the id and digest of a summary the server made; it never sends an
employee, a role, a tool or a "confirmed" flag.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db.session import get_db
from app.models import User
from app.schemas.chat import ChatActionIn, ChatMessageIn, ChatSessionOut, ChatTurnOut
from app.services import chat_agent

router = APIRouter(prefix="/chat", tags=["chat"])


@router.get("/session", response_model=ChatSessionOut)
def get_session(user: User = Depends(current_user), db: Session = Depends(get_db)) -> ChatSessionOut:
    """The conversation so far, the welcome text, the quick actions this login may use, and whether AI understanding is on."""
    return chat_agent.session_view(db, user)


@router.delete("/session", response_model=ChatSessionOut)
def new_chat(user: User = Depends(current_user), db: Session = Depends(get_db)) -> ChatSessionOut:
    """New Chat: forgets the conversation and anything waiting for confirmation (a request already submitted stays submitted)."""
    return chat_agent.reset(db, user)


@router.post("/messages", response_model=ChatTurnOut)
def send_message(body: ChatMessageIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> ChatTurnOut:
    chat_agent.check_rate(user, "message")
    return chat_agent.handle_message(db, user, body.text, body.client_id)


@router.post("/confirm", response_model=ChatTurnOut)
def confirm_action(body: ChatActionIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> ChatTurnOut:
    """Confirm the action the server prepared for this login. Pressing it twice, or retrying after a timeout, files the request once."""
    chat_agent.check_rate(user, "action")
    return chat_agent.confirm(db, user, body.action_id, body.digest)


@router.post("/cancel", response_model=ChatTurnOut)
def cancel_action(body: ChatActionIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> ChatTurnOut:
    chat_agent.check_rate(user, "action")
    return chat_agent.cancel(db, user, body.action_id)
