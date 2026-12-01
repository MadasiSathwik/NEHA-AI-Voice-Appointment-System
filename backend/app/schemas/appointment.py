from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class AppointmentCreateRequest(BaseModel):
    doctor_id: uuid.UUID
    slot_id: uuid.UUID | None = None
    start_time_utc: datetime | None = None
    reason: str = Field(min_length=3, max_length=500)
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 3:
            raise ValueError("Please provide a brief reason for your visit (at least 3 characters).")
        return cleaned


class AppointmentRescheduleRequest(BaseModel):
    new_slot_id: uuid.UUID | None = None
    new_start_time_utc: datetime | None = None
    reason: str | None = Field(default=None, max_length=500)


class AppointmentCancelRequest(BaseModel):
    reason: str | None = Field(default="Cancelled by patient", max_length=500)


class AppointmentStatusUpdateRequest(BaseModel):
    status: str = Field(pattern="^(pending|confirmed|completed|cancelled|no_show)$")
    reason: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=1000)


class AppointmentStatusHistoryItem(BaseModel):
    id: uuid.UUID
    from_status: str | None
    to_status: str
    change_source: str
    reason: str | None
    created_at: datetime


class AppointmentDoctorSummary(BaseModel):
    id: uuid.UUID
    full_name: str
    specialty_name: str
    qualifications: str
    clinic_location: str
    room_number: str | None
    consultation_fee: float


class AppointmentPatientSummary(BaseModel):
    id: uuid.UUID
    full_name: str
    email: str
    phone: str | None


class AppointmentResponse(BaseModel):
    id: uuid.UUID
    reference_number: str
    patient_id: uuid.UUID
    doctor_id: uuid.UUID
    slot_id: uuid.UUID | None
    start_time_utc: datetime
    end_time_utc: datetime
    start_time_local: str
    end_time_local: str
    display_timezone: str
    reason: str
    notes: str | None
    status: str
    booking_source: str
    cancellation_reason: str | None
    rescheduled_count: int
    created_at: datetime
    updated_at: datetime
    doctor: AppointmentDoctorSummary
    patient: AppointmentPatientSummary
    status_history: list[AppointmentStatusHistoryItem] = Field(default_factory=list)
