from __future__ import annotations

import uuid
from datetime import date, datetime, time
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    Time,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.timezone import now_utc
from app.models.base import Base, SlotStatus, UTCDateTime, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.appointment import Appointment
    from app.models.doctor import Doctor


class DoctorSchedule(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "doctor_schedules"
    __table_args__ = (
        UniqueConstraint("doctor_id", "day_of_week", name="uq_doctor_schedule_day"),
        CheckConstraint("day_of_week BETWEEN 0 AND 6", name="schedule_day_valid"),
        CheckConstraint("start_time < end_time", name="schedule_time_window_valid"),
        CheckConstraint("slot_duration_minutes BETWEEN 10 AND 120", name="schedule_slot_duration_valid"),
    )

    doctor_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("doctors.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    day_of_week: Mapped[int] = mapped_column(Integer, nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    break_start_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    break_end_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    slot_duration_minutes: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)

    doctor: Mapped[Doctor] = relationship(back_populates="schedules")


class DoctorBlockedDate(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "doctor_blocked_dates"
    __table_args__ = (
        UniqueConstraint("doctor_id", "blocked_date", name="uq_doctor_blocked_date"),
    )

    doctor_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("doctors.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    blocked_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now_utc, nullable=False)

    doctor: Mapped[Doctor] = relationship(back_populates="blocked_dates")


class AppointmentSlot(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "appointment_slots"
    __table_args__ = (
        UniqueConstraint("doctor_id", "start_time_utc", name="uq_doctor_slot_start"),
        CheckConstraint("start_time_utc < end_time_utc", name="slot_time_order_valid"),
        CheckConstraint("status IN ('available', 'booked', 'blocked')", name="slot_status_valid"),
        Index("ix_slots_doctor_date_status", "doctor_id", "slot_date", "status"),
    )

    doctor_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("doctors.id", ondelete="CASCADE"),
        nullable=False,
    )
    slot_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    start_time_utc: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, index=True)
    end_time_utc: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20),
        default=SlotStatus.AVAILABLE.value,
        nullable=False,
    )
    is_blocked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    block_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now_utc, nullable=False)

    doctor: Mapped[Doctor] = relationship(back_populates="slots")
    appointments: Mapped[list[Appointment]] = relationship(back_populates="slot")
