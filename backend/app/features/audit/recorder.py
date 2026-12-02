"""Writing the audit trail.

Every event is added to the caller's own session, so it commits or rolls back
with the action it describes: an action that is undone leaves no record, and a
recorded action happened. Two kinds of writer:

- `AuditTrail.record`, called where an action happens.
- `documents.history_audit`, a flush hook that turns each new
  DocumentStageChange and EcopyEvent row into an audit event. Those tables are
  the document's own history; mirroring them means no lifecycle or e-copy path
  can skip the audit trail.

A failure the caller is about to raise for is rolled back with the request,
so a caller that wants it kept commits before raising.
"""

import uuid
from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.notifications.models import NotificationType
from app.features.notifications.service import NotificationService
from app.features.users.models import User
from app.infrastructure.security.dependencies import AuthenticatedUser

from .constants import ACTOR_SYSTEM, ACTOR_USER, OUTCOME_SUCCESS, VISIBILITY_PRIVATE
from .models import AuditEvent

# Never written to `details`, whatever a caller passes.
_SENSITIVE_KEYS = frozenset(
    {
        "password",
        "new_password",
        "token",
        "token_hash",
        "access_token",
        "refresh_token",
        "magic_link",
        "email",
        "delivered_to",
        "content",
        "text",
    }
)


@dataclass
class Notice:
    """A notification an audit event sends, in the same transaction."""

    user_id: uuid.UUID
    type: NotificationType
    title: str
    body: str
    metadata: dict = field(default_factory=dict)


def build_event(
    *,
    action: str,
    module: str,
    description: str,
    actor_id: uuid.UUID | None = None,
    actor_role: str | None = None,
    actor_type: str | None = None,
    owner_id: uuid.UUID | None = None,
    subject_id: uuid.UUID | None = None,
    document_id: uuid.UUID | None = None,
    resource_type: str | None = None,
    resource_id: uuid.UUID | str | None = None,
    outcome: str = OUTCOME_SUCCESS,
    visibility: str = VISIBILITY_PRIVATE,
    details: dict | None = None,
) -> AuditEvent:
    return AuditEvent(
        actor_id=actor_id,
        actor_role=actor_role,
        actor_type=actor_type or (ACTOR_USER if actor_id else ACTOR_SYSTEM),
        action=action,
        module=module,
        description=description,
        owner_id=owner_id,
        subject_id=subject_id,
        document_id=document_id,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        outcome=outcome,
        visibility=visibility,
        details={
            k: v for k, v in (details or {}).items() if k not in _SENSITIVE_KEYS
        },
    )


class AuditTrail:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record(
        self,
        *,
        action: str,
        module: str,
        description: str,
        actor: AuthenticatedUser | User | None = None,
        notify: Notice | None = None,
        **fields,
    ) -> AuditEvent:
        """Add one event to the session; the caller commits.

        `notify` creates its notification alongside, and links it, so the
        event and its notification commit together or not at all: one
        notification per event, never one without the other.
        """
        if isinstance(actor, AuthenticatedUser):
            fields.update(actor_id=actor.user_id, actor_role=actor.role)
        elif isinstance(actor, User):
            fields.update(actor_id=actor.id, actor_role=actor.role)
        audit_event = build_event(
            action=action, module=module, description=description, **fields
        )
        if notify is not None:
            notification = await NotificationService(self.session).create(
                user_id=notify.user_id,
                type=notify.type,
                title=notify.title,
                body=notify.body,
                event_metadata=notify.metadata,
            )
            audit_event.notification_id = notification.id
        self.session.add(audit_event)
        return audit_event
