from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class VoiceSessionCreateRequest(BaseModel):
    language: str = Field(default="en", pattern="^(en|hi|te)$")
    consent_acknowledged: bool = True


class VoiceSessionResponse(BaseModel):
    session_id: uuid.UUID
    session_token: str
    expires_at: datetime
    language: str
    status: str
    vapi_configured: bool
    vapi_public_key: str | None = None
    vapi_assistant_id: str | None = None
    retention_disabled: bool
    patient_first_name: str
    supported_languages: list[dict[str, str | bool]]


class VoiceSessionEndRequest(BaseModel):
    vapi_call_id: str | None = Field(default=None, max_length=120)
    duration_seconds: int | None = Field(default=None, ge=0, le=7200)
    outcome: str | None = Field(default="completed", max_length=64)


class VoiceSessionDetailResponse(BaseModel):
    id: uuid.UUID
    language: str
    status: str
    vapi_call_id: str | None
    retention_disabled: bool
    expires_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    duration_seconds: int | None
    created_at: datetime
