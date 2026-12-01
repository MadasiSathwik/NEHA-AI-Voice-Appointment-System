from __future__ import annotations

import math
import secrets
import uuid
from datetime import date, datetime

from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.exceptions import AppError, ConflictError, ForbiddenError, NotFoundError
from app.core.timezone import (
    DEFAULT_CLINIC_TIMEZONE,
    clinic_date_bounds_utc,
    ensure_utc,
    format_clinic_datetime,
    now_utc,
    to_clinic_tz,
)
from app.models.appointment import Appointment, AppointmentStatusHistory
from app.models.base import AppointmentStatus, BookingSource, SlotStatus, UserRole
from app.models.doctor import Doctor
from app.models.schedule import AppointmentSlot, DoctorBlockedDate
from app.models.specialty import Specialty
from app.models.user import User
from app.schemas.appointment import (
    AppointmentDoctorSummary,
    AppointmentPatientSummary,
    AppointmentResponse,
    AppointmentStatusHistoryItem,
)
from app.services.audit_service import record_audit_log
from app.services.availability_service import ensure_slots_for_doctor_date, find_alternative_slots
from app.services.notification_service import create_notification

ACTIVE_APPOINTMENT_STATUSES = (
    AppointmentStatus.PENDING.value,
    AppointmentStatus.CONFIRMED.value,
)

ALLOWED_DOCTOR_ADMIN_TRANSITIONS: dict[str, set[str]] = {
    AppointmentStatus.PENDING.value: {
        AppointmentStatus.CONFIRMED.value,
        AppointmentStatus.COMPLETED.value,
        AppointmentStatus.CANCELLED.value,
        AppointmentStatus.NO_SHOW.value,
    },
    AppointmentStatus.CONFIRMED.value: {
        AppointmentStatus.COMPLETED.value,
        AppointmentStatus.CANCELLED.value,
        AppointmentStatus.NO_SHOW.value,
    },
    AppointmentStatus.COMPLETED.value: set(),
    AppointmentStatus.CANCELLED.value: set(),
    AppointmentStatus.NO_SHOW.value: set(),
}


def _generate_reference_number() -> str:
    return f"NEHA-{now_utc():%Y%m%d}-{secrets.token_hex(3).upper()}"


def serialize_appointment(
    appt: Appointment,
    display_tz: str = DEFAULT_CLINIC_TIMEZONE,
) -> AppointmentResponse:
    local_start = to_clinic_tz(appt.start_time_utc, display_tz)
    local_end = to_clinic_tz(appt.end_time_utc, display_tz)
    return AppointmentResponse(
        id=appt.id,
        reference_number=appt.reference_number,
        patient_id=appt.patient_id,
        doctor_id=appt.doctor_id,
        slot_id=appt.slot_id,
        start_time_utc=appt.start_time_utc,
        end_time_utc=appt.end_time_utc,
        start_time_local=local_start.strftime("%a, %d %b %Y, %I:%M %p"),
        end_time_local=local_end.strftime("%I:%M %p"),
        display_timezone=display_tz,
        reason=appt.reason,
        notes=appt.notes,
        status=appt.status,
        booking_source=appt.booking_source,
        cancellation_reason=appt.cancellation_reason,
        rescheduled_count=appt.rescheduled_count,
        created_at=appt.created_at,
        updated_at=appt.updated_at,
        doctor=AppointmentDoctorSummary(
            id=appt.doctor.id,
            full_name=appt.doctor.full_name,
            specialty_name=appt.doctor.specialty.name,
            qualifications=appt.doctor.qualifications,
            clinic_location=appt.doctor.clinic_location,
            room_number=appt.doctor.room_number,
            consultation_fee=float(appt.doctor.consultation_fee),
        ),
        patient=AppointmentPatientSummary(
            id=appt.patient.id,
            full_name=appt.patient.full_name,
            email=appt.patient.email,
            phone=appt.patient.phone,
        ),
        status_history=[
            AppointmentStatusHistoryItem(
                id=h.id,
                from_status=h.from_status,
                to_status=h.to_status,
                change_source=h.change_source,
                reason=h.reason,
                created_at=h.created_at,
            )
            for h in appt.status_history
        ],
    )


