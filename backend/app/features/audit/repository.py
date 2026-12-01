import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Select, literal, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.users.models import User
from app.shared.constants import ROLE_LAWYER

from .constants import VISIBILITY_LAWYERS
from .models import AuditEvent


@dataclass
class AuditFilters:
    module: str | None = None
    action: str | None = None
    outcome: str | None = None
    actor_id: uuid.UUID | None = None
    document_id: uuid.UUID | None = None
    resource_type: str | None = None
    resource_id: str | None = None
    since: datetime | None = None
    until: datetime | None = None
    q: str | None = None


class AuditEventRepository:
    """Read-only: the trail is written by `AuditTrail`, and never changed."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def page(
        self,
        viewer_id: uuid.UUID,
        viewer_role: str,
        filters: AuditFilters,
        limit: int,
        after: tuple[datetime, uuid.UUID] | None = None,
    ) -> list[tuple[AuditEvent, User | None]]:
        """Newest first, `limit` rows past the `after` cursor, each with its
        actor's account if it still exists."""
        stmt = (
            select(AuditEvent, User)
            .outerjoin(User, User.id == AuditEvent.actor_id)
            .where(_scope(viewer_id, viewer_role))
        )
        stmt = _filtered(stmt, filters)
        if after is not None:
            at, id_ = after
            stmt = stmt.where(
                tuple_(AuditEvent.occurred_at, AuditEvent.id)
                < tuple_(literal(at), literal(id_))
            )
        stmt = stmt.order_by(
            AuditEvent.occurred_at.desc(), AuditEvent.id.desc()
        ).limit(limit)
        result = await self.session.execute(stmt)
        return [(row[0], row[1]) for row in result.all()]


def _scope(viewer_id: uuid.UUID, viewer_role: str):
    """What a viewer may read: what they did, what is theirs, what is about
    them — and, for a lawyer, the firm-wide events every lawyer already sees."""
    mine = [
        AuditEvent.actor_id == viewer_id,
        AuditEvent.owner_id == viewer_id,
        AuditEvent.subject_id == viewer_id,
    ]
    if viewer_role == ROLE_LAWYER:
        mine.append(AuditEvent.visibility == VISIBILITY_LAWYERS)
    return or_(*mine)


def _filtered(stmt: Select, f: AuditFilters) -> Select:
    if f.module:
        stmt = stmt.where(AuditEvent.module == f.module)
    if f.action:
        stmt = stmt.where(AuditEvent.action == f.action)
    if f.outcome:
        stmt = stmt.where(AuditEvent.outcome == f.outcome)
    if f.actor_id:
        stmt = stmt.where(AuditEvent.actor_id == f.actor_id)
    if f.document_id:
        stmt = stmt.where(AuditEvent.document_id == f.document_id)
    if f.resource_type:
        stmt = stmt.where(AuditEvent.resource_type == f.resource_type)
    if f.resource_id:
        stmt = stmt.where(AuditEvent.resource_id == f.resource_id)
    if f.since:
        stmt = stmt.where(AuditEvent.occurred_at >= f.since)
    if f.until:
        stmt = stmt.where(AuditEvent.occurred_at < f.until)
    if f.q:
        escaped = f.q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        stmt = stmt.where(AuditEvent.description.ilike(f"%{escaped}%", escape="\\"))
    return stmt
