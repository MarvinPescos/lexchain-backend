import enum
import uuid
from typing import TYPE_CHECKING

from app.infrastructure.database import Base, TimestampMixin
from sqlalchemy import JSON, Boolean, ForeignKey, String, Text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.features.users.models import User


class NotificationType(str, enum.Enum):
    PARTY_ADDED = "party_added"
    PARTY_REMOVED = "party_removed"
    DOCUMENT_RECORDED = "document_recorded"
    DOCUMENT_PROCESSED = "document_processed"
    DOCUMENT_FAILED = "document_failed"
    # Activity on a working draft in Google Docs.
    DRAFT_COMMENT = "draft_comment"
    DRAFT_REPLY = "draft_reply"
    DRAFT_RESOLVED = "draft_resolved"
    DRAFT_REOPENED = "draft_reopened"
    # Requests for the unwatermarked signed copy.
    ECOPY_REQUESTED = "ecopy_requested"
    ECOPY_APPROVED = "ecopy_approved"
    ECOPY_DECLINED = "ecopy_declined"
    ECOPY_DELIVERY_FAILED = "ecopy_delivery_failed"
    # A record the chain says should exist is gone from the database.
    ANCHORED_RECORD_MISSING = "anchored_record_missing"
    # The scheduled check found a live file that differs from the chain.
    LIVE_FILE_TAMPERED = "live_file_tampered"
    # A metadata, snapshot or lifecycle value differs from the chain.
    RECORD_ALTERED = "record_altered"
    # A recovery copy is gone or bad, so restore won't work for that document.
    ARCHIVE_PROBLEM = "archive_problem"
    # The contract owner key replaced an anchor or changed who may write.
    ANCHOR_CORRECTED = "anchor_corrected"
    # A document row is gone, whether or not it was ever finalized.
    DOCUMENT_DELETED = "document_deleted"
    # Account changes made by someone else, or a password reset. Sent by the
    # audit trail with the event that records them.
    ACCOUNT_ROLE_CHANGED = "account_role_changed"
    ACCOUNT_STATUS_CHANGED = "account_status_changed"
    PASSWORD_CHANGED = "password_changed"
    # A client accepted or declined the owner's invitation to a document.
    INVITATION_RESPONDED = "invitation_responded"


class Notification(Base, TimestampMixin):
    __tablename__ = "notifications"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    type: Mapped[NotificationType] = mapped_column(
        SAEnum(NotificationType), nullable=False
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    event_metadata: Mapped[dict] = mapped_column(JSON, default=dict)

    user: Mapped["User"] = relationship(back_populates="notifications")
