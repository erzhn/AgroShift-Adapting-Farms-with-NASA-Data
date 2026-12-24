"""index for Idempotency-Key lookups

Revision ID: c3d5f7a9b1e2
Revises: b701a4e92f10
Create Date: 2026-12-24
"""

import sqlalchemy as sa

from alembic import op

revision = "c3d5f7a9b1e2"
down_revision = "b701a4e92f10"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_audit_log_idempotency", "audit_log",
        [sa.text("(diff ->> 'scope')"), sa.text("(diff ->> 'key')")],
        postgresql_where=sa.text("action = 'idempotency'"),
    )


def downgrade() -> None:
    op.drop_index("ix_audit_log_idempotency", table_name="audit_log")
