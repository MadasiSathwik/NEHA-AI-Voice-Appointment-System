"""Idempotent seed script creating fictional demo data for NEHA.

All users, doctors, clinics, and appointments created here are strictly fictional
for portfolio demonstration and testing purposes.
"""

from __future__ import annotations

import sys
from datetime import date, time, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

# Allow running directly as `python scripts/seed_data.py` from backend/
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings
from app.core.security import hash_password
from app.core.timezone import (
    DEFAULT_CLINIC_TIMEZONE,
    clinic_local_to_utc,
    current_clinic_date,
    now_utc,
)
from app.database import SessionLocal
from app.models import (
    Appointment,
    AppointmentSlot,
    AppointmentStatus,
    AppointmentStatusHistory,
    BookingSource,
    Doctor,
    DoctorBlockedDate,
    DoctorSchedule,
    Notification,
    SlotStatus,
    Specialty,
    User,
    UserRole,
)
from app.services.availability_service import ensure_slots_for_doctor_date

SPECIALTIES = [
    {
        "name": "General Medicine",
        "slug": "general-medicine",
        "description": "Primary care consultations, preventive health checks, fever and routine chronic care.",
        "icon": "stethoscope",
    },
    {
        "name": "Cardiology",
        "slug": "cardiology",
        "description": "Heart health evaluations, blood pressure management, ECG follow-ups and cardiac care.",
        "icon": "heart-pulse",
    },
    {
        "name": "Dermatology",
        "slug": "dermatology",
        "description": "Skin, hair, and nail care including allergies, eczema, and preventive screenings.",
        "icon": "sparkles",
    },
    {
        "name": "Pediatrics",
        "slug": "pediatrics",
        "description": "Child and adolescent healthcare, growth milestones, immunization guidance, and checkups.",
        "icon": "baby",
    },
    {
        "name": "Orthopedics",
        "slug": "orthopedics",
        "description": "Bone, joint, spine, sports injury consultations and mobility rehabilitation.",
        "icon": "bone",
    },
    {
        "name": "Neurology",
        "slug": "neurology",
        "description": "Migraine, headache, nerve disorders, sleep and neurological follow-up care.",
        "icon": "brain",
    },
    {
        "name": "Dentistry",
        "slug": "dentistry",
        "description": "Preventive dental checkups, restorative care, orthodontics and oral hygiene.",
        "icon": "smile",
    },
    {
        "name": "ENT",
        "slug": "ent",
        "description": "Ear, nose, throat, sinus, allergy and voice wellness consultations.",
        "icon": "ear",
    },
]

