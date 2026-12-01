import base64
import binascii
import uuid
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.users.models import User
from app.infrastructure.security.dependencies import AuthenticatedUser
from app.shared.errors.exceptions import BadRequestError

from .constants import ACTOR_USER
from .models import AuditEvent
from .repository import AuditEventRepository, AuditFilters
from .schemas import AuditActor, AuditEventListResponse, AuditEventResponse


class AuditQueryService:
    def __init__(self, session: AsyncSession) -> None:
        self.repo = AuditEventRepository(session)

    async def list(
        self,
        user: AuthenticatedUser,
        filters: AuditFilters,
        limit: int,
        cursor: str | None = None,
    ) -> AuditEventListResponse:
        after = decode_cursor(cursor) if cursor else None
        # One extra row says whether there is a next page.
        rows = await self.repo.page(user.user_id, user.role, filters, limit + 1, after)
        page, more = rows[:limit], len(rows) > limit
        last = page[-1][0] if page else None
        return AuditEventListResponse(
            events=[_response(e, actor) for e, actor in page],
            next_cursor=encode_cursor(last) if more and last else None,
            limit=limit,
        )


def encode_cursor(event: AuditEvent) -> str:
    raw = f"{event.occurred_at.isoformat()}|{event.id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode()).decode()
        at, _, id_ = raw.partition("|")
        return datetime.fromisoformat(at), uuid.UUID(id_)
    except (binascii.Error, UnicodeDecodeError, ValueError):
        raise BadRequestError("Invalid cursor")


def _response(event: AuditEvent, actor: User | None) -> AuditEventResponse:
    is_user = event.actor_type == ACTOR_USER
    return AuditEventResponse(
        id=event.id,
        occurred_at=event.occurred_at,
        actor=AuditActor(
            type=event.actor_type,
            id=event.actor_id,
            role=event.actor_role,
            name=f"{actor.f_name} {actor.l_name}".strip() if actor else None,
            removed=is_user and event.actor_id is not None and actor is None,
        ),
        action=event.action,
        module=event.module,
        resource_type=event.resource_type,
        resource_id=event.resource_id,
        document_id=event.document_id,
        outcome=event.outcome,
        description=event.description,
        details=event.details or {},
        notified=event.notification_id is not None,
    )
