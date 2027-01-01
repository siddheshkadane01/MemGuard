"""add metadata for admin-managed API keys

Revision ID: 0007_admin_api_key_management
Revises: 0006_consolidation_jobs
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_admin_api_key_management"
down_revision: str | None = "0006_consolidation_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "api_keys",
        sa.Column(
            "name",
            sa.String(length=100),
            server_default=sa.text("'API key'"),
            nullable=False,
        ),
    )
    op.add_column("api_keys", sa.Column("description", sa.String(length=500), nullable=True))
    op.add_column("api_keys", sa.Column("key_prefix", sa.String(length=16), nullable=True))
    op.execute("GRANT INSERT, UPDATE ON api_keys TO memguard_app")


def downgrade() -> None:
    op.execute("REVOKE INSERT, UPDATE ON api_keys FROM memguard_app")
    op.drop_column("api_keys", "key_prefix")
    op.drop_column("api_keys", "description")
    op.drop_column("api_keys", "name")
