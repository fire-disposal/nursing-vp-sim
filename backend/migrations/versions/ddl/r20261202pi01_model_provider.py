"""Declare native model providers for the patient agent runtime.

Revision ID: r20261202pi01
Revises: r20261202qa01
"""

import sqlalchemy as sa
from alembic import op

revision = "r20261202pi01"
down_revision = "r20261202qa01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("api_secrets", sa.Column("provider", sa.String(24), nullable=False, server_default="deepseek"))


def downgrade() -> None:
    op.drop_column("api_secrets", "provider")
