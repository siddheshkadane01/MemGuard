"""add durable conflict cases for governed review"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_conflict_cases"
down_revision: str | None = "0003_memory_embeddings_1536"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "conflict_cases",
        sa.Column("left_memory_id", sa.Uuid(), nullable=False),
        sa.Column("right_memory_id", sa.Uuid(), nullable=False),
        sa.Column("subject_key", sa.String(length=300), nullable=False),
        sa.Column("status", sa.String(length=20), server_default=sa.text("'open'"), nullable=False),
        sa.Column("confidence", sa.Numeric(precision=4, scale=3), nullable=False),
        sa.Column("detection_reason", sa.Text(), nullable=False),
        sa.Column(
            "authority_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("resolution", sa.String(length=20), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("resolved_by", sa.Uuid(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "status IN ('open', 'resolved', 'dismissed')", name="ck_conflict_cases_status"
        ),
        sa.CheckConstraint(
            "resolution IN ('supersede', 'dismiss', 'confirm', 'defer') OR resolution IS NULL",
            name="ck_conflict_cases_resolution",
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1", name="ck_conflict_cases_confidence"
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "left_memory_id"],
            ["memories.tenant_id", "memories.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "right_memory_id"],
            ["memories.tenant_id", "memories.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "resolved_by"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_conflict_cases_tenant_status", "conflict_cases", ["tenant_id", "status", "created_at"]
    )
    op.create_index(
        "ix_conflict_cases_tenant_memories",
        "conflict_cases",
        ["tenant_id", "left_memory_id", "right_memory_id"],
    )
    op.execute("ALTER TABLE conflict_cases ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE conflict_cases FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY conflict_cases_tenant_isolation
        ON conflict_cases
        USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        """
    )
    op.execute("REVOKE ALL ON conflict_cases FROM PUBLIC")
    op.execute("GRANT SELECT, INSERT, UPDATE ON conflict_cases TO memguard_app")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS conflict_cases_tenant_isolation ON conflict_cases")
    op.drop_index("ix_conflict_cases_tenant_memories", table_name="conflict_cases")
    op.drop_index("ix_conflict_cases_tenant_status", table_name="conflict_cases")
    op.drop_table("conflict_cases")