DOCTORS = [
    {
        "email": "dr.kavya@neha-demo.health",
        "full_name": "Dr. Kavya Nair",
        "phone": "+91-98000-11001",
        "specialty_slug": "general-medicine",
        "qualifications": "MBBS, MD (Internal Medicine)",
        "experience_years": 11,
        "consultation_fee": Decimal("600.00"),
        "description": "Fictional senior primary care physician focusing on preventive medicine, metabolic health, and continuity of care.",
        "clinic_location": "NEHA Demo Medical Center - Wing A",
        "room_number": "A-102",
        "languages_spoken": ["English", "Hindi"],
        "slot_duration": 30,
        "rating": Decimal("4.90"),
        "days": [0, 1, 2, 3, 4, 5],
        "start": time(9, 0),
        "end": time(17, 0),
    },
    {
        "email": "dr.rohan@neha-demo.health",
        "full_name": "Dr. Rohan Kulkarni",
        "phone": "+91-98000-11002",
        "specialty_slug": "general-medicine",
        "qualifications": "MBBS, DNB (Family Medicine)",
        "experience_years": 8,
        "consultation_fee": Decimal("550.00"),
        "description": "Fictional family physician specializing in acute care, annual physicals, and lifestyle medicine.",
        "clinic_location": "NEHA Demo Medical Center - Wing A",
        "room_number": "A-108",
        "languages_spoken": ["English", "Hindi"],
        "slot_duration": 20,
        "rating": Decimal("4.75"),
        "days": [0, 1, 2, 3, 4],
        "start": time(10, 0),
        "end": time(18, 0),
    },
    {
        "email": "dr.siddharth@neha-demo.health",
        "full_name": "Dr. Siddharth Menon",
        "phone": "+91-98000-11003",
        "specialty_slug": "cardiology",
        "qualifications": "MBBS, MD, DM (Cardiology)",
        "experience_years": 15,
        "consultation_fee": Decimal("1200.00"),
        "description": "Fictional non-invasive cardiologist dedicated to preventive cardiology, hypertension, and cardiac rehabilitation.",
        "clinic_location": "NEHA Demo Heart & Vascular Block",
        "room_number": "C-201",
        "languages_spoken": ["English"],
        "slot_duration": 30,
        "rating": Decimal("4.95"),
        "days": [0, 1, 2, 3, 4],
        "start": time(9, 30),
        "end": time(16, 30),
    },
    {
        "email": "dr.priya@neha-demo.health",
        "full_name": "Dr. Priya Subramanian",
        "phone": "+91-98000-11004",
        "specialty_slug": "cardiology",
        "qualifications": "MBBS, MD, Fellowship in Preventive Cardiology",
        "experience_years": 10,
        "consultation_fee": Decimal("1100.00"),
        "description": "Fictional cardiologist focusing on echocardiography follow-ups, lipid disorders, and women's heart health.",
        "clinic_location": "NEHA Demo Heart & Vascular Block",
        "room_number": "C-204",
        "languages_spoken": ["English", "Telugu"],
        "slot_duration": 30,
        "rating": Decimal("4.88"),
        "days": [1, 2, 3, 4, 5],
        "start": time(9, 0),
        "end": time(16, 0),
    },
    {
        "email": "dr.ananya.d@neha-demo.health",
        "full_name": "Dr. Ananya Deshmukh",
        "phone": "+91-98000-11005",
        "specialty_slug": "dermatology",
        "qualifications": "MBBS, MD (Dermatology, Venereology & Leprology)",
        "experience_years": 9,
        "consultation_fee": Decimal("800.00"),
        "description": "Fictional clinical dermatologist covering eczema, acne, hair care, and skin allergy consultations.",
        "clinic_location": "NEHA Demo Specialty Wing - Floor 2",
        "room_number": "B-210",
        "languages_spoken": ["English", "Hindi"],
        "slot_duration": 20,
        "rating": Decimal("4.85"),
        "days": [0, 1, 2, 4, 5],
        "start": time(10, 0),
        "end": time(17, 0),
    },
    {
        "email": "dr.vikram@neha-demo.health",
        "full_name": "Dr. Vikram Joshi",
        "phone": "+91-98000-11006",
        "specialty_slug": "dermatology",
        "qualifications": "MBBS, DDVL",
        "experience_years": 7,
        "consultation_fee": Decimal("750.00"),
        "description": "Fictional dermatologist offering pediatric dermatology, pigmentation care, and routine skin checks.",
        "clinic_location": "NEHA Demo Specialty Wing - Floor 2",
        "room_number": "B-212",
        "languages_spoken": ["English", "Hindi"],
        "slot_duration": 30,
        "rating": Decimal("4.78"),
        "days": [0, 2, 3, 4, 5],
        "start": time(11, 0),
        "end": time(18, 0),
    },
    {
        "email": "dr.meenakshi@neha-demo.health",
        "full_name": "Dr. Meenakshi Rao",
        "phone": "+91-98000-11007",
        "specialty_slug": "pediatrics",
        "qualifications": "MBBS, MD (Pediatrics)",
        "experience_years": 13,
        "consultation_fee": Decimal("700.00"),
        "description": "Fictional pediatrician experienced in child wellness visits, immunization counseling, and adolescent care.",
        "clinic_location": "NEHA Demo Family Care Pavilion",
        "room_number": "P-101",
        "languages_spoken": ["English", "Telugu", "Hindi"],
        "slot_duration": 30,
        "rating": Decimal("4.92"),
        "days": [0, 1, 2, 3, 4, 5],
        "start": time(9, 0),
        "end": time(16, 0),
    },
    {
        "email": "dr.arjun@neha-demo.health",
        "full_name": "Dr. Arjun Malhotra",
        "phone": "+91-98000-11008",
        "specialty_slug": "pediatrics",
        "qualifications": "MBBS, DCH, DNB (Pediatrics)",
        "experience_years": 8,
        "consultation_fee": Decimal("650.00"),
        "description": "Fictional child health specialist focusing on respiratory allergies, nutrition, and developmental checkups.",
        "clinic_location": "NEHA Demo Family Care Pavilion",
        "room_number": "P-105",
        "languages_spoken": ["English", "Hindi"],
        "slot_duration": 30,
        "rating": Decimal("4.81"),
        "days": [0, 1, 3, 4, 5],
        "start": time(10, 0),
        "end": time(17, 30),
    },
    {
        "email": "dr.rajeshwar@neha-demo.health",
        "full_name": "Dr. Rajeshwar Reddy",
        "phone": "+91-98000-11009",
        "specialty_slug": "orthopedics",
        "qualifications": "MBBS, MS (Orthopedics)",
        "experience_years": 14,
        "consultation_fee": Decimal("950.00"),
        "description": "Fictional orthopedic surgeon specializing in sports injuries, joint preservation, and spine care.",
        "clinic_location": "NEHA Demo Mobility & Spine Center",
        "room_number": "O-301",
        "languages_spoken": ["English", "Telugu", "Hindi"],
        "slot_duration": 30,
        "rating": Decimal("4.89"),
        "days": [0, 1, 2, 3, 4],
        "start": time(9, 30),
        "end": time(17, 0),
    },
    {
        "email": "dr.sneha@neha-demo.health",
        "full_name": "Dr. Sneha Iyer",
        "phone": "+91-98000-11010",
        "specialty_slug": "orthopedics",
        "qualifications": "MBBS, DNB (Orthopedics)",
        "experience_years": 9,
        "consultation_fee": Decimal("850.00"),
        "description": "Fictional orthopedic specialist focused on posture ergonomics, knee pain, and physiotherapy planning.",
        "clinic_location": "NEHA Demo Mobility & Spine Center",
        "room_number": "O-304",
        "languages_spoken": ["English"],
        "slot_duration": 30,
        "rating": Decimal("4.83"),
        "days": [1, 2, 3, 4, 5],
        "start": time(10, 0),
        "end": time(17, 0),
    },
    {
        "email": "dr.devika@neha-demo.health",
        "full_name": "Dr. Devika Krishnan",
        "phone": "+91-98000-11011",
        "specialty_slug": "neurology",
        "qualifications": "MBBS, MD, DM (Neurology)",
        "experience_years": 12,
        "consultation_fee": Decimal("1300.00"),
        "description": "Fictional neurologist managing chronic migraine, neuropathy, vertigo, and sleep-related consultations.",
        "clinic_location": "NEHA Demo Neurosciences Suite",
        "room_number": "N-402",
        "languages_spoken": ["English"],
        "slot_duration": 45,
        "rating": Decimal("4.94"),
        "days": [0, 1, 2, 3, 4],
        "start": time(9, 30),
        "end": time(16, 15),
    },
    {
        "email": "dr.pranav@neha-demo.health",
        "full_name": "Dr. Pranav Chatterjee",
        "phone": "+91-98000-11012",
        "specialty_slug": "dentistry",
        "qualifications": "BDS, MDS (Conservative Dentistry & Endodontics)",
        "experience_years": 10,
        "consultation_fee": Decimal("500.00"),
        "description": "Fictional dental surgeon providing painless restorative consultations, root canal care, and oral checkups.",
        "clinic_location": "NEHA Demo Dental Studio - Wing B",
        "room_number": "D-101",
        "languages_spoken": ["English", "Hindi"],
        "slot_duration": 30,
        "rating": Decimal("4.87"),
        "days": [0, 1, 2, 3, 4, 5],
        "start": time(9, 0),
        "end": time(17, 30),
    },
    {
        "email": "dr.nisha@neha-demo.health",
        "full_name": "Dr. Nisha Kapoor",
        "phone": "+91-98000-11013",
        "specialty_slug": "dentistry",
        "qualifications": "BDS, MDS (Orthodontics)",
        "experience_years": 7,
        "consultation_fee": Decimal("550.00"),
        "description": "Fictional orthodontist focused on preventive dentistry, aligner assessments, and pediatric dental care.",
        "clinic_location": "NEHA Demo Dental Studio - Wing B",
        "room_number": "D-104",
        "languages_spoken": ["English", "Hindi"],
        "slot_duration": 30,
        "rating": Decimal("4.80"),
        "days": [1, 2, 3, 4, 5],
        "start": time(10, 0),
        "end": time(18, 0),
    },
    {
        "email": "dr.harish@neha-demo.health",
        "full_name": "Dr. Harish Bansal",
        "phone": "+91-98000-11014",
        "specialty_slug": "ent",
        "qualifications": "MBBS, MS (Otorhinolaryngology)",
        "experience_years": 11,
        "consultation_fee": Decimal("750.00"),
        "description": "Fictional ENT specialist handling sinus wellness, allergy evaluations, hearing checks, and voice care.",
        "clinic_location": "NEHA Demo Specialty Wing - Floor 1",
        "room_number": "E-112",
        "languages_spoken": ["English", "Hindi"],
        "slot_duration": 30,
        "rating": Decimal("4.86"),
        "days": [0, 1, 2, 3, 4, 5],
        "start": time(9, 30),
        "end": time(17, 0),
    },
]

