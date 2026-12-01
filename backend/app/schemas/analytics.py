from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel


class OverviewMetrics(BaseModel):
    total_appointments: int
    todays_appointments: int
    pending_appointments: int
    confirmed_appointments: int
    completed_appointments: int
    cancelled_appointments: int
    no_show_appointments: int
    total_doctors: int
    total_patients: int
    voice_bookings: int
    manual_bookings: int
    voice_share_percent: float


class TrendPoint(BaseModel):
    date: str
    total: int
    voice: int
    manual: int
    completed: int
    cancelled: int


class SpecialtyDistributionItem(BaseModel):
    specialty: str
    count: int
    percentage: float


class RecentActivityItem(BaseModel):
    id: uuid.UUID
    reference_number: str
    patient_name: str
    doctor_name: str
    specialty_name: str
    start_time_utc: datetime
    start_time_local: str
    status: str
    booking_source: str
    created_at: datetime


class AdminAnalyticsResponse(BaseModel):
    overview: OverviewMetrics
    daily_trends: list[TrendPoint]
    specialty_distribution: list[SpecialtyDistributionItem]
    recent_activity: list[RecentActivityItem]
