from __future__ import annotations

import uuid

import jwt
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import ConflictError, UnauthorizedError
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    password_needs_rehash,
    verify_password,
)
from app.core.timezone import now_utc
from app.models.base import UserRole
from app.models.user import User
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse, UserSummary
from app.services.audit_service import record_audit_log


def _issue_tokens_for_user(user: User) -> TokenResponse:
    settings = get_settings()
    access_token = create_access_token(subject=str(user.id), role=user.role)
    refresh_token = create_refresh_token(subject=str(user.id))
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=settings.access_token_expire_minutes * 60,
        user=UserSummary.model_validate(user),
    )


def register_patient(
    db: Session,
    payload: RegisterRequest,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> TokenResponse:
    """Register a new patient account. Never allows privilege escalation."""
    normalized_email = payload.email.strip().lower()
    existing = db.scalar(select(User).where(func.lower(User.email) == normalized_email))
    if existing:
        raise ConflictError("An account with this email address already exists.")

    user = User(
        email=normalized_email,
        full_name=payload.full_name,
        phone=payload.phone.strip() if payload.phone else None,
        password_hash=hash_password(payload.password),
        role=UserRole.PATIENT.value,
        is_active=True,
        preferred_timezone=payload.preferred_timezone,
        preferred_language=payload.preferred_language,
        last_login_at=now_utc(),
    )
    db.add(user)
    db.flush()

    record_audit_log(
        db,
        actor_user_id=user.id,
        actor_role=user.role,
        action="auth.register",
        resource_type="user",
        resource_id=str(user.id),
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    db.refresh(user)
    return _issue_tokens_for_user(user)


def authenticate_user(
    db: Session,
    payload: LoginRequest,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> TokenResponse:
    """Authenticate an existing user by email and Argon2 password."""
    normalized_email = payload.email.strip().lower()
    user = db.scalar(select(User).where(func.lower(User.email) == normalized_email))
    if not user or not verify_password(payload.password, user.password_hash):
        record_audit_log(
            db,
            actor_user_id=user.id if user else None,
            actor_role=user.role if user else None,
            action="auth.login_failed",
            resource_type="user",
            resource_id=str(user.id) if user else None,
            status="failure",
            ip_address=ip_address,
            user_agent=user_agent,
        )
        db.commit()
        raise UnauthorizedError("Invalid email or password.")

    if not user.is_active:
        raise UnauthorizedError("This account has been deactivated. Contact support.")

    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(payload.password)

    user.last_login_at = now_utc()
    record_audit_log(
        db,
        actor_user_id=user.id,
        actor_role=user.role,
        action="auth.login",
        resource_type="user",
        resource_id=str(user.id),
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    db.refresh(user)
    return _issue_tokens_for_user(user)


def refresh_user_session(db: Session, refresh_token: str) -> TokenResponse:
    """Validate refresh token and rotate access/refresh tokens."""
    try:
        decoded = decode_token(refresh_token, expected_type="refresh")
        user_id = uuid.UUID(decoded["sub"])
    except (jwt.PyJWTError, ValueError) as exc:
        raise UnauthorizedError("Invalid or expired refresh token.") from exc

    user = db.get(User, user_id)
    if not user or not user.is_active:
        raise UnauthorizedError("Account is unavailable.")

    return _issue_tokens_for_user(user)


def change_user_password(
    db: Session,
    user: User,
    current_password: str,
    new_password: str,
) -> None:
    if not verify_password(current_password, user.password_hash):
        raise UnauthorizedError("Current password is incorrect.")
    user.password_hash = hash_password(new_password)
    record_audit_log(
        db,
        actor_user_id=user.id,
        actor_role=user.role,
        action="auth.password_changed",
        resource_type="user",
        resource_id=str(user.id),
    )
    db.commit()
