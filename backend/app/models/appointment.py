from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.timezone import now_utc
from app.models.base import (
    AppointmentStatus,
    Base,
    BookingSource,
    TimestampMixin,
    UTCDateTime,
    UUIDPrimaryKeyMixin,
)

if TYPE_CHECKING:
    from app.models.doctor import Doctor
    from app.models.notification import Notification
    from app.models.schedule import AppointmentSlot
    from app.models.user import User
    from app.models.voice import VoiceSession


class Appointment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "appointments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'confirmed', 'completed', 'cancelled', 'no_show')",
            name="appointment_status_valid",
        ),
        CheckConstraint(
            "booking_source IN ('manual', 'voice')",
            name="appointment_booking_source_valid",
        ),
        CheckConstraint("start_time_utc < end_time_utc", name="appointment_time_order_valid"),
        # Database-level double-booking prevention for active appointments across both PostgreSQL and SQLite
        Index(
            "uq_active_appointment_doctor_time",
            "doctor_id",
            "start_time_utc",
            unique=True,
            sqlite_where=text("status != 'cancelled'"),
            postgresql_where=text("status != 'cancelled'"),
        ),
        Index(
            "uq_active_appointment_slot",
            "slot_id",
            unique=True,
            sqlite_where=text("status != 'cancelled' AND slot_id IS NOT NULL"),
            postgresql_where=text("status != 'cancelled' AND slot_id IS NOT NULL"),
        ),
        Index(
            "uq_active_appointment_patient_time",
            "patient_id",
            "start_time_utc",
            unique=True,
            sqlite_where=text("status != 'cancelled'"),
            postgresql_where=text("status != 'cancelled'"),
        ),
        Index("ix_appointments_patient_start", "patient_id", "start_time_utc"),
        Index("ix_appointments_doctor_start", "doctor_id", "start_time_utc"),
    )

    reference_number: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    patient_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    doctor_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("doctors.id", ondelete="RESTRICT"),
        nullable=False,
    )
    slot_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("appointment_slots.id", ondelete="SET NULL"),
        nullable=True,
    )
    start_time_utc: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, index=True)
    end_time_utc: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20),
        default=AppointmentStatus.CONFIRMED.value,
        nullable=False,
        index=True,
    )
    booking_source: Mapped[str] = mapped_column(
        String(20),
        default=BookingSource.MANUAL.value,
        nullable=False,
        index=True,
    )
    voice_session_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("voice_sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    cancellation_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    cancelled_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    rescheduled_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    patient: Mapped[User] = relationship(
        back_populates="patient_appointments",
        foreign_keys=[patient_id],
    )
    doctor: Mapped[Doctor] = relationship(back_populates="appointments")
    slot: Mapped[AppointmentSlot | None] = relationship(back_populates="appointments")
    voice_session: Mapped[VoiceSession | None] = relationship(back_populates="appointments")
    status_history: Mapped[list[AppointmentStatusHistory]] = relationship(
        back_populates="appointment",
        cascade="all, delete-orphan",
        order_by="AppointmentStatusHistory.created_at.asc()",
    )
    notifications: Mapped[list[Notification]] = relationship(back_populates="appointment")


class AppointmentStatusHistory(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "appointment_status_history"

    appointment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("appointments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    from_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    to_status: Mapped[str] = mapped_column(String(20), nullable=False)
    changed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    change_source: Mapped[str] = mapped_column(String(20), default="manual", nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now_utc, nullable=False)

    appointment: Mapped[Appointment] = relationship(back_populates="status_history")
