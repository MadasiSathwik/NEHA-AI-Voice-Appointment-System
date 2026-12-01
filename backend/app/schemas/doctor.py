from __future__ import annotations

import uuid
from datetime import date, datetime, time
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator


class SpecialtyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    description: str
    icon: str
    is_active: bool
    doctor_count: int = 0


class DoctorScheduleItem(BaseModel):
    day_of_week: int = Field(ge=0, le=6)
    start_time: time
    end_time: time
    break_start_time: time | None = None
    break_end_time: time | None = None
    slot_duration_minutes: int = Field(default=30, ge=10, le=120)
    is_active: bool = True

    @model_validator(mode="after")
    def validate_times(self) -> DoctorScheduleItem:
        if self.start_time >= self.end_time:
            raise ValueError("Schedule start_time must be earlier than end_time.")
        if (self.break_start_time is None) != (self.break_end_time is None):
            raise ValueError("Both break_start_time and break_end_time must be provided together.")
        if self.break_start_time and self.break_end_time:
            if self.break_start_time >= self.break_end_time:
                raise ValueError("break_start_time must be earlier than break_end_time.")
            if self.break_start_time < self.start_time or self.break_end_time > self.end_time:
                raise ValueError("Break window must fall inside working hours.")
        return self


class DoctorScheduleResponse(DoctorScheduleItem):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    doctor_id: uuid.UUID
    timezone: str


class DoctorScheduleBulkUpdate(BaseModel):
    schedules: list[DoctorScheduleItem] = Field(min_length=1, max_length=7)


class DoctorBlockedDateCreate(BaseModel):
    blocked_date: date
    reason: str | None = Field(default=None, max_length=255)


class DoctorBlockedDateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    doctor_id: uuid.UUID
    blocked_date: date
    reason: str | None
    created_at: datetime


class DoctorCreateRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=2, max_length=120)
    phone: str | None = Field(default=None, max_length=30)
    specialty_id: uuid.UUID
    qualifications: str = Field(min_length=2, max_length=200)
    experience_years: int = Field(ge=0, le=70)
    consultation_fee: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    description: str = Field(min_length=10, max_length=2000)
    clinic_location: str = Field(min_length=2, max_length=200)
    room_number: str | None = Field(default=None, max_length=40)
    languages_spoken: list[str] = Field(default_factory=lambda: ["English"])
    default_slot_duration_minutes: int = Field(default=30, ge=10, le=120)
    is_accepting_appointments: bool = True


class DoctorUpdateRequest(BaseModel):
    specialty_id: uuid.UUID | None = None
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    qualifications: str | None = Field(default=None, min_length=2, max_length=200)
    experience_years: int | None = Field(default=None, ge=0, le=70)
    consultation_fee: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    description: str | None = Field(default=None, min_length=10, max_length=2000)
    clinic_location: str | None = Field(default=None, min_length=2, max_length=200)
    room_number: str | None = Field(default=None, max_length=40)
    languages_spoken: list[str] | None = None
    default_slot_duration_minutes: int | None = Field(default=None, ge=10, le=120)
    is_accepting_appointments: bool | None = None


class DoctorResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    full_name: str
    specialty_id: uuid.UUID
    specialty_name: str
    specialty_slug: str
    qualifications: str
    experience_years: int
    consultation_fee: float
    description: str
    clinic_location: str
    room_number: str | None
    languages_spoken: list[str]
    default_slot_duration_minutes: int
    is_accepting_appointments: bool
    rating: float
    schedules: list[DoctorScheduleResponse] = Field(default_factory=list)


class AvailabilitySlotResponse(BaseModel):
    id: uuid.UUID
    doctor_id: uuid.UUID
    slot_date: date
    start_time_utc: datetime
    end_time_utc: datetime
    start_time_local: str
    end_time_local: str
    timezone: str
    status: str
    is_available: bool


class DoctorAvailabilityResponse(BaseModel):
    doctor_id: uuid.UUID
    doctor_name: str
    specialty_name: str
    target_date: date
    timezone: str
    is_blocked_date: bool
    block_reason: str | None = None
    slots: list[AvailabilitySlotResponse]
