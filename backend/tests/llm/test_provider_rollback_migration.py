"""A rollback must not route foreign-provider credentials through the old client."""

import runpy
from pathlib import Path

import pytest
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

from models import ApiSecret


@pytest.mark.parametrize("deepseek_status", ["active", "degraded"])
def test_provider_downgrade_disables_only_foreign_credentials(pg_session, deepseek_status):
    migration = runpy.run_path(
        str(
            Path(__file__).resolve().parents[2]
            / "migrations/versions/data/r20261202pi02_disable_foreign_credentials_on_downgrade.py"
        )
    )
    secrets = [
        ApiSecret(label="rollback-openai", provider="openai", api_key="fake-openai", base_url="", status="active"),
        ApiSecret(
            label="rollback-anthropic", provider="anthropic", api_key="fake-anthropic", base_url="", status="degraded"
        ),
        ApiSecret(
            label="rollback-deepseek", provider="deepseek", api_key="fake-deepseek", base_url="", status=deepseek_status
        ),
    ]
    pg_session.add_all(secrets)
    pg_session.flush()
    before = [(secret.api_key, secret.provider, secret.base_url, secret.status) for secret in secrets]
    context = MigrationContext.configure(connection=pg_session.connection())

    with Operations.context(context):
        migration["upgrade"]()
        pg_session.expire_all()
        assert [(secret.api_key, secret.provider, secret.base_url, secret.status) for secret in secrets] == before

        migration["downgrade"]()
        pg_session.expire_all()
        assert [secret.status for secret in secrets] == ["inactive", "inactive", deepseek_status]
        assert [(secret.api_key, secret.provider, secret.base_url) for secret in secrets] == [row[:3] for row in before]

        migration["upgrade"]()
        pg_session.expire_all()
        assert [secret.status for secret in secrets] == ["inactive", "inactive", deepseek_status]
