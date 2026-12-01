from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.logging import sanitize_log_payload
from app.models.audit import AuditLog


def record_audit_log(
    db: Session,
    *,
    actor_user_id: uuid.UUID | None,
    actor_role: str | None,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    status: str = "success",
    ip_address: str | None = None,
    user_agent: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> AuditLog:
    """Persist a non-sensitive audit trail event."""
    safe_metadata = sanitize_log_payload(metadata) if metadata else None
    entry = AuditLog(
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        ip_address=ip_address,
        user_agent=user_agent[:255] if user_agent else None,
        status=status,
        metadata_json=safe_metadata,
    )
    db.add(entry)
    return entry
