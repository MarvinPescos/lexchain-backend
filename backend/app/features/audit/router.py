import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, status

from app.infrastructure.security.dependencies import AuthenticatedUser, require_auth

from .constants import PAGE_LIMIT_DEFAULT, PAGE_LIMIT_MAX
from .dependencies import get_audit_query_service
from .repository import AuditFilters
from .schemas import AuditEventListResponse
from .service import AuditQueryService

router = APIRouter(prefix="/audit", tags=["Audit"])

Module = Literal[
    "auth", "admin", "documents", "sharing", "ecopy", "processing", "integrity"
]


@router.get(
    "/events",
    response_model=AuditEventListResponse,
    status_code=status.HTTP_200_OK,
    summary="List audit events visible to the current user",
    description=(
        "Newest first, ordered by `occurred_at` then `id`, both descending. "
        "Pages are keyset-based: pass `next_cursor` back as `cursor` until it "
        "is null; events recorded after the first page never shift later ones. "
        "Every filter narrows the result and they combine with AND. `q` is a "
        "case-insensitive substring match on the description. `since` is "
        "inclusive, `until` exclusive.\n\n"
        "Scope: everyone sees events they performed, events on records they "
        "own (their documents, their account) and events about them (being "
        "added to a document, a decision on their e-copy request). Lawyers "
        "also see firm-wide administration and integrity alerts. Nobody sees "
        "another lawyer's document activity. Read-only: there is no way to "
        "change or delete an event through the API."
    ),
    responses={
        200: {"description": "A page of events"},
        400: {"description": "Invalid cursor"},
        401: {"description": "Not authenticated"},
        403: {"description": "Account is deactivated"},
        422: {"description": "Invalid filter value"},
    },
)
async def list_audit_events(
    current_user: AuthenticatedUser = Depends(require_auth),
    service: AuditQueryService = Depends(get_audit_query_service),
    limit: int = Query(PAGE_LIMIT_DEFAULT, ge=1, le=PAGE_LIMIT_MAX),
    cursor: str | None = Query(None, description="`next_cursor` from the last page"),
    module: Module | None = Query(None),
    action: str | None = Query(None, max_length=60, description="Exact action"),
    outcome: Literal["success", "failure"] | None = Query(None),
    actor_id: uuid.UUID | None = Query(None),
    document_id: uuid.UUID | None = Query(None),
    resource_type: str | None = Query(None, max_length=30),
    resource_id: str | None = Query(None, max_length=80),
    since: datetime | None = Query(None, description="Inclusive lower bound"),
    until: datetime | None = Query(None, description="Exclusive upper bound"),
    q: str | None = Query(None, min_length=1, max_length=100),
) -> AuditEventListResponse:
    filters = AuditFilters(
        module=module,
        action=action,
        outcome=outcome,
        actor_id=actor_id,
        document_id=document_id,
        resource_type=resource_type,
        resource_id=resource_id,
        since=since,
        until=until,
        q=q,
    )
    return await service.list(current_user, filters, limit, cursor)
