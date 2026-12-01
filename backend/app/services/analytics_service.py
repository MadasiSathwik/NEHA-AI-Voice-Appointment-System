from __future__ import annotations

import csv
import io
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.timezone import (
    DEFAULT_CLINIC_TIMEZONE,
    clinic_date_bounds_utc,
    current_clinic_date,
    to_clinic_tz,
)
from app.models.appointment import Appointment
from app.models.base import AppointmentStatus, BookingSource, UserRole
from app.models.doctor import Doctor
from app.models.specialty import Specialty
from app.models.user import User
from app.schemas.analytics import (
    AdminAnalyticsResponse,
    OverviewMetrics,
    RecentActivityItem,
    SpecialtyDistributionItem,
    TrendPoint,
)


def _escape_csv_cell(value: str) -> str:
    """Prevent spreadsheet CSV formula injection."""
    if value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{value}"
    return value


def get_admin_analytics(db: Session, days: int = 14) -> AdminAnalyticsResponse:
    appointments = list(
        db.scalars(
            select(Appointment)
            .options(
                joinedload(Appointment.doctor).joinedload(Doctor.specialty),
                joinedload(Appointment.patient),
            )
            .order_by(Appointment.created_at.desc())
        )
        .unique()
        .all()
    )

    today = current_clinic_date(DEFAULT_CLINIC_TIMEZONE)
    today_start_utc, today_end_utc = clinic_date_bounds_utc(today, DEFAULT_CLINIC_TIMEZONE)

    total = len(appointments)
    todays = sum(1 for a in appointments if today_start_utc <= a.start_time_utc < today_end_utc)
    pending = sum(1 for a in appointments if a.status == AppointmentStatus.PENDING.value)
    confirmed = sum(1 for a in appointments if a.status == AppointmentStatus.CONFIRMED.value)
    completed = sum(1 for a in appointments if a.status == AppointmentStatus.COMPLETED.value)
    cancelled = sum(1 for a in appointments if a.status == AppointmentStatus.CANCELLED.value)
    no_show = sum(1 for a in appointments if a.status == AppointmentStatus.NO_SHOW.value)
    voice = sum(1 for a in appointments if a.booking_source == BookingSource.VOICE.value)
    manual = sum(1 for a in appointments if a.booking_source == BookingSource.MANUAL.value)

    total_doctors = int(db.scalar(select(func.count(Doctor.id))) or 0)
    total_patients = int(
        db.scalar(select(func.count(User.id)).where(User.role == UserRole.PATIENT.value)) or 0
    )
    voice_share = round((voice / total) * 100.0, 1) if total else 0.0

    overview = OverviewMetrics(
        total_appointments=total,
        todays_appointments=todays,
        pending_appointments=pending,
        confirmed_appointments=confirmed,
        completed_appointments=completed,
        cancelled_appointments=cancelled,
        no_show_appointments=no_show,
        total_doctors=total_doctors,
        total_patients=total_patients,
        voice_bookings=voice,
        manual_bookings=manual,
        voice_share_percent=voice_share,
    )

    # Daily trends across the requested window centered through today + 2 days or trailing `days`
    start_day = today - timedelta(days=days - 1)
    trend_buckets: dict[str, dict[str, int]] = {}
    for idx in range(days):
        day_str = (start_day + timedelta(days=idx)).isoformat()
        trend_buckets[day_str] = {
            "total": 0,
            "voice": 0,
            "manual": 0,
            "completed": 0,
            "cancelled": 0,
        }

    spec_counts: dict[str, int] = {}
    for appt in appointments:
        local_date_str = to_clinic_tz(appt.start_time_utc, DEFAULT_CLINIC_TIMEZONE).date().isoformat()
        if local_date_str in trend_buckets:
            bucket = trend_buckets[local_date_str]
            bucket["total"] += 1
            if appt.booking_source == BookingSource.VOICE.value:
                bucket["voice"] += 1
            else:
                bucket["manual"] += 1
            if appt.status == AppointmentStatus.COMPLETED.value:
                bucket["completed"] += 1
            if appt.status == AppointmentStatus.CANCELLED.value:
                bucket["cancelled"] += 1

        spec_name = appt.doctor.specialty.name if appt.doctor and appt.doctor.specialty else "Other"
        spec_counts[spec_name] = spec_counts.get(spec_name, 0) + 1

    daily_trends = [
        TrendPoint(date=day_str, **counts) for day_str, counts in trend_buckets.items()
    ]

    specialty_distribution = [
        SpecialtyDistributionItem(
            specialty=name,
            count=count,
            percentage=round((count / total) * 100.0, 1) if total else 0.0,
        )
        for name, count in sorted(spec_counts.items(), key=lambda item: item[1], reverse=True)
    ]

    recent_activity = [
        RecentActivityItem(
            id=appt.id,
            reference_number=appt.reference_number,
            patient_name=appt.patient.full_name,
            doctor_name=appt.doctor.full_name,
            specialty_name=appt.doctor.specialty.name,
            start_time_utc=appt.start_time_utc,
            start_time_local=to_clinic_tz(appt.start_time_utc, DEFAULT_CLINIC_TIMEZONE).strftime(
                "%d %b %Y, %I:%M %p"
            ),
            status=appt.status,
            booking_source=appt.booking_source,
            created_at=appt.created_at,
        )
        for appt in appointments[:12]
    ]

    return AdminAnalyticsResponse(
        overview=overview,
        daily_trends=daily_trends,
        specialty_distribution=specialty_distribution,
        recent_activity=recent_activity,
    )


def export_appointments_csv(
    db: Session,
    *,
    status: str | None = None,
    booking_source: str | None = None,
) -> str:
    """Export non-sensitive appointment fields as CSV (excludes clinical reasons, notes, emails, phones)."""
    stmt = (
        select(Appointment)
        .options(joinedload(Appointment.doctor).joinedload(Doctor.specialty))
        .order_by(Appointment.start_time_utc.desc())
    )
    if status:
        stmt = stmt.where(Appointment.status == status)
    if booking_source:
        stmt = stmt.where(Appointment.booking_source == booking_source)

    rows = list(db.scalars(stmt).unique().all())

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "reference_number",
            "doctor_name",
            "specialty",
            "appointment_time_ist",
            "status",
            "booking_source",
            "rescheduled_count",
            "created_at_utc",
        ]
    )

    for appt in rows:
        local_dt = to_clinic_tz(appt.start_time_utc, DEFAULT_CLINIC_TIMEZONE).strftime(
            "%Y-%m-%d %H:%M IST"
        )
        writer.writerow(
            [
                _escape_csv_cell(appt.reference_number),
                _escape_csv_cell(appt.doctor.full_name),
                _escape_csv_cell(appt.doctor.specialty.name),
                _escape_csv_cell(local_dt),
                _escape_csv_cell(appt.status),
                _escape_csv_cell(appt.booking_source),
                str(appt.rescheduled_count),
                appt.created_at.isoformat(),
            ]
        )

    return buffer.getvalue()
