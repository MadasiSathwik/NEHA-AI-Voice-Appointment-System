from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.timezone import now_utc
from app.models.base import Base, UTCDateTime, UUIDPrimaryKeyMixin, VoiceSessionStatus

if TYPE_CHECKING:
    from app.models.appointment import Appointment
    from app.models.user import User


class VoiceSession(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "voice_sessions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('created', 'active', 'ended', 'expired')",
            name="voice_session_status_valid",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    session_token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    vapi_call_id: Mapped[str | None] = mapped_column(String(120), unique=True, nullable=True, index=True)
    language: Mapped[str] = mapped_column(String(10), default="en", nullable=False)
    status: Mapped[str] = mapped_column(
        String(20),
        default=VoiceSessionStatus.CREATED.value,
        nullable=False,
        index=True,
    )
    consent_acknowledged: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    retention_disabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, index=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now_utc, nullable=False)

    user: Mapped[User] = relationship(back_populates="voice_sessions")
    appointments: Mapped[list[Appointment]] = relationship(back_populates="voice_session")


class VoiceWebhookEvent(UUIDPrimaryKeyMixin, Base):
    """Tracks processed Vapi toolCallIds to ensure idempotency on webhook retries/replays."""

    __tablename__ = "voice_webhook_events"
    __table_args__ = (
        UniqueConstraint("provider", "event_key", name="uq_voice_webhook_provider_event_key"),
    )

    provider: Mapped[str] = mapped_column(String(32), default="vapi", nullable=False)
    event_key: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    tool_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    voice_session_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("voice_sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    response_result: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now_utc, nullable=False)