def _load_appointment(db: Session, appointment_id: uuid.UUID) -> Appointment:
    appt = db.scalar(
        select(Appointment)
        .options(
            joinedload(Appointment.doctor).joinedload(Doctor.specialty),
            joinedload(Appointment.patient),
            joinedload(Appointment.status_history),
        )
        .where(Appointment.id == appointment_id)
    )
    if not appt:
        raise NotFoundError("Appointment not found.")
    return appt


def _resolve_target_slot(
    db: Session,
    doctor: Doctor,
    *,
    slot_id: uuid.UUID | None,
    start_time_utc: datetime | None,
) -> AppointmentSlot:
    if slot_id is None and start_time_utc is None:
        raise AppError(
            "Either slot_id or start_time_utc must be provided.",
            code="missing_slot",
        )

    if slot_id is not None:
        slot = db.get(AppointmentSlot, slot_id)
        if not slot or slot.doctor_id != doctor.id:
            raise NotFoundError("Selected appointment slot was not found for this doctor.")
        return slot

    target_utc = ensure_utc(start_time_utc)  # type: ignore[arg-type]
    local_dt = to_clinic_tz(target_utc, DEFAULT_CLINIC_TIMEZONE)
    is_blocked, block_reason, _slots = ensure_slots_for_doctor_date(db, doctor, local_dt.date())
    if is_blocked:
        alternatives = find_alternative_slots(db, doctor, local_dt.date())
        raise ConflictError(
            f"Dr. {doctor.full_name} is unavailable on {local_dt.date().isoformat()}"
            + (f" ({block_reason})." if block_reason else "."),
            details={"alternatives": alternatives},
        )

    slot = db.scalar(
        select(AppointmentSlot).where(
            AppointmentSlot.doctor_id == doctor.id,
            AppointmentSlot.start_time_utc == target_utc,
        )
    )
    if not slot:
        alternatives = find_alternative_slots(db, doctor, local_dt.date())
        raise ConflictError(
            "No scheduled appointment slot exists at the requested time.",
            details={"alternatives": alternatives},
        )
    return slot


def _reserve_slot_atomically(
    db: Session,
    doctor: Doctor,
    slot: AppointmentSlot,
    patient_id: uuid.UUID,
    *,
    exclude_appointment_id: uuid.UUID | None = None,
) -> None:
    """Validate slot eligibility and atomically lock/reserve it in the database."""
    if slot.start_time_utc <= now_utc():
        raise AppError("Cannot book or reschedule to a past time slot.", code="past_slot")

    blocked = db.scalar(
        select(DoctorBlockedDate).where(
            DoctorBlockedDate.doctor_id == doctor.id,
            DoctorBlockedDate.blocked_date == slot.slot_date,
        )
    )
    if blocked or slot.is_blocked:
        alternatives = find_alternative_slots(db, doctor, slot.slot_date)
        raise ConflictError(
            "This slot is blocked and unavailable for booking.",
            details={"alternatives": alternatives},
        )

    # Check if patient already has another active appointment at this exact time
    patient_conflict_stmt = select(Appointment.id).where(
        Appointment.patient_id == patient_id,
        Appointment.start_time_utc == slot.start_time_utc,
        Appointment.status.in_(ACTIVE_APPOINTMENT_STATUSES),
    )
    if exclude_appointment_id is not None:
        patient_conflict_stmt = patient_conflict_stmt.where(Appointment.id != exclude_appointment_id)

    if db.scalar(patient_conflict_stmt):
        raise ConflictError(
            "You already have another active appointment at this exact date and time."
        )

    # Row-level lock on PostgreSQL + atomic conditional UPDATE across all dialects
    if db.get_bind().dialect.name == "postgresql":
        db.execute(
            select(AppointmentSlot.id)
            .where(AppointmentSlot.id == slot.id)
            .with_for_update()
        )

    reserve_result = db.execute(
        update(AppointmentSlot)
        .where(
            AppointmentSlot.id == slot.id,
            AppointmentSlot.status == SlotStatus.AVAILABLE.value,
            AppointmentSlot.is_blocked.is_(False),
        )
        .values(status=SlotStatus.BOOKED.value)
    )
    if int(reserve_result.rowcount or 0) != 1:
        alternatives = find_alternative_slots(db, doctor, slot.slot_date)
        raise ConflictError(
            "This appointment slot is already booked or unavailable.",
            details={"alternatives": alternatives},
        )


