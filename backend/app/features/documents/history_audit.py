"""Mirrors the document's own history into the audit trail.

Every DocumentStageChange (written by `lifecycle.transition`) and EcopyEvent
becomes an audit event in the same flush, so no lifecycle or e-copy path can
add history without the audit trail seeing it.
"""

import uuid

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.features.audit.constants import (
    DOCUMENT_PREFIX,
    ECOPY_PREFIX,
    MODULE_DOCUMENTS,
    MODULE_ECOPY,
    OUTCOME_FAILURE,
    OUTCOME_SUCCESS,
    RESOURCE_DOCUMENT,
    RESOURCE_ECOPY_REQUEST,
)
from app.features.audit.models import AuditEvent
from app.features.audit.recorder import build_event
from app.features.users.models import User

from .constants import (
    ACTION_ATTACH_SIGNED_COPY,
    ACTION_CANCEL,
    ACTION_CORRECT_ENTRY,
    ACTION_CREATE_DRAFT,
    ACTION_FINALIZE,
    ACTION_MARK_READY,
    ACTION_OPEN,
    ACTION_RECOVER,
    ACTION_RENAME,
    ACTION_REOPEN,
    ACTION_REPLACE_SIGNED_COPY,
    ACTION_RESTORE,
    ACTION_UPLOAD_SIGNED,
    ECOPY_EVENT_APPROVED,
    ECOPY_EVENT_DECLINED,
    ECOPY_EVENT_DELIVERED,
    ECOPY_EVENT_DELIVERY_ATTEMPTED,
    ECOPY_EVENT_DELIVERY_FAILED,
    ECOPY_EVENT_REQUESTED,
)
from .models import Document, DocumentStageChange, EcopyEvent, EcopyRequest

_STAGE_LABELS = {
    ACTION_OPEN: "Opened document",
    ACTION_UPLOAD_SIGNED: "Uploaded signed document",
    ACTION_CREATE_DRAFT: "Created working draft for",
    ACTION_MARK_READY: "Marked ready for signature",
    ACTION_REOPEN: "Reopened for editing",
    ACTION_ATTACH_SIGNED_COPY: "Attached signed copy to",
    ACTION_REPLACE_SIGNED_COPY: "Replaced signed copy of",
    ACTION_CORRECT_ENTRY: "Corrected register entry of",
    ACTION_CANCEL: "Cancelled document",
    ACTION_FINALIZE: "Finalized document",
    ACTION_RENAME: "Renamed document",
    ACTION_RESTORE: "Restored document",
    ACTION_RECOVER: "Recovered deleted document",
}

_ECOPY_LABELS = {
    ECOPY_EVENT_REQUESTED: "Requested an e-copy of",
    ECOPY_EVENT_APPROVED: "Approved an e-copy request for",
    ECOPY_EVENT_DECLINED: "Declined an e-copy request for",
    ECOPY_EVENT_DELIVERY_ATTEMPTED: "Sent the approved e-copy of",
    ECOPY_EVENT_DELIVERED: "E-copy delivered for",
    ECOPY_EVENT_DELIVERY_FAILED: "E-copy could not be delivered for",
}


def _find(session: Session, model, id_):
    """A row by id, from this flush first: it may not be in the database yet."""
    if id_ is None:
        return None
    for obj in session.new:
        if isinstance(obj, model) and obj.id == id_:
            return obj
    return session.get(model, id_)


def _role(session: Session, user_id: uuid.UUID | None) -> str | None:
    user = _find(session, User, user_id)
    return user.role if user else None


def _stage_event(session: Session, change: DocumentStageChange) -> AuditEvent:
    document = _find(session, Document, change.document_id)
    name = document.file_name if document else ""
    label = _STAGE_LABELS.get(change.action, f"{change.action} on")
    return build_event(
        action=DOCUMENT_PREFIX + change.action,
        module=MODULE_DOCUMENTS,
        description=f"{label} '{name}'",
        actor_id=change.actor_id,
        actor_role=_role(session, change.actor_id),
        owner_id=document.user_id if document else None,
        document_id=change.document_id,
        resource_type=RESOURCE_DOCUMENT,
        resource_id=change.document_id,
        details={"from_stage": change.from_stage, "to_stage": change.to_stage},
    )


def _ecopy_event(session: Session, ecopy: EcopyEvent) -> AuditEvent:
    request = _find(session, EcopyRequest, ecopy.request_id)
    document = _find(session, Document, request.document_id) if request else None
    name = document.file_name if document else ""
    failed = ecopy.action == ECOPY_EVENT_DELIVERY_FAILED
    label = _ECOPY_LABELS.get(ecopy.action, f"E-copy {ecopy.action} for")
    # `detail` is the recipient's address on a delivery; only an error code
    # is kept.
    details = {"error": ecopy.detail} if failed else {}
    return build_event(
        action=ECOPY_PREFIX + ecopy.action,
        module=MODULE_ECOPY,
        description=f"{label} '{name}'",
        actor_id=ecopy.actor_id,
        actor_role=_role(session, ecopy.actor_id),
        owner_id=document.user_id if document else None,
        subject_id=request.client_id if request else None,
        document_id=request.document_id if request else None,
        resource_type=RESOURCE_ECOPY_REQUEST,
        resource_id=ecopy.request_id,
        outcome=OUTCOME_FAILURE if failed else OUTCOME_SUCCESS,
        details=details,
    )


@event.listens_for(Session, "before_flush")
def mirror_document_history(session: Session, flush_context, instances) -> None:
    mirrored = []
    with session.no_autoflush:
        for obj in list(session.new):
            if isinstance(obj, DocumentStageChange):
                mirrored.append(_stage_event(session, obj))
            elif isinstance(obj, EcopyEvent):
                mirrored.append(_ecopy_event(session, obj))
    session.add_all(mirrored)
