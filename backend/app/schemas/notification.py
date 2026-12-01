from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    appointment_id: uuid.UUID | None
    type: str
    title: str
    message: str
    is_read: bool
    email_status: str
    created_at: datetime


class NotificationMarkReadResponse(BaseModel):
    updated_count: int
