from __future__ import annotations

from datetime import datetime
from zoneinfo import available_timezones

from pydantic import BaseModel, Field, field_validator


class UserProfileUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    phone: str | None = Field(default=None, max_length=30)
    preferred_timezone: str | None = Field(default=None, max_length=64)
    preferred_language: str | None = Field(default=None, pattern="^(en|hi|te)$")

    @field_validator("preferred_timezone")
    @classmethod
    def validate_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if value not in available_timezones():
            raise ValueError(f"Unsupported timezone: {value}")
        return value


class VoiceConsentUpdate(BaseModel):
    voice_consent_given: bool


class UserProfileResponse(BaseModel):
    id: str
    email: str
    full_name: str
    phone: str | None
    role: str
    is_active: bool
    preferred_timezone: str
    preferred_language: str
    voice_consent_given: bool
    voice_consent_at: datetime | None
    created_at: datetime
    last_login_at: datetime | None
