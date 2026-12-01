from __future__ import annotations

import math
import uuid
from datetime import date, time

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.core.security import hash_password
from app.core.timezone import DEFAULT_CLINIC_TIMEZONE, current_clinic_date
from app.models.base import SlotStatus, UserRole
from app.models.doctor import Doctor
from app.models.schedule import AppointmentSlot, DoctorBlockedDate, DoctorSchedule
from app.models.specialty import Specialty
from app.models.user import User
from app.schemas.doctor import (
    DoctorBlockedDateCreate,
    DoctorCreateRequest,
    DoctorResponse,
    DoctorScheduleItem,
    DoctorScheduleResponse,
    DoctorUpdateRequest,
    SpecialtyResponse,
)
from app.services.audit_service import record_audit_log
from app.services.availability_service import ensure_slots_for_doctor_date


def serialize_doctor(doctor: Doctor) -> DoctorResponse:
    sorted_schedules = sorted(doctor.schedules, key=lambda s: s.day_of_week)
    return DoctorResponse(
        id=doctor.id,
        user_id=doctor.user_id,
        full_name=doctor.full_name,
        specialty_id=doctor.specialty_id,
        specialty_name=doctor.specialty.name,
        specialty_slug=doctor.specialty.slug,
        qualifications=doctor.qualifications,
        experience_years=doctor.experience_years,
        consultation_fee=float(doctor.consultation_fee),
        description=doctor.description,
        clinic_location=doctor.clinic_location,
        room_number=doctor.room_number,
        languages_spoken=doctor.languages_spoken or ["English"],
        default_slot_duration_minutes=doctor.default_slot_duration_minutes,
        is_accepting_appointments=doctor.is_accepting_appointments,
        rating=float(doctor.rating),
        schedules=[DoctorScheduleResponse.model_validate(s) for s in sorted_schedules],
    )


def list_specialties(db: Session) -> list[SpecialtyResponse]:
    rows = db.execute(
        select(Specialty, func.count(Doctor.id))
        .outerjoin(Doctor, Doctor.specialty_id == Specialty.id)
        .where(Specialty.is_active.is_(True))
        .group_by(Specialty.id)
        .order_by(Specialty.name.asc())
    ).all()
    return [
        SpecialtyResponse(
            id=spec.id,
            name=spec.name,
            slug=spec.slug,
            description=spec.description,
            icon=spec.icon,
            is_active=spec.is_active,
            doctor_count=count,
        )
        for spec, count in rows
    ]


def list_doctors(
    db: Session,
    *,
    search: str | None = None,
    specialty_slug: str | None = None,
    specialty_id: uuid.UUID | None = None,
    available_date: date | None = None,
    accepting_only: bool = True,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[DoctorResponse], int, int]:
    stmt = (
        select(Doctor)
        .join(Specialty, Doctor.specialty_id == Specialty.id)
        .options(joinedload(Doctor.specialty), joinedload(Doctor.schedules))
    )

    if accepting_only:
        stmt = stmt.where(Doctor.is_accepting_appointments.is_(True))
    if specialty_id is not None:
        stmt = stmt.where(Doctor.specialty_id == specialty_id)
    if specialty_slug:
        normalized_slug = specialty_slug.strip().lower()
        stmt = stmt.where(
            or_(
                func.lower(Specialty.slug) == normalized_slug,
                func.lower(Specialty.name).contains(normalized_slug),
            )
        )
    if search:
        q = f"%{search.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Doctor.full_name).like(q),
                func.lower(Specialty.name).like(q),
                func.lower(Doctor.qualifications).like(q),
                func.lower(Doctor.clinic_location).like(q),
                func.lower(Doctor.description).like(q),
            )
        )

    stmt = stmt.order_by(Doctor.rating.desc(), Doctor.full_name.asc())
    all_matching = list(db.scalars(stmt).unique().all())

    if available_date is not None:
        filtered: list[Doctor] = []
        for doctor in all_matching:
            is_blocked, _reason, slots = ensure_slots_for_doctor_date(db, doctor, available_date)
            if not is_blocked and any(s.status == SlotStatus.AVAILABLE.value and not s.is_blocked for s in slots):
                filtered.append(doctor)
        db.commit()
        all_matching = filtered

    total = len(all_matching)
    total_pages = max(1, math.ceil(total / page_size)) if total else 1
    offset = (page - 1) * page_size
    page_items = all_matching[offset : offset + page_size]

    return [serialize_doctor(doc) for doc in page_items], total, total_pages


def get_doctor_by_id(db: Session, doctor_id: uuid.UUID) -> DoctorResponse:
    doctor = db.scalar(
        select(Doctor)
        .options(joinedload(Doctor.specialty), joinedload(Doctor.schedules))
        .where(Doctor.id == doctor_id)
    )
    if not doctor:
        raise NotFoundError("Doctor not found.")
    return serialize_doctor(doctor)


