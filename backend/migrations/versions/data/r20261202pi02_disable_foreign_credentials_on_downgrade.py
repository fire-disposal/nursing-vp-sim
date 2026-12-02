"""Disable non-DeepSeek credentials before rolling back provider support.

# Manual override reason: data_only

The legacy router treats every active credential as DeepSeek and falls back to
its endpoint for an empty base_url. Once the preceding DDL drops provider, that
distinction is lost. Keep the keys but disable them before removing the column.
An upgrade never re-enables these credentials; an administrator must select the
correct provider and enable them again after returning to the Pi version.

Revision ID: r20261202pi02
Revises: r20261202pi01
"""

from alembic import op

revision = "r20261202pi02"
down_revision = "r20261202pi01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    op.execute("UPDATE api_secrets SET status = 'inactive' WHERE provider <> 'deepseek'")
