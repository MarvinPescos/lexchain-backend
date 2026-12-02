import uuid
from datetime import datetime

from sqlalchemy import DDL, DateTime, Index, String, Text, event, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database import Base

from .constants import (
    ACTOR_SYSTEM,
    MAINTENANCE_SETTING,
    OUTCOME_SUCCESS,
    VISIBILITY_PRIVATE,
)


class AuditEvent(Base):
    """One significant action, by a user or by LexChain itself. Append-only.

    No foreign keys: a row has to outlive the account, document or request it
    describes. Ids of things since deleted stay as they were; the read API
    shows a removed actor as such. Never holds passwords, tokens, file bytes,
    document text or email addresses.
    """

    __tablename__ = "audit_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.clock_timestamp(),
        default=func.clock_timestamp(),
        nullable=False,
    )
    # Null for a system event, and for a failure no account can be tied to.
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # The actor's role when it acted, so a later role change doesn't rewrite it.
    actor_role: Mapped[str | None] = mapped_column(String(20), nullable=True)
    actor_type: Mapped[str] = mapped_column(
        String(10), nullable=False, default=ACTOR_SYSTEM
    )
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    module: Mapped[str] = mapped_column(String(20), nullable=False)
    resource_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    # The account whose records these are: the document's owner, or the
    # account an auth event is about.
    owner_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # Another account the event is about, e.g. the client added to a document.
    subject_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    visibility: Mapped[str] = mapped_column(
        String(10), nullable=False, default=VISIBILITY_PRIVATE
    )
    outcome: Mapped[str] = mapped_column(
        String(10), nullable=False, default=OUTCOME_SUCCESS
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # The notification this event sent, if any.
    notification_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )

    __table_args__ = (
        # Keyset pagination walks (occurred_at, id) newest first.
        Index("ix_audit_events_occurred_at_id", "occurred_at", "id"),
        Index("ix_audit_events_owner_id", "owner_id"),
        Index("ix_audit_events_actor_id", "actor_id"),
        Index("ix_audit_events_subject_id", "subject_id"),
        Index("ix_audit_events_document_id", "document_id"),
    )


# Append-only at the database. The application never updates or deletes these
# rows; this stops anyone else who connects as the app's role too. An operator
# purging under the retention policy sets the maintenance setting for their
# transaction. A superuser can still drop the trigger: this is a guard, not a
# tamper-proof store.
APPEND_ONLY_FUNCTION = f"""
CREATE OR REPLACE FUNCTION audit_events_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' AND
       current_setting('{MAINTENANCE_SETTING}', true) = 'on' THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'audit_events is append-only (% refused)', TG_OP
        USING ERRCODE = 'insufficient_privilege';
END;
$$
"""
APPEND_ONLY_ROW_TRIGGER = """
CREATE TRIGGER audit_events_append_only
BEFORE UPDATE OR DELETE ON audit_events
FOR EACH ROW EXECUTE FUNCTION audit_events_append_only()
"""
APPEND_ONLY_TRUNCATE_TRIGGER = """
CREATE TRIGGER audit_events_no_truncate
BEFORE TRUNCATE ON audit_events
FOR EACH STATEMENT EXECUTE FUNCTION audit_events_append_only()
"""

for _sql in (APPEND_ONLY_FUNCTION, APPEND_ONLY_ROW_TRIGGER, APPEND_ONLY_TRUNCATE_TRIGGER):
    event.listen(
        AuditEvent.__table__,
        "after_create",
        # DDL formats its statement with %, so a literal one is doubled.
        DDL(_sql.replace("%", "%%")).execute_if(dialect="postgresql"),
    )
