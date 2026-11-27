"""The HR Assistant's request and response shapes.

A reply is plain text plus blocks of a fixed set of types. The browser draws each type itself, so nothing the model writes is ever rendered as
HTML, and nothing in a reply (a navigation button, a confirm button) is trusted by the server when it comes back: a button only carries an id
that the server looks up again.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field


class QuickOption(BaseModel):
    label: str
    text: str  # what is sent as the person's next message when the button is pressed


class Row(BaseModel):
    label: str
    value: str


class NavigationBlock(BaseModel):
    type: Literal["navigation"] = "navigation"
    key: str
    label: str
    path: str


class QuickRepliesBlock(BaseModel):
    type: Literal["quick_replies"] = "quick_replies"
    options: list[QuickOption]


class DatePickerBlock(BaseModel):
    type: Literal["date_picker"] = "date_picker"
    label: str
    min: str | None = None
    max: str | None = None


class DetailsBlock(BaseModel):
    type: Literal["details"] = "details"
    title: str = ""
    rows: list[Row]


class TableBlock(BaseModel):
    type: Literal["table"] = "table"
    title: str = ""
    columns: list[str]
    rows: list[list[str]]


class SummaryBlock(BaseModel):
    """What is about to be submitted, with the buttons that confirm or cancel exactly this."""

    type: Literal["summary"] = "summary"
    title: str
    rows: list[Row]
    warnings: list[str] = []
    action_id: str
    digest: str
    state: Literal["awaiting_confirmation", "submitted", "cancelled", "expired", "superseded", "failed", "unknown"] = "awaiting_confirmation"
    confirm_label: str = "Confirm and submit"
    cancel_label: str = "Cancel"


class ResultBlock(BaseModel):
    type: Literal["result"] = "result"
    status: Literal["submitted", "rejected", "failed", "unknown", "cancelled"]
    title: str
    rows: list[Row] = []
    reference: str | None = None
    action_id: str | None = None
    digest: str | None = None  # present when "Try again" is offered
    navigation: NavigationBlock | None = None


class NoticeBlock(BaseModel):
    type: Literal["notice"] = "notice"
    level: Literal["info", "warn", "error"] = "info"
    text: str


Block = Annotated[
    NavigationBlock | QuickRepliesBlock | DatePickerBlock | DetailsBlock | TableBlock | SummaryBlock | ResultBlock | NoticeBlock,
    Field(discriminator="type"),
]


class ChatMessageOut(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    text: str
    blocks: list[Block] = []
    at: str  # ISO time in the company time zone


class AiStatus(BaseModel):
    mode: Literal["ai", "rules"]  # "ai": a language model reads the messages; "rules": the built-in understanding only
    note: str = ""


class QuickAction(BaseModel):
    label: str
    text: str


class ChatSessionOut(BaseModel):
    messages: list[ChatMessageOut]
    welcome: str
    quick_actions: list[QuickAction]
    ai: AiStatus
    retention_hours: int


class ChatTurnOut(BaseModel):
    message: ChatMessageOut
    ai: AiStatus


class ChatMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    client_id: str = Field(default="", max_length=64, pattern=r"^[A-Za-z0-9_-]*$")  # lets a retried send be recognised


class ChatActionIn(BaseModel):
    action_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    digest: str = Field(default="", max_length=128)