def book_appointment(
    db: Session,
    *,
    patient: User,
    doctor_id: uuid.UUID,
    reason: str,
    slot_id: uuid.UUID | None = None,
    start_time_utc: datetime | None = None,
    notes: str | None = None,
    booking_source: str = BookingSource.MANUAL.value,
    voice_session_id: uuid.UUID | None = None,
    display_tz: str = DEFAULT_CLINIC_TIMEZONE,
) -> AppointmentResponse:
    """Shared transactional booking flow used by both REST API and Vapi tools."""
    doctor = db.scalar(
        select(Doctor).options(joinedload(Doctor.specialty)).where(Doctor.id == doctor_id)
    )
    if not doctor:
        raise NotFoundError("Doctor not found.")
    if not doctor.is_accepting_appointments:
        raise ConflictError(f"{doctor.full_name} is not accepting appointments at the moment.")

    slot = _resolve_target_slot(db, doctor, slot_id=slot_id, start_time_utc=start_time_utc)

    try:
        _reserve_slot_atomically(db, doctor, slot, patient.id)

        appointment = Appointment(
            reference_number=_generate_reference_number(),
            patient_id=patient.id,
            doctor_id=doctor.id,
            slot_id=slot.id,
            start_time_utc=slot.start_time_utc,
            end_time_utc=slot.end_time_utc,
            reason=reason.strip(),
            notes=notes.strip() if notes else None,
            status=AppointmentStatus.CONFIRMED.value,
            booking_source=booking_source,
            voice_session_id=voice_session_id,
        )
        db.add(appointment)
        db.flush()

        db.add(
            AppointmentStatusHistory(
                appointment_id=appointment.id,
                from_status=None,
                to_status=AppointmentStatus.CONFIRMED.value,
                changed_by_id=patient.id,
                change_source=booking_source,
                reason="Appointment scheduled",
            )
        )

        formatted_time = format_clinic_datetime(slot.start_time_utc, display_tz)
        create_notification(
            db,
            user_id=patient.id,
            appointment_id=appointment.id,
            notif_type="appointment_confirmed",
            title="Appointment Confirmed",
            message=(
                f"Reference {appointment.reference_number}: Appointment with "
                f"{doctor.full_name} ({doctor.specialty.name}) confirmed for {formatted_time}."
            ),
            recipient_email=patient.email,
        )
        record_audit_log(
            db,
            actor_user_id=patient.id,
            actor_role=patient.role,
            action="appointment.booked",
            resource_type="appointment",
            resource_id=str(appointment.id),
            metadata={
                "reference_number": appointment.reference_number,
                "doctor_id": str(doctor.id),
                "booking_source": booking_source,
            },
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        alternatives = find_alternative_slots(db, doctor, slot.slot_date, display_tz=display_tz)
        raise ConflictError(
            "This appointment slot was booked concurrently by another request.",
            details={"alternatives": alternatives},
        ) from exc
    except Exception:
        db.rollback()
        raise

    loaded = _load_appointment(db, appointment.id)
    return serialize_appointment(loaded, display_tz=display_tz)


def reschedule_appointment(
    db: Session,
    *,
    appointment_id: uuid.UUID,
    actor: User,
    new_slot_id: uuid.UUID | None = None,
    new_start_time_utc: datetime | None = None,
    reason: str | None = None,
    source: str = BookingSource.MANUAL.value,
    display_tz: str = DEFAULT_CLINIC_TIMEZONE,
) -> AppointmentResponse:
    """Atomically reschedule an appointment so failures never release the existing booking."""
    appointment = _load_appointment(db, appointment_id)

    if actor.role != UserRole.ADMIN.value and appointment.patient_id != actor.id:
        raise ForbiddenError("You are not authorized to reschedule this appointment.")

    if appointment.status not in ACTIVE_APPOINTMENT_STATUSES:
        raise ConflictError(
            f"Cannot reschedule an appointment with status '{appointment.status}'."
        )

    doctor = appointment.doctor
    new_slot = _resolve_target_slot(
        db,
        doctor,
        slot_id=new_slot_id,
        start_time_utc=new_start_time_utc,
    )
    if new_slot.id == appointment.slot_id:
        raise AppError("Please select a different time slot to reschedule.", code="same_slot")

    old_slot_id = appointment.slot_id
    try:
        # Reserve new slot FIRST; if this fails, the existing appointment & old slot remain intact.
        _reserve_slot_atomically(
            db,
            doctor,
            new_slot,
            appointment.patient_id,
            exclude_appointment_id=appointment.id,
        )

        # Release the previous slot ONLY after new slot acquisition succeeded
        if old_slot_id is not None:
            db.execute(
                update(AppointmentSlot)
                .where(
                    AppointmentSlot.id == old_slot_id,
                    AppointmentSlot.is_blocked.is_(False),
                )
                .values(status=SlotStatus.AVAILABLE.value)
            )

        appointment.slot_id = new_slot.id
        appointment.start_time_utc = new_slot.start_time_utc
        appointment.end_time_utc = new_slot.end_time_utc
        appointment.rescheduled_count += 1

        db.add(
            AppointmentStatusHistory(
                appointment_id=appointment.id,
                from_status=appointment.status,
                to_status=appointment.status,
                changed_by_id=actor.id,
                change_source=source,
                reason=reason or "Appointment rescheduled",
            )
        )

        formatted_time = format_clinic_datetime(new_slot.start_time_utc, display_tz)
        create_notification(
            db,
            user_id=appointment.patient_id,
            appointment_id=appointment.id,
            notif_type="appointment_rescheduled",
            title="Appointment Rescheduled",
            message=(
                f"Reference {appointment.reference_number} with {doctor.full_name} "
                f"has been rescheduled to {formatted_time}."
            ),
            recipient_email=appointment.patient.email,
        )
        record_audit_log(
            db,
            actor_user_id=actor.id,
            actor_role=actor.role,
            action="appointment.rescheduled",
            resource_type="appointment",
            resource_id=str(appointment.id),
            metadata={"reference_number": appointment.reference_number, "source": source},
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("Could not reschedule due to a concurrent slot conflict.") from exc
    except Exception:
        db.rollback()
        raise

    loaded = _load_appointment(db, appointment.id)
    return serialize_appointment(loaded, display_tz=display_tz)


def cancel_appointment(
    db: Session,
    *,
    appointment_id: uuid.UUID,
    actor: User,
    reason: str | None = None,
    source: str = BookingSource.MANUAL.value,
    display_tz: str = DEFAULT_CLINIC_TIMEZONE,
) -> AppointmentResponse:
    appointment = _load_appointment(db, appointment_id)

    is_owner = appointment.patient_id == actor.id
    is_assigned_doctor = actor.role == UserRole.DOCTOR.value and appointment.doctor.user_id == actor.id
    is_admin = actor.role == UserRole.ADMIN.value

    if not (is_owner or is_assigned_doctor or is_admin):
        raise ForbiddenError("You are not authorized to cancel this appointment.")

    if appointment.status == AppointmentStatus.CANCELLED.value:
        raise ConflictError("This appointment is already cancelled.")
    if appointment.status == AppointmentStatus.COMPLETED.value:
        raise ConflictError("Completed appointments cannot be cancelled.")

    previous_status = appointment.status
    appointment.status = AppointmentStatus.CANCELLED.value
    appointment.cancellation_reason = reason or "Cancelled"
    appointment.cancelled_by_id = actor.id

    if appointment.slot_id is not None:
        db.execute(
            update(AppointmentSlot)
            .where(
                AppointmentSlot.id == appointment.slot_id,
                AppointmentSlot.is_blocked.is_(False),
            )
            .values(status=SlotStatus.AVAILABLE.value)
        )

    db.add(
        AppointmentStatusHistory(
            appointment_id=appointment.id,
            from_status=previous_status,
            to_status=AppointmentStatus.CANCELLED.value,
            changed_by_id=actor.id,
            change_source=source,
            reason=appointment.cancellation_reason,
        )
    )

    formatted_time = format_clinic_datetime(appointment.start_time_utc, display_tz)
    create_notification(
        db,
        user_id=appointment.patient_id,
        appointment_id=appointment.id,
        notif_type="appointment_cancelled",
        title="Appointment Cancelled",
        message=(
            f"Reference {appointment.reference_number} with {appointment.doctor.full_name} "
            f"scheduled for {formatted_time} has been cancelled."
        ),
        recipient_email=appointment.patient.email,
    )
    record_audit_log(
        db,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action="appointment.cancelled",
        resource_type="appointment",
        resource_id=str(appointment.id),
        metadata={"reference_number": appointment.reference_number, "source": source},
    )
    db.commit()

    loaded = _load_appointment(db, appointment.id)
    return serialize_appointment(loaded, display_tz=display_tz)


def update_appointment_status(
    db: Session,
    *,
    appointment_id: uuid.UUID,
    actor: User,
    new_status: str,
    reason: str | None = None,
    notes: str | None = None,
    display_tz: str = DEFAULT_CLINIC_TIMEZONE,
) -> AppointmentResponse:
    if actor.role not in (UserRole.DOCTOR.value, UserRole.ADMIN.value):
        raise ForbiddenError("Only assigned doctors or administrators can update status.")

    appointment = _load_appointment(db, appointment_id)
    if actor.role == UserRole.DOCTOR.value and appointment.doctor.user_id != actor.id:
        raise ForbiddenError("You can only update appointments assigned to you.")

    if new_status == AppointmentStatus.CANCELLED.value:
        return cancel_appointment(
            db,
            appointment_id=appointment_id,
            actor=actor,
            reason=reason or f"Cancelled by {actor.role}",
            source=actor.role,
            display_tz=display_tz,
        )

    allowed = ALLOWED_DOCTOR_ADMIN_TRANSITIONS.get(appointment.status, set())
    if new_status != appointment.status and new_status not in allowed:
        raise ConflictError(
            f"Transition from '{appointment.status}' to '{new_status}' is not allowed."
        )

    previous_status = appointment.status
    appointment.status = new_status
    if notes is not None:
        appointment.notes = notes.strip() or None

    if new_status != previous_status:
        db.add(
            AppointmentStatusHistory(
                appointment_id=appointment.id,
                from_status=previous_status,
                to_status=new_status,
                changed_by_id=actor.id,
                change_source=actor.role,
                reason=reason or f"Status updated to {new_status}",
            )
        )
        create_notification(
            db,
            user_id=appointment.patient_id,
            appointment_id=appointment.id,
            notif_type="appointment_status_updated",
            title=f"Appointment {new_status.replace('_', ' ').title()}",
            message=(
                f"Reference {appointment.reference_number} with {appointment.doctor.full_name} "
                f"is now marked as {new_status.replace('_', ' ')}."
            ),
            recipient_email=appointment.patient.email,
        )

    record_audit_log(
        db,
        actor_user_id=actor.id,
        actor_role=actor.role,
        action="appointment.status_updated",
        resource_type="appointment",
        resource_id=str(appointment.id),
        metadata={"from_status": previous_status, "to_status": new_status},
    )
    db.commit()

    loaded = _load_appointment(db, appointment.id)
    return serialize_appointment(loaded, display_tz=display_tz)


def get_appointment_for_actor(
    db: Session,
    *,
    appointment_id: uuid.UUID,
    actor: User,
    display_tz: str = DEFAULT_CLINIC_TIMEZONE,
) -> AppointmentResponse:
    appointment = _load_appointment(db, appointment_id)
    if actor.role == UserRole.PATIENT.value and appointment.patient_id != actor.id:
        raise ForbiddenError("You can only view your own appointments.")
    if actor.role == UserRole.DOCTOR.value and appointment.doctor.user_id != actor.id:
        raise ForbiddenError("You can only view appointments assigned to you.")
    return serialize_appointment(appointment, display_tz=display_tz)


def list_appointments_for_actor(
    db: Session,
    *,
    actor: User,
    status: str | None = None,
    doctor_id: uuid.UUID | None = None,
    booking_source: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    search: str | None = None,
    sort_by: str = "start_time_utc",
    sort_dir: str = "asc",
    page: int = 1,
    page_size: int = 20,
    display_tz: str = DEFAULT_CLINIC_TIMEZONE,
) -> tuple[list[AppointmentResponse], int, int]:
    stmt = (
        select(Appointment)
        .join(Doctor, Appointment.doctor_id == Doctor.id)
        .join(Specialty, Doctor.specialty_id == Specialty.id)
        .join(User, Appointment.patient_id == User.id)
        .options(
            joinedload(Appointment.doctor).joinedload(Doctor.specialty),
            joinedload(Appointment.patient),
            joinedload(Appointment.status_history),
        )
    )

    # Strict server-side RBAC scoping
    if actor.role == UserRole.PATIENT.value:
        stmt = stmt.where(Appointment.patient_id == actor.id)
    elif actor.role == UserRole.DOCTOR.value:
        doctor = db.scalar(select(Doctor).where(Doctor.user_id == actor.id))
        if not doctor:
            return [], 0, 1
        stmt = stmt.where(Appointment.doctor_id == doctor.id)

    if status:
        stmt = stmt.where(Appointment.status == status)
    if doctor_id is not None and actor.role != UserRole.DOCTOR.value:
        stmt = stmt.where(Appointment.doctor_id == doctor_id)
    if booking_source:
        stmt = stmt.where(Appointment.booking_source == booking_source)
    if date_from is not None:
        start_utc, _ = clinic_date_bounds_utc(date_from, DEFAULT_CLINIC_TIMEZONE)
        stmt = stmt.where(Appointment.start_time_utc >= start_utc)
    if date_to is not None:
        _, end_utc = clinic_date_bounds_utc(date_to, DEFAULT_CLINIC_TIMEZONE)
        stmt = stmt.where(Appointment.start_time_utc < end_utc)
    if search:
        q = f"%{search.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Appointment.reference_number).like(q),
                func.lower(Doctor.full_name).like(q),
                func.lower(Specialty.name).like(q),
                func.lower(User.full_name).like(q),
            )
        )

    sort_column = {
        "start_time_utc": Appointment.start_time_utc,
        "created_at": Appointment.created_at,
        "status": Appointment.status,
    }.get(sort_by, Appointment.start_time_utc)

    order_expr = sort_column.desc() if sort_dir.lower() == "desc" else sort_column.asc()
    stmt = stmt.order_by(order_expr)

    items = list(db.scalars(stmt).unique().all())
    total = len(items)
    total_pages = max(1, math.ceil(total / page_size)) if total else 1
    offset = (page - 1) * page_size
    sliced = items[offset : offset + page_size]

    return [serialize_appointment(a, display_tz=display_tz) for a in sliced], total, total_pages


def find_patient_appointment_by_reference(
    db: Session,
    patient_id: uuid.UUID,
    reference_or_id: str,
) -> Appointment | None:
    cleaned = reference_or_id.strip()
    try:
        appt_uuid = uuid.UUID(cleaned)
        return db.scalar(
            select(Appointment)
            .options(joinedload(Appointment.doctor).joinedload(Doctor.specialty))
            .where(
                and_(
                    Appointment.id == appt_uuid,
                    Appointment.patient_id == patient_id,
                )
            )
        )
    except ValueError:
        return db.scalar(
            select(Appointment)
            .options(joinedload(Appointment.doctor).joinedload(Doctor.specialty))
            .where(
                and_(
                    func.upper(Appointment.reference_number) == cleaned.upper(),
                    Appointment.patient_id == patient_id,
                )
            )
        )
