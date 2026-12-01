from __future__ import annotations

import uuid
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.appointment import Appointment
    from app.models.schedule import AppointmentSlot, DoctorBlockedDate, DoctorSchedule
    from app.models.specialty import Specialty
    from app.models.user import User


class Doctor(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "doctors"
    __table_args__ = (
        CheckConstraint("experience_years >= 0", name="doctor_experience_non_negative"),
        CheckConstraint("consultation_fee >= 0", name="doctor_fee_non_negative"),
        CheckConstraint(
            "default_slot_duration_minutes BETWEEN 10 AND 120",
            name="doctor_slot_duration_range",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    specialty_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("specialties.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    full_name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    qualifications: Mapped[str] = mapped_column(String(200), nullable=False)
    experience_years: Mapped[int] = mapped_column(Integer, nullable=False)
    consultation_fee: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    clinic_location: Mapped[str] = mapped_column(String(200), nullable=False)
    room_number: Mapped[str | None] = mapped_column(String(40), nullable=True)
    languages_spoken: Mapped[list[str]] = mapped_column(
        JSON,
        default=lambda: ["English"],
        nullable=False,
    )
    default_slot_duration_minutes: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    is_accepting_appointments: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    rating: Mapped[Decimal] = mapped_column(Numeric(3, 2), default=Decimal("4.80"), nullable=False)

    user: Mapped[User] = relationship(back_populates="doctor_profile")
    specialty: Mapped[Specialty] = relationship(back_populates="doctors")
    schedules: Mapped[list[DoctorSchedule]] = relationship(
        back_populates="doctor",
        cascade="all, delete-orphan",
    )
    blocked_dates: Mapped[list[DoctorBlockedDate]] = relationship(
        back_populates="doctor",
        cascade="all, delete-orphan",
    )
    slots: Mapped[list[AppointmentSlot]] = relationship(
        back_populates="doctor",
        cascade="all, delete-orphan",
    )
    appointments: Mapped[list[Appointment]] = relationship(back_populates="doctor")
