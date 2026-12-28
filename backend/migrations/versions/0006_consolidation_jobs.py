"""add tenant-scoped idempotent consolidation jobs"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006_consolidation_jobs"
down_revision: str | None = "0005_policies_and_erasure"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "consolidation_jobs",
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("job_type", sa.String(length=50), nullable=False),
        sa.Column(
            "status", sa.String(length=20), server_default=sa.text("'queued'"), nullable=False
        ),
        sa.Column(
            "source_memory_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "result",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued', 'processing', 'completed', 'failed')",
            name="ck_consolidation_jobs_status",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "requested_by"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "idempotency_key", name="uq_consolidation_jobs_tenant_idempotency"
        ),
    )
    op.create_index(
        "ix_consolidation_jobs_tenant_status",
        "consolidation_jobs",
        ["tenant_id", "status", "created_at"],
    )
    op.execute("ALTER TABLE consolidation_jobs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE consolidation_jobs FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY consolidation_jobs_tenant_isolation ON consolidation_jobs
        USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        """
    )
    op.execute("REVOKE ALL ON consolidation_jobs FROM PUBLIC")
    op.execute("GRANT SELECT, INSERT, UPDATE ON consolidation_jobs TO memguard_app")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS consolidation_jobs_tenant_isolation ON consolidation_jobs")
    op.drop_index("ix_consolidation_jobs_tenant_status", table_name="consolidation_jobs")
    op.drop_table("consolidation_jobs")
