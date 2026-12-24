"""allow exact API-key digest lookup before tenant context is available

Revision ID: 0002_api_key_auth_lookup
Revises: 0001_initial_core_schema
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002_api_key_auth_lookup"
down_revision: str | None = "0001_initial_core_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE POLICY api_keys_auth_lookup
        ON api_keys
        FOR SELECT
        TO memguard_app
        USING (
            key_hash = NULLIF(current_setting('app.api_key_hash', true), '')
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS api_keys_auth_lookup ON api_keys")
