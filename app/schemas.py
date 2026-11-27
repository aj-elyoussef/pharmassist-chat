"""Pydantic request/response models for the REST API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

_TIME_PATTERN = r"^([01]\d|2[0-3]):[0-5]\d$"


class SessionCreate(BaseModel):
    locale: Literal["AU", "US", "UK"] = "AU"


class SessionOut(BaseModel):
    session_id: str
    locale: str


class ChatRequest(BaseModel):
    session_id: str | None = None
    message: str = Field(..., min_length=1, max_length=4000)


class Escalation(BaseModel):
    category: str
    label: str
    action: str
    layer: Literal["rules", "llm"]
    emergency_number: str


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    escalated: bool
    escalation: Escalation | None = None
    tool_calls: list[dict[str, Any]] = []
    sources: list[dict[str, Any]] = []
    guard_modified: bool = False
    mode: str


class MedicationIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    dose: str | None = Field(None, max_length=60)
    times: list[str] = Field(default_factory=list)
    instructions: str | None = Field(None, max_length=300)

    @field_validator("times")
    @classmethod
    def _check_times(cls, value: list[str]) -> list[str]:
        import re

        for t in value:
            if not re.match(_TIME_PATTERN, t):
                raise ValueError(f"'{t}' is not a valid 24h HH:MM time")
        return value


class DoseLogIn(BaseModel):
    medication_name: str
    status: Literal["taken", "missed", "skipped"]
    scheduled_time: str | None = Field(None, pattern=_TIME_PATTERN)
