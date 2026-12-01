"""feat(audit): system-wide audit trail

Revision ID: c3d9e5a7f210
Revises: b8f3a2d61c47
Create Date: 2026-12-01 12:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'c3d9e5a7f210'
down_revision: str | Sequence[str] | None = 'b8f3a2d61c47'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Kept in step with app/features/audit/models.py, which installs the same
# trigger when the test schema is built from the models.
APPEND_ONLY_FUNCTION = """
CREATE OR REPLACE FUNCTION audit_events_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' AND
       current_setting('lexchain.audit_maintenance', true) = 'on' THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'audit_events is append-only (% refused)', TG_OP
        USING ERRCODE = 'insufficient_privilege';
END;
$$
"""


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'audit_events',
        sa.Column(
            'id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False
        ),
        sa.Column(
            'occurred_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('clock_timestamp()'),
            nullable=False,
        ),
        sa.Column('actor_id', sa.UUID(), nullable=True),
        sa.Column('actor_role', sa.String(length=20), nullable=True),
        sa.Column('actor_type', sa.String(length=10), nullable=False),
        sa.Column('action', sa.String(length=60), nullable=False),
        sa.Column('module', sa.String(length=20), nullable=False),
        sa.Column('resource_type', sa.String(length=30), nullable=True),
        sa.Column('resource_id', sa.String(length=80), nullable=True),
        sa.Column('document_id', sa.UUID(), nullable=True),
        sa.Column('owner_id', sa.UUID(), nullable=True),
        sa.Column('subject_id', sa.UUID(), nullable=True),
        sa.Column('visibility', sa.String(length=10), nullable=False),
        sa.Column('outcome', sa.String(length=10), nullable=False),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('details', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('notification_id', sa.UUID(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_audit_events_occurred_at_id', 'audit_events', ['occurred_at', 'id']
    )
    op.create_index('ix_audit_events_owner_id', 'audit_events', ['owner_id'])
    op.create_index('ix_audit_events_actor_id', 'audit_events', ['actor_id'])
    op.create_index('ix_audit_events_subject_id', 'audit_events', ['subject_id'])
    op.create_index('ix_audit_events_document_id', 'audit_events', ['document_id'])

    op.execute(APPEND_ONLY_FUNCTION)
    op.execute(
        'CREATE TRIGGER audit_events_append_only '
        'BEFORE UPDATE OR DELETE ON audit_events '
        'FOR EACH ROW EXECUTE FUNCTION audit_events_append_only()'
    )
    op.execute(
        'CREATE TRIGGER audit_events_no_truncate '
        'BEFORE TRUNCATE ON audit_events '
        'FOR EACH STATEMENT EXECUTE FUNCTION audit_events_append_only()'
    )

    # Stored by enum name, like the existing values.
    for value in (
        'ACCOUNT_ROLE_CHANGED',
        'ACCOUNT_STATUS_CHANGED',
        'PASSWORD_CHANGED',
        'INVITATION_RESPONDED',
    ):
        op.execute(f"ALTER TYPE notificationtype ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    """Downgrade schema.

    Drops the trail and everything in it. The notification enum values stay:
    Postgres cannot drop an enum value.
    """
    op.execute('DROP TABLE audit_events')
    op.execute('DROP FUNCTION audit_events_append_only()')
