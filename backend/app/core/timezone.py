from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

DEFAULT_CLINIC_TIMEZONE = "Asia/Kolkata"
IST = ZoneInfo(DEFAULT_CLINIC_TIMEZONE)


def now_utc() -> datetime:
    """Return the current timezone-aware UTC datetime."""
    return datetime.now(UTC)


def ensure_utc(dt: datetime) -> datetime:
    """Normalize any datetime to timezone-aware UTC.

    Naive datetimes are treated as UTC to maintain strict backend consistency.
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def to_clinic_tz(dt: datetime, tz_name: str = DEFAULT_CLINIC_TIMEZONE) -> datetime:
    """Convert a UTC or aware datetime into the target clinic/user timezone."""
    tz = ZoneInfo(tz_name)
    return ensure_utc(dt).astimezone(tz)


def clinic_local_to_utc(local_date: date, local_time: time, tz_name: str = DEFAULT_CLINIC_TIMEZONE) -> datetime:
    """Combine a local clinic date and time and convert to UTC."""
    tz = ZoneInfo(tz_name)
    localized = datetime.combine(local_date, local_time, tzinfo=tz)
    return localized.astimezone(UTC)


def clinic_date_bounds_utc(target_date: date, tz_name: str = DEFAULT_CLINIC_TIMEZONE) -> tuple[datetime, datetime]:
    """Return [start_utc, end_utc) boundaries for a calendar date in the clinic timezone."""
    tz = ZoneInfo(tz_name)
    start_local = datetime.combine(target_date, time.min, tzinfo=tz)
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(UTC), end_local.astimezone(UTC)


def current_clinic_date(tz_name: str = DEFAULT_CLINIC_TIMEZONE) -> date:
    """Return today's calendar date in the clinic timezone."""
    return now_utc().astimezone(ZoneInfo(tz_name)).date()


def format_clinic_datetime(dt: datetime, tz_name: str = DEFAULT_CLINIC_TIMEZONE) -> str:
    """Format an appointment timestamp cleanly in clinic local time (e.g. IST)."""
    local_dt = to_clinic_tz(dt, tz_name)
    tz_abbr = local_dt.tzname() or "IST"
    return local_dt.strftime(f"%a, %d %b %Y at %I:%M %p {tz_abbr}")