def get_doctor_by_user(db: Session, user_id: uuid.UUID) -> Doctor:
    doctor = db.scalar(
        select(Doctor)
        .options(joinedload(Doctor.specialty), joinedload(Doctor.schedules))
        .where(Doctor.user_id == user_id)
    )
    if not doctor:
        raise NotFoundError("Doctor profile not found for this account.")
    return doctor


def create_doctor(db: Session, admin_user: User, payload: DoctorCreateRequest) -> DoctorResponse:
    normalized_email = payload.email.strip().lower()
    if db.scalar(select(User).where(func.lower(User.email) == normalized_email)):
        raise ConflictError("A user account with this email already exists.")

    specialty = db.get(Specialty, payload.specialty_id)
    if not specialty:
        raise NotFoundError("Selected specialty does not exist.")

    doctor_user = User(
        email=normalized_email,
        full_name=payload.full_name.strip(),
        phone=payload.phone.strip() if payload.phone else None,
        password_hash=hash_password(payload.password),
        role=UserRole.DOCTOR.value,
        is_active=True,
        preferred_timezone=DEFAULT_CLINIC_TIMEZONE,
    )
    db.add(doctor_user)
    db.flush()

    doctor = Doctor(
        user_id=doctor_user.id,
        specialty_id=specialty.id,
        full_name=payload.full_name.strip(),
        qualifications=payload.qualifications.strip(),
        experience_years=payload.experience_years,
        consultation_fee=payload.consultation_fee,
        description=payload.description.strip(),
        clinic_location=payload.clinic_location.strip(),
        room_number=payload.room_number.strip() if payload.room_number else None,
        languages_spoken=payload.languages_spoken,
        default_slot_duration_minutes=payload.default_slot_duration_minutes,
        is_accepting_appointments=payload.is_accepting_appointments,
    )
    db.add(doctor)
    db.flush()

    for day in range(0, 6):
        db.add(
            DoctorSchedule(
                doctor_id=doctor.id,
                day_of_week=day,
                start_time=time(9, 0),
                end_time=time(17, 0),
                break_start_time=time(13, 0),
                break_end_time=time(14, 0),
                slot_duration_minutes=payload.default_slot_duration_minutes,
                is_active=True,
                timezone=DEFAULT_CLINIC_TIMEZONE,
            )
        )

    record_audit_log(
        db,
        actor_user_id=admin_user.id,
        actor_role=admin_user.role,
        action="doctor.created",
        resource_type="doctor",
        resource_id=str(doctor.id),
    )
    db.commit()
    return get_doctor_by_id(db, doctor.id)


def update_doctor(
    db: Session,
    actor: User,
    doctor_id: uuid.UUID,
    payload: DoctorUpdateRequest,
) -> DoctorResponse:
    doctor = db.scalar(
        select(Doctor)
        .options(joinedload(Doctor.specialty), joinedload(Doctor.schedules))
        .where(Doctor.id == doctor_id)
    )
    if not doctor:
        raise NotFoundError("Doctor not found.")

    if actor.role != UserRole.ADMIN.value and doctor.user_id != actor.id:
        raise ForbiddenError("You are not authorized to modify this doctor profile.")

    update_data = payload.model_dump(exclude_unset=True)
    if "specialty_id" in update_data and update_data["specialty_id"] is not None:
        if not db.get(Specialty, update_data["specialty_id"]):
            raise NotFoundError("Selected specialty does not exist.")

    for field, value in update_data.items():
        setattr(doctor, field, value)

    if "full_name" in update_data and update_data["full_name"]:
        doctor.user.full_name = update_data["full_name"]

    record_audit_log(
        db,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action="doctor.updated",
        resource_type="doctor",
        resource_id=str(doctor.id),
    )
    db.commit()
    return get_doctor_by_id(db, doctor.id)


