from __future__ import annotations

import smtplib
import uuid
from email.message import EmailMessage

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger
from app.models.notification import Notification

logger = get_logger(__name__)


def _send_smtp_email(recipient_email: str, subject: str, body: str) -> str:
    """Send an email only when SMTP is explicitly configured. Never simulate success."""
    settings = get_settings()
    if not settings.email_configured:
        return "not_configured"

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.smtp_from
    message["To"] = recipient_email
    message.set_content(body)

    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as client:
            if settings.smtp_use_tls:
                client.starttls()
            if settings.smtp_user and settings.smtp_password:
                client.login(settings.smtp_user, settings.smtp_password)
            client.send_message(message)
        return "sent"
    except Exception:
        logger.warning(
            "Optional email delivery failed",
            extra={"extra_fields": {"smtp_host": settings.smtp_host}},
        )
        return "failed"


def create_notification(
    db: Session,
    *,
    user_id: uuid.UUID,
    appointment_id: uuid.UUID | None,
    notif_type: str,
    title: str,
    message: str,
    recipient_email: str | None = None,
    dispatch_email: bool = True,
) -> Notification:
    """Create an in-app notification and optionally dispatch email if SMTP is configured."""
    email_status = "not_configured"
    if dispatch_email and recipient_email:
        email_status = _send_smtp_email(recipient_email, f"[NEHA] {title}", message)

    notif = Notification(
        user_id=user_id,
        appointment_id=appointment_id,
        type=notif_type,
        title=title,
        message=message,
        is_read=False,
        email_status=email_status,
    )
    db.add(notif)
    return notif


def list_user_notifications(
    db: Session,
    user_id: uuid.UUID,
    *,
    unread_only: bool = False,
    limit: int = 50,
) -> list[Notification]:
    stmt = select(Notification).where(Notification.user_id == user_id)
    if unread_only:
        stmt = stmt.where(Notification.is_read.is_(False))
    stmt = stmt.order_by(Notification.created_at.desc()).limit(limit)
    return list(db.scalars(stmt).all())


def mark_notifications_read(
    db: Session,
    user_id: uuid.UUID,
    *,
    notification_id: uuid.UUID | None = None,
) -> int:
    stmt = (
        update(Notification)
        .where(Notification.user_id == user_id, Notification.is_read.is_(False))
        .values(is_read=True)
    )
    if notification_id is not None:
        stmt = stmt.where(Notification.id == notification_id)
    result = db.execute(stmt)
    db.commit()
    return int(result.rowcount or 0)
