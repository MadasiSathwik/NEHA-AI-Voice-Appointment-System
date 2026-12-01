from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.exceptions import AppError, NotFoundError
from app.core.timezone import (
    DEFAULT_CLINIC_TIMEZONE,
    clinic_local_to_utc,
    current_clinic_date,
    format_clinic_datetime,
    now_utc,
    to_clinic_tz,
)
from app.models.base import SlotStatus
from app.models.doctor import Doctor
from app.models.schedule import AppointmentSlot, DoctorBlockedDate, DoctorSchedule
from app.schemas.doctor import AvailabilitySlotResponse, DoctorAvailabilityResponse

MAX_LOOKAHEAD_DAYS = 90


def _build_day_windows(schedule: DoctorSchedule, target_date: date) -> list[tuple[datetime, datetime]]:
    """Expand a daily doctor schedule into UTC slot intervals excluding breaks."""
    windows: list[tuple[datetime, datetime]] = []
    tz_name = schedule.timezone or DEFAULT_CLINIC_TIMEZONE
    step = timedelta(minutes=schedule.slot_duration_minutes)

    cursor_dt = datetime.combine(target_date, schedule.start_time)
    end_dt = datetime.combine(target_date, schedule.end_time)
    break_start_dt = (
        datetime.combine(target_date, schedule.break_start_time)
        if schedule.break_start_time is not None
        else None
    )
    break_end_dt = (
        datetime.combine(target_date, schedule.break_end_time)
        if schedule.break_end_time is not None
        else None
    )

    while cursor_dt + step <= end_dt:
        slot_end_local = cursor_dt + step
        overlaps_break = (
            break_start_dt is not None
            and break_end_dt is not None
            and cursor_dt < break_end_dt
            and slot_end_local > break_start_dt
        )
        if not overlaps_break:
            start_utc = clinic_local_to_utc(target_date, cursor_dt.time(), tz_name)
            end_utc = clinic_local_to_utc(target_date, slot_end_local.time(), tz_name)
            windows.append((start_utc, end_utc))
        cursor_dt = slot_end_local

    return windows


def _insert_slots_idempotently(
    db: Session,
    doctor_id: uuid.UUID,
    target_date: date,
    windows: list[tuple[datetime, datetime]],
) -> None:
    if not windows:
        return
    rows = [
        {
            "id": uuid.uuid4(),
            "doctor_id": doctor_id,
            "slot_date": target_date,
            "start_time_utc": start_utc,
            "end_time_utc": end_utc,
            "status": SlotStatus.AVAILABLE.value,
            "is_blocked": False,
            "block_reason": None,
            "created_at": now_utc(),
        }
        for start_utc, end_utc in windows
    ]
    dialect_name = db.get_bind().dialect.name
    if dialect_name == "postgresql":
        stmt = (
            pg_insert(AppointmentSlot)
            .values(rows)
            .on_conflict_do_nothing(index_elements=["doctor_id", "start_time_utc"])
        )
        db.execute(stmt)
    elif dialect_name == "sqlite":
        stmt = (
            sqlite_insert(AppointmentSlot)
            .values(rows)
            .on_conflict_do_nothing(index_elements=["doctor_id", "start_time_utc"])
        )
        db.execute(stmt)
    else:
        existing_starts = set(
            db.scalars(
                select(AppointmentSlot.start_time_utc).where(
                    AppointmentSlot.doctor_id == doctor_id,
                    AppointmentSlot.slot_date == target_date,
                )
            ).all()
        )
        for row in rows:
            if row["start_time_utc"] not in existing_starts:
                db.add(AppointmentSlot(**row))
    db.flush()


