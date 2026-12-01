from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database import get_db

from .recorder import AuditTrail
from .service import AuditQueryService


def get_audit_query_service(
    db: AsyncSession = Depends(get_db),
) -> AuditQueryService:
    return AuditQueryService(db)


def get_audit_trail(db: AsyncSession = Depends(get_db)) -> AuditTrail:
    """The request's own session, so an event commits with the request."""
    return AuditTrail(db)
