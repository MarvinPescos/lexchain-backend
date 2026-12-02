"""The audit trail's vocabulary. The full event inventory is in docs/audit-trail.md."""

# Modules: the part of the system an event belongs to.
MODULE_AUTH = "auth"
MODULE_ADMIN = "admin"
MODULE_DOCUMENTS = "documents"
MODULE_SHARING = "sharing"
MODULE_ECOPY = "ecopy"
MODULE_PROCESSING = "processing"
MODULE_INTEGRITY = "integrity"

MODULES = (
    MODULE_AUTH,
    MODULE_ADMIN,
    MODULE_DOCUMENTS,
    MODULE_SHARING,
    MODULE_ECOPY,
    MODULE_PROCESSING,
    MODULE_INTEGRITY,
)

OUTCOME_SUCCESS = "success"
OUTCOME_FAILURE = "failure"
OUTCOMES = (OUTCOME_SUCCESS, OUTCOME_FAILURE)

# Who did it: a signed-in account, LexChain itself (a worker or a check), or
# an unauthenticated caller (a failed sign-in: who tried is not known).
ACTOR_USER = "user"
ACTOR_SYSTEM = "system"
ACTOR_ANONYMOUS = "anonymous"

# Who may read it, besides its actor, owner and subject.
# private: only those three. lawyers: every lawyer — firm-wide administration
# and alerts that are already sent to every lawyer.
VISIBILITY_PRIVATE = "private"
VISIBILITY_LAWYERS = "lawyers"

# Resource types.
RESOURCE_ACCOUNT = "account"
RESOURCE_INVITATION = "invitation"
RESOURCE_DOCUMENT = "document"
RESOURCE_PARTY = "party"
RESOURCE_ECOPY_REQUEST = "ecopy_request"
RESOURCE_CHAIN = "chain"
RESOURCE_BACKUPS = "backups"

# === Actions ===
AUTH_SIGN_UP = "auth.sign_up"
AUTH_SIGN_IN = "auth.sign_in"
AUTH_SIGN_OUT = "auth.sign_out"
AUTH_PASSWORD_RESET = "auth.password_reset"
AUTH_EMAIL_VERIFIED = "auth.email_verified"

ADMIN_INVITATION_CREATED = "admin.invitation_created"
ADMIN_INVITATION_REVOKED = "admin.invitation_revoked"
ADMIN_ROLE_CHANGED = "admin.role_changed"
ADMIN_USER_DEACTIVATED = "admin.user_deactivated"
ADMIN_USER_REACTIVATED = "admin.user_reactivated"
ADMIN_BACKUPS_VERIFIED = "admin.backups_verified"
ADMIN_CHAIN_RECONCILED = "admin.chain_reconciled"

# Document lifecycle actions are "document.<lifecycle action>", one per
# DocumentStageChange row: document.open, document.finalize, ...
DOCUMENT_PREFIX = "document."
DOCUMENT_ANCHORED = "document.anchored"

SHARING_PARTY_ADDED = "sharing.party_added"
SHARING_PARTY_INVITED_BY_EMAIL = "sharing.party_invited_by_email"
SHARING_INVITATION_RESENT = "sharing.invitation_resent"
SHARING_PARTY_REMOVED = "sharing.party_removed"
SHARING_INVITATION_ACCEPTED = "sharing.invitation_accepted"
SHARING_INVITATION_DECLINED = "sharing.invitation_declined"
SHARING_INVITATION_CLAIMED = "sharing.invitation_claimed"

# E-copy actions are "ecopy.<EcopyEvent action>", one per EcopyEvent row.
ECOPY_PREFIX = "ecopy."

PROCESSING_RETRIED = "processing.retried"
PROCESSING_AWAITING_REVIEW = "processing.awaiting_review"
PROCESSING_COMPLETED = "processing.completed"
PROCESSING_FAILED = "processing.failed"

INTEGRITY_LIVE_FILE_TAMPERED = "integrity.live_file_tampered"
INTEGRITY_RECORD_ALTERED = "integrity.record_altered"
INTEGRITY_ARCHIVE_PROBLEM = "integrity.archive_problem"
INTEGRITY_ANCHORED_RECORD_MISSING = "integrity.anchored_record_missing"
INTEGRITY_ANCHOR_CORRECTED = "integrity.anchor_corrected"
INTEGRITY_DOCUMENT_DELETED = "integrity.document_deleted"

# Session setting that lets an operator purge rows; see the trigger in models.
MAINTENANCE_SETTING = "lexchain.audit_maintenance"

# Read API.
PAGE_LIMIT_DEFAULT = 50
PAGE_LIMIT_MAX = 100