def ensure_slots_for_doctor_date(
    db: Session,
    doctor: Doctor,
    target_date: date,
) -> tuple[bool, str | None, list[AppointmentSlot]]:
    """Ensure slots exist for a doctor on target_date and respect blocked dates."""
    today = current_clinic_date(DEFAULT_CLINIC_TIMEZONE)
    if target_date < today:
        raise AppError("Cannot inspect or book slots for a past date.", code="invalid_date")
    if target_date > today + timedelta(days=MAX_LOOKAHEAD_DAYS):
        raise AppError(
            f"Availability can only be checked up to {MAX_LOOKAHEAD_DAYS} days in advance.",
            code="date_out_of_range",
        )

    blocked = db.scalar(
        select(DoctorBlockedDate).where(
            DoctorBlockedDate.doctor_id == doctor.id,
            DoctorBlockedDate.blocked_date == target_date,
        )
    )
    if blocked is not None:
        existing = list(
            db.scalars(
                select(AppointmentSlot)
                .where(
                    AppointmentSlot.doctor_id == doctor.id,
                    AppointmentSlot.slot_date == target_date,
                )
                .order_by(AppointmentSlot.start_time_utc.asc())
            ).all()
        )
        for slot in existing:
            if slot.status == SlotStatus.AVAILABLE.value:
                slot.status = SlotStatus.BLOCKED.value
                slot.is_blocked = True
                slot.block_reason = blocked.reason or "Doctor unavailable"
        db.flush()
        return True, blocked.reason, existing

    schedule = db.scalar(
        select(DoctorSchedule).where(
            DoctorSchedule.doctor_id == doctor.id,
            DoctorSchedule.day_of_week == target_date.weekday(),
            DoctorSchedule.is_active.is_(True),
        )
    )
    if schedule is not None and doctor.is_accepting_appointments:
        windows = _build_day_windows(schedule, target_date)
        _insert_slots_idempotently(db, doctor.id, target_date, windows)

    slots = list(
        db.scalars(
            select(AppointmentSlot)
            .where(
                AppointmentSlot.doctor_id == doctor.id,
                AppointmentSlot.slot_date == target_date,
            )
            .order_by(AppointmentSlot.start_time_utc.asc())
        ).all()
    )
    return False, None, slots


def serialize_slot(slot: AppointmentSlot, display_tz: str = DEFAULT_CLINIC_TIMEZONE) -> AvailabilitySlotResponse:
    local_start = to_clinic_tz(slot.start_time_utc, display_tz)
    local_end = to_clinic_tz(slot.end_time_utc, display_tz)
    is_available = (
        slot.status == SlotStatus.AVAILABLE.value
        and not slot.is_blocked
        and slot.start_time_utc > now_utc()
    )
    return AvailabilitySlotResponse(
        id=slot.id,
        doctor_id=slot.doctor_id,
        slot_date=slot.slot_date,
        start_time_utc=slot.start_time_utc,
        end_time_utc=slot.end_time_utc,
        start_time_local=local_start.strftime("%I:%M %p"),
        end_time_local=local_end.strftime("%I:%M %p"),
        timezone=display_tz,
        status=slot.status,
        is_available=is_available,
    )


def get_doctor_availability(
    db: Session,
    doctor_id: uuid.UUID,
    target_date: date,
    display_tz: str = DEFAULT_CLINIC_TIMEZONE,
) -> DoctorAvailabilityResponse:
    doctor = db.get(Doctor, doctor_id)
    if not doctor:
        raise NotFoundError("Doctor not found.")

    is_blocked, block_reason, slots = ensure_slots_for_doctor_date(db, doctor, target_date)
    db.commit()

    return DoctorAvailabilityResponse(
        doctor_id=doctor.id,
        doctor_name=doctor.full_name,
        specialty_name=doctor.specialty.name,
        target_date=target_date,
        timezone=display_tz,
        is_blocked_date=is_blocked,
        block_reason=block_reason,
        slots=[serialize_slot(slot, display_tz) for slot in slots],
    )


def find_alternative_slots(
    db: Session,
    doctor: Doctor,
    reference_date: date,
    *,
    limit: int = 3,
    display_tz: str = DEFAULT_CLINIC_TIMEZONE,
) -> list[dict[str, str]]:
    """Suggest upcoming available slots for a doctor across the next several days."""
    suggestions: list[dict[str, str]] = []
    today = current_clinic_date(DEFAULT_CLINIC_TIMEZONE)
    start_day = max(reference_date, today)

    for offset in range(0, 7):
        day = start_day + timedelta(days=offset)
        is_blocked, _reason, slots = ensure_slots_for_doctor_date(db, doctor, day)
        if is_blocked:
            continue
        for slot in slots:
            if (
                slot.status == SlotStatus.AVAILABLE.value
                and not slot.is_blocked
                and slot.start_time_utc > now_utc()
            ):
                suggestions.append(
                    {
                        "slot_id": str(slot.id),
                        "date": day.isoformat(),
                        "start_time_utc": slot.start_time_utc.isoformat(),
                        "display_time": format_clinic_datetime(slot.start_time_utc, display_tz),
                    }
                )
                if len(suggestions) >= limit:
                    return suggestions
    return suggestions


def parse_local_time_str(time_str: str) -> time:
    """Parse flexible HH:MM or HH:MM AM/PM strings into a time object."""
    cleaned = time_str.strip().upper()
    for fmt in ("%H:%M", "%H:%M:%S", "%I:%M %p", "%I:%M%p"):
        try:
            return datetime.strptime(cleaned, fmt).time()
        except ValueError:
            continue
    raise AppError(
        f"Invalid time format '{time_str}'. Use HH:MM (24-hour) or HH:MM AM/PM.",
        code="invalid_time",
    )
