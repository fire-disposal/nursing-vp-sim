"""Retire the standalone textbook Q&A product.

The training workflow owns patient interactions and debriefs. The separate Q&A
history is intentionally discarded; downgrade restores the schema, not its rows.

Revision ID: r20261202qa01
Revises: f2c6d9a4b1e8
Create Date: 2026-12-02
"""

import sqlalchemy as sa
from alembic import op

revision = "r20261202qa01"
down_revision = "f2c6d9a4b1e8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_table("qa_records")
    op.drop_table("qa_sessions")


def downgrade() -> None:
    op.create_table(
        "qa_sessions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_qa_sessions_user_updated", "qa_sessions", ["user_id", "updated_at"], unique=False)
    op.create_table(
        "qa_records",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("session_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["qa_sessions.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_qa_records_created_at", "qa_records", ["created_at"], unique=False)
    op.create_index("ix_qa_records_session_id", "qa_records", ["session_id"], unique=False)
    op.create_index("ix_qa_records_user_id", "qa_records", ["user_id"], unique=False)
    op.create_index("ix_qa_session_created", "qa_records", ["session_id", "created_at"], unique=False)