def update_doctor_schedules(
    db: Session,
    actor: User,
    doctor_id: uuid.UUID,
    items: list[DoctorScheduleItem],
) -> list[DoctorScheduleResponse]:
    doctor = db.get(Doctor, doctor_id)
    if not doctor:
        raise NotFoundError("Doctor not found.")
    if actor.role != UserRole.ADMIN.value and doctor.user_id != actor.id:
        raise ForbiddenError("You are not authorized to update schedules for this doctor.")

    existing_by_day = {
        sched.day_of_week: sched
        for sched in db.scalars(
            select(DoctorSchedule).where(DoctorSchedule.doctor_id == doctor.id)
        ).all()
    }

    for item in items:
        sched = existing_by_day.get(item.day_of_week)
        if sched is None:
            sched = DoctorSchedule(
                doctor_id=doctor.id,
                day_of_week=item.day_of_week,
                start_time=item.start_time,
                end_time=item.end_time,
                break_start_time=item.break_start_time,
                break_end_time=item.break_end_time,
                slot_duration_minutes=item.slot_duration_minutes,
                is_active=item.is_active,
                timezone=DEFAULT_CLINIC_TIMEZONE,
            )
            db.add(sched)
        else:
            sched.start_time = item.start_time
            sched.end_time = item.end_time
            sched.break_start_time = item.break_start_time
            sched.break_end_time = item.break_end_time
            sched.slot_duration_minutes = item.slot_duration_minutes
            sched.is_active = item.is_active

    # Remove unbooked future slots so updated schedules regenerate cleanly
    today = current_clinic_date(DEFAULT_CLINIC_TIMEZONE)
    future_unbooked = db.scalars(
        select(AppointmentSlot).where(
            AppointmentSlot.doctor_id == doctor.id,
            AppointmentSlot.slot_date >= today,
            AppointmentSlot.status == SlotStatus.AVAILABLE.value,
        )
    ).all()
    for slot in future_unbooked:
        db.delete(slot)

    record_audit_log(
        db,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action="doctor.schedule_updated",
        resource_type="doctor",
        resource_id=str(doctor.id),
    )
    db.commit()

    updated = db.scalars(
        select(DoctorSchedule)
        .where(DoctorSchedule.doctor_id == doctor.id)
        .order_by(DoctorSchedule.day_of_week.asc())
    ).all()
    return [DoctorScheduleResponse.model_validate(s) for s in updated]


def list_blocked_dates(db: Session, doctor_id: uuid.UUID) -> list[DoctorBlockedDate]:
    return list(
        db.scalars(
            select(DoctorBlockedDate)
            .where(DoctorBlockedDate.doctor_id == doctor_id)
            .order_by(DoctorBlockedDate.blocked_date.asc())
        ).all()
    )


def add_blocked_date(
    db: Session,
    actor: User,
    doctor_id: uuid.UUID,
    payload: DoctorBlockedDateCreate,
) -> DoctorBlockedDate:
    doctor = db.get(Doctor, doctor_id)
    if not doctor:
        raise NotFoundError("Doctor not found.")
    if actor.role != UserRole.ADMIN.value and doctor.user_id != actor.id:
        raise ForbiddenError("You are not authorized to block dates for this doctor.")

    existing = db.scalar(
        select(DoctorBlockedDate).where(
            DoctorBlockedDate.doctor_id == doctor.id,
            DoctorBlockedDate.blocked_date == payload.blocked_date,
        )
    )
    if existing:
        raise ConflictError("This date is already blocked.")

    blocked = DoctorBlockedDate(
        doctor_id=doctor.id,
        blocked_date=payload.blocked_date,
        reason=payload.reason,
    )
    db.add(blocked)

    # Mark any unbooked slots on that date as blocked
    slots = db.scalars(
        select(AppointmentSlot).where(
            AppointmentSlot.doctor_id == doctor.id,
            AppointmentSlot.slot_date == payload.blocked_date,
            AppointmentSlot.status == SlotStatus.AVAILABLE.value,
        )
    ).all()
    for slot in slots:
        slot.status = SlotStatus.BLOCKED.value
        slot.is_blocked = True
        slot.block_reason = payload.reason or "Blocked by doctor"

    record_audit_log(
        db,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action="doctor.date_blocked",
        resource_type="doctor",
        resource_id=str(doctor.id),
        metadata={"blocked_date": payload.blocked_date.isoformat()},
    )
    db.commit()
    db.refresh(blocked)
    return blocked


def remove_blocked_date(
    db: Session,
    actor: User,
    doctor_id: uuid.UUID,
    blocked_date_id: uuid.UUID,
) -> None:
    doctor = db.get(Doctor, doctor_id)
    if not doctor:
        raise NotFoundError("Doctor not found.")
    if actor.role != UserRole.ADMIN.value and doctor.user_id != actor.id:
        raise ForbiddenError("You are not authorized to unblock dates for this doctor.")

    blocked = db.scalar(
        select(DoctorBlockedDate).where(
            DoctorBlockedDate.id == blocked_date_id,
            DoctorBlockedDate.doctor_id == doctor.id,
        )
    )
    if not blocked:
        raise NotFoundError("Blocked date entry not found.")

    target_date = blocked.blocked_date
    db.delete(blocked)

    slots = db.scalars(
        select(AppointmentSlot).where(
            AppointmentSlot.doctor_id == doctor.id,
            AppointmentSlot.slot_date == target_date,
            AppointmentSlot.status == SlotStatus.BLOCKED.value,
        )
    ).all()
    for slot in slots:
        slot.status = SlotStatus.AVAILABLE.value
        slot.is_blocked = False
        slot.block_reason = None

    db.commit()
