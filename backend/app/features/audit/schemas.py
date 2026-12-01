import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class AuditActor(BaseModel):
    type: str = Field(..., description="user | system | anonymous")
    id: uuid.UUID | None = Field(
        None, description="Account id; null for LexChain itself or an unknown account"
    )
    role: str | None = Field(None, description="lawyer | user, as it was at the time")
    name: str | None = Field(
        None, description="Current display name; null once the account is removed"
    )
    removed: bool = Field(
        False, description="True when the account has since been deleted"
    )


class AuditEventResponse(BaseModel):
    id: uuid.UUID
    occurred_at: datetime
    actor: AuditActor
    action: str = Field(..., description="e.g. document.finalize, auth.sign_in")
    module: str
    resource_type: str | None
    resource_id: str | None
    document_id: uuid.UUID | None
    outcome: str = Field(..., description="success | failure")
    description: str
    details: dict
    notified: bool = Field(..., description="Whether this event sent a notification")


class AuditEventListResponse(BaseModel):
    events: list[AuditEventResponse]
    next_cursor: str | None = Field(
        None,
        description="Pass as `cursor` for the next (older) page; null on the last page",
    )
    limit: int