DEMO_PATIENTS = [
    {
        "email": "patient@neha-demo.health",
        "full_name": "Aarav Sharma",
        "phone": "+91-98111-22001",
        "language": "en",
    },
    {
        "email": "meera.patel@neha-demo.health",
        "full_name": "Meera Patel",
        "phone": "+91-98111-22002",
        "language": "en",
    },
    {
        "email": "kiran.verma@neha-demo.health",
        "full_name": "Kiran Verma",
        "phone": "+91-98111-22003",
        "language": "hi",
    },
]


def _get_or_create_user(
    db: Session,
    *,
    email: str,
    full_name: str,
    phone: str | None,
    password: str,
    role: str,
    language: str = "en",
) -> User:
    existing = db.scalar(select(User).where(func.lower(User.email) == email.lower()))
    if existing:
        return existing
    user = User(
        email=email.lower(),
        full_name=full_name,
        phone=phone,
        password_hash=hash_password(password),
        role=role,
        is_active=True,
        preferred_timezone=DEFAULT_CLINIC_TIMEZONE,
        preferred_language=language,
        voice_consent_given=True,
        voice_consent_at=now_utc(),
    )
    db.add(user)
    db.flush()
    return user


def run_seed(db: Session | None = None) -> dict[str, int]:
    """Idempotently populate specialties, fictional doctors, schedules, users, and sample appointments."""
    settings = get_settings()
    owns_session = db is None
    session = db or SessionLocal()

    created_counts = {
        "specialties": 0,
        "doctors": 0,
        "patients": 0,
        "appointments": 0,
    }

    try:
        # 1. Admin user
        _get_or_create_user(
            session,
            email=settings.seed_admin_email,
            full_name="NEHA System Administrator",
            phone="+91-98000-00001",
            password=settings.seed_admin_password,
            role=UserRole.ADMIN.value,
        )

        # 2. Specialties
        specialty_by_slug: dict[str, Specialty] = {}
        for spec_data in SPECIALTIES:
            spec = session.scalar(
                select(Specialty).where(Specialty.slug == spec_data["slug"])
            )
            if not spec:
                spec = Specialty(**spec_data, is_active=True)
                session.add(spec)
                session.flush()
                created_counts["specialties"] += 1
            specialty_by_slug[spec.slug] = spec

        # 3. Fictional doctors + schedules
        doctor_by_email: dict[str, Doctor] = {}
        for doc_data in DOCTORS:
            doc_user = _get_or_create_user(
                session,
                email=doc_data["email"],
                full_name=doc_data["full_name"],
                phone=doc_data["phone"],
                password=settings.seed_demo_user_password,
                role=UserRole.DOCTOR.value,
            )
            doctor = session.scalar(select(Doctor).where(Doctor.user_id == doc_user.id))
            if not doctor:
                specialty = specialty_by_slug[doc_data["specialty_slug"]]
                doctor = Doctor(
                    user_id=doc_user.id,
                    specialty_id=specialty.id,
                    full_name=doc_data["full_name"],
                    qualifications=doc_data["qualifications"],
                    experience_years=doc_data["experience_years"],
                    consultation_fee=doc_data["consultation_fee"],
                    description=doc_data["description"],
                    clinic_location=doc_data["clinic_location"],
                    room_number=doc_data["room_number"],
                    languages_spoken=doc_data["languages_spoken"],
                    default_slot_duration_minutes=doc_data["slot_duration"],
                    is_accepting_appointments=True,
                    rating=doc_data["rating"],
                )
                session.add(doctor)
                session.flush()
                created_counts["doctors"] += 1

                for day in doc_data["days"]:
                    session.add(
                        DoctorSchedule(
                            doctor_id=doctor.id,
                            day_of_week=day,
                            start_time=doc_data["start"],
                            end_time=doc_data["end"],
                            break_start_time=time(13, 0),
                            break_end_time=time(14, 0),
                            slot_duration_minutes=doc_data["slot_duration"],
                            is_active=True,
                            timezone=DEFAULT_CLINIC_TIMEZONE,
                        )
                    )
                session.flush()
            doctor_by_email[doc_data["email"]] = doctor

        # 4. Demo patients
        patients: list[User] = []
        for p_data in DEMO_PATIENTS:
            existed = session.scalar(
                select(User).where(func.lower(User.email) == p_data["email"].lower())
            )
            patient = _get_or_create_user(
                session,
                email=p_data["email"],
                full_name=p_data["full_name"],
                phone=p_data["phone"],
                password=settings.seed_demo_user_password,
                role=UserRole.PATIENT.value,
                language=p_data["language"],
            )
            if not existed:
                created_counts["patients"] += 1
            patients.append(patient)

        # 5. Add one future blocked date for Dr. Siddharth Menon as an example
        today = current_clinic_date(DEFAULT_CLINIC_TIMEZONE)
        cardio_doc = doctor_by_email["dr.siddharth@neha-demo.health"]
        blocked_day = today + timedelta(days=5)
        if not session.scalar(
            select(DoctorBlockedDate).where(
                DoctorBlockedDate.doctor_id == cardio_doc.id,
                DoctorBlockedDate.blocked_date == blocked_day,
            )
        ):
            session.add(
                DoctorBlockedDate(
                    doctor_id=cardio_doc.id,
                    blocked_date=blocked_day,
                    reason="Annual Cardiology Symposium (Demo Blocked Date)",
                )
            )
            session.flush()

        # 6. Pre-generate next 3 days of slots for quick discovery and seed sample appointments
        all_doctors = list(doctor_by_email.values())
        for doc in all_doctors:
            for offset in range(0, 4):
                ensure_slots_for_doctor_date(session, doc, today + timedelta(days=offset))

        existing_appts_count = int(session.scalar(select(func.count(Appointment.id))) or 0)
        if existing_appts_count == 0:
            sample_specs = [
                # Historical appointments (past days for analytics trends & history)
                (-5, time(10, 0), 0, 0, AppointmentStatus.COMPLETED.value, BookingSource.VOICE.value, "Annual health checkup and blood pressure review"),
                (-4, time(11, 0), 1, 2, AppointmentStatus.COMPLETED.value, BookingSource.MANUAL.value, "Routine cardiac wellness screening"),
                (-4, time(15, 0), 2, 4, AppointmentStatus.CANCELLED.value, BookingSource.VOICE.value, "Seasonal skin rash consultation"),
                (-3, time(10, 30), 0, 6, AppointmentStatus.COMPLETED.value, BookingSource.VOICE.value, "Pediatric routine immunization follow-up"),
                (-3, time(14, 30), 1, 10, AppointmentStatus.COMPLETED.value, BookingSource.MANUAL.value, "Persistent migraine consultation"),
                (-2, time(11, 30), 2, 11, AppointmentStatus.NO_SHOW.value, BookingSource.MANUAL.value, "Dental cleaning and sensitivity check"),
                (-2, time(16, 0), 0, 13, AppointmentStatus.COMPLETED.value, BookingSource.VOICE.value, "Sinus congestion evaluation"),
                (-1, time(9, 30), 1, 8, AppointmentStatus.COMPLETED.value, BookingSource.VOICE.value, "Right knee stiffness follow-up"),
                (-1, time(15, 30), 2, 3, AppointmentStatus.CANCELLED.value, BookingSource.MANUAL.value, "Preventive cardiac consultation"),
                # Today & upcoming appointments (tied to real slots when active)
                (0, time(17, 30), 0, 1, AppointmentStatus.PENDING.value, BookingSource.VOICE.value, "Evening fever and sore throat checkup"),
                (1, time(10, 0), 0, 0, AppointmentStatus.CONFIRMED.value, BookingSource.VOICE.value, "General wellness and lab review"),
                (1, time(11, 0), 1, 2, AppointmentStatus.CONFIRMED.value, BookingSource.MANUAL.value, "Routine heart rhythm checkup"),
                (1, time(14, 30), 2, 4, AppointmentStatus.CONFIRMED.value, BookingSource.VOICE.value, "Skin allergy follow-up consultation"),
                (2, time(10, 30), 0, 6, AppointmentStatus.CONFIRMED.value, BookingSource.MANUAL.value, "Child annual wellness visit"),
                (2, time(11, 30), 1, 11, AppointmentStatus.CONFIRMED.value, BookingSource.VOICE.value, "Routine dental checkup"),
                (3, time(15, 0), 2, 13, AppointmentStatus.CONFIRMED.value, BookingSource.VOICE.value, "Allergy and sinus checkup"),
            ]

            for idx, (day_offset, slot_t, patient_idx, doc_idx, status_val, source_val, reason_text) in enumerate(sample_specs, start=1):
                doc = all_doctors[doc_idx]
                patient = patients[patient_idx]
                target_day: date = today + timedelta(days=day_offset)
                start_utc = clinic_local_to_utc(target_day, slot_t, DEFAULT_CLINIC_TIMEZONE)
                end_utc = start_utc + timedelta(minutes=doc.default_slot_duration_minutes)

                # For today/upcoming active bookings, link and mark an actual AppointmentSlot on an active working day
                linked_slot_id = None
                if day_offset >= 0 and status_val != AppointmentStatus.CANCELLED.value:
                    selected_slot = None
                    for shift in range(0, 7):
                        candidate_day = target_day + timedelta(days=shift)
                        is_blocked, _reason, _ = ensure_slots_for_doctor_date(session, doc, candidate_day)
                        if is_blocked:
                            continue
                        candidate_start = clinic_local_to_utc(candidate_day, slot_t, DEFAULT_CLINIC_TIMEZONE)
                        if candidate_start <= now_utc():
                            continue
                        slot = session.scalar(
                            select(AppointmentSlot).where(
                                AppointmentSlot.doctor_id == doc.id,
                                AppointmentSlot.start_time_utc == candidate_start,
                                AppointmentSlot.status == SlotStatus.AVAILABLE.value,
                            )
                        )
                        if slot is None:
                            slot = session.scalar(
                                select(AppointmentSlot)
                                .where(
                                    AppointmentSlot.doctor_id == doc.id,
                                    AppointmentSlot.slot_date == candidate_day,
                                    AppointmentSlot.status == SlotStatus.AVAILABLE.value,
                                    AppointmentSlot.start_time_utc > now_utc(),
                                )
                                .order_by(AppointmentSlot.start_time_utc.asc())
                            )
                        if slot is not None:
                            selected_slot = slot
                            break
                    if selected_slot is not None:
                        selected_slot.status = SlotStatus.BOOKED.value
                        linked_slot_id = selected_slot.id
                        start_utc = selected_slot.start_time_utc
                        end_utc = selected_slot.end_time_utc

                ref = f"NEHA-DEMO-{idx:04d}"
                appt = Appointment(
                    reference_number=ref,
                    patient_id=patient.id,
                    doctor_id=doc.id,
                    slot_id=linked_slot_id,
                    start_time_utc=start_utc,
                    end_time_utc=end_utc,
                    reason=reason_text,
                    status=status_val,
                    booking_source=source_val,
                    cancellation_reason="Rescheduled by patient" if status_val == AppointmentStatus.CANCELLED.value else None,
                    created_at=now_utc() - timedelta(days=max(0, -day_offset)),
                )
                session.add(appt)
                session.flush()
                created_counts["appointments"] += 1

                session.add(
                    AppointmentStatusHistory(
                        appointment_id=appt.id,
                        from_status=None,
                        to_status=status_val,
                        changed_by_id=patient.id,
                        change_source=source_val,
                        reason="Seeded demonstration appointment",
                    )
                )

                if day_offset >= 0:
                    session.add(
                        Notification(
                            user_id=patient.id,
                            appointment_id=appt.id,
                            type="appointment_confirmed",
                            title="Demo Appointment Scheduled",
                            message=f"{ref} with {doc.full_name} is ready in your schedule.",
                            is_read=False,
                            email_status="not_configured",
                        )
                    )

        session.commit()
        return created_counts
    except Exception:
        session.rollback()
        raise
    finally:
        if owns_session:
            session.close()


if __name__ == "__main__":
    counts = run_seed()
    print(f"NEHA seed complete: {counts}")
