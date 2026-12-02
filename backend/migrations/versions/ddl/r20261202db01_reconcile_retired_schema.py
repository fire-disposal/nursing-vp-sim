"""Reconcile schema drift already present before the patient-runtime reform.

The retired scenario runtime has no ORM models or callers; its five st_* tables
and the unused scores.score_scale column remained in the migration chain. Remove
that schema, and supply the assignment FK / LLM log index already declared by
the application. No history-taking rows or historical emotion timestamps change.

Downgrade recreates the previous schema, including scenario constraints and
indexes. It cannot recover rows removed with the retired tables or column.
The persona_platform_merge_log rollback evidence is deliberately preserved.

Revision ID: r20261202db01
Revises: r20261202pi02
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "r20261202db01"
down_revision = "r20261202pi02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("st_session_requests", "st_events", "st_sessions", "st_assets", "st_packs"):
        op.drop_table(table)
    op.drop_column("scores", "score_scale")
    op.drop_constraint("fk_assignments_case_id", "assignments", type_="foreignkey")
    op.create_foreign_key("fk_assignments_case_id", "assignments", "cases", ["case_id"], ["id"], ondelete="RESTRICT")
    op.create_index("ix_llm_call_logs_secret_id", "llm_call_logs", ["secret_id"])


def downgrade() -> None:
    op.drop_index("ix_llm_call_logs_secret_id", table_name="llm_call_logs")
    op.drop_constraint("fk_assignments_case_id", "assignments", type_="foreignkey")
    op.create_foreign_key("fk_assignments_case_id", "assignments", "cases", ["case_id"], ["id"])
    op.add_column("scores", sa.Column("score_scale", sa.Integer(), nullable=True))

    op.create_table(
        "st_packs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("key", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("content", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.UniqueConstraint("key", name="uq_st_packs_key"),
    )
    op.create_index("ix_st_packs_published", "st_packs", ["published"])

    op.create_table(
        "st_assets",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("pack_key", sa.String(120), nullable=False),
        sa.Column("asset_id", sa.String(64), nullable=False),
        sa.Column("filename", sa.String(200), nullable=False, server_default=sa.text("''")),
        sa.Column("mime_type", sa.String(40), nullable=False, server_default=sa.text("'application/octet-stream'")),
        sa.Column("file_size", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("pack_key", "asset_id", name="uq_st_assets_pack_asset"),
    )
    op.create_index("ix_st_assets_pack", "st_assets", ["pack_key"])

    op.create_table(
        "st_sessions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("pack_key", sa.String(120), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default=sa.text("'active'")),
        sa.Column("report", JSONB(), nullable=True),
        sa.Column("meta", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("pack_content", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("pack_version", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.CheckConstraint("status IN ('active', 'completed', 'abandoned')", name="ck_st_sessions_status"),
    )
    op.create_index("ix_st_sessions_user", "st_sessions", ["user_id"])
    op.create_index("ix_st_sessions_status", "st_sessions", ["status"])

    op.create_table(
        "st_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("session_id", sa.Integer(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("payload", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.CheckConstraint(
            "kind IN ('session_opened', 'turn_committed', 'clarification_exchange', 'hint_requested', 'session_closed')",
            name="ck_st_events_kind",
        ),
        sa.UniqueConstraint("session_id", "seq", name="uq_st_events_session_seq"),
    )
    op.create_index("ix_st_events_session_kind", "st_events", ["session_id", "kind"])

    op.create_table(
        "st_session_requests",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("session_id", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("input_sha", sa.String(64), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("result", JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.CheckConstraint("kind IN ('turn', 'close')", name="ck_st_session_requests_kind"),
        sa.UniqueConstraint("session_id", "request_id", name="uq_st_session_requests_session_request"),
    )
    op.create_index("ix_st_session_requests_session", "st_session_requests", ["session_id"])
