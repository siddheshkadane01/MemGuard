"""add database-backed policies and erasure requests"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005_policies_and_erasure"
down_revision: str | None = "0004_conflict_cases"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _tenant_rls(table_name: str) -> None:
    op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"""
        CREATE POLICY {table_name}_tenant_isolation ON {table_name}
        USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        """
    )
    op.execute(f"REVOKE ALL ON {table_name} FROM PUBLIC")


def upgrade() -> None:
    op.create_table(
        "access_policies",
        sa.Column("scope", sa.String(length=40), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=True),
        sa.Column("agent_id", sa.Uuid(), nullable=True),
        sa.Column("memory_type", sa.String(length=30), nullable=True),
        sa.Column("allow_read", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("allow_write", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("policy_version", sa.String(length=100), nullable=False),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "scope IN ('user_private', 'agent_private', 'user_shared_agents', 'tenant_shared')",
            name="ck_access_policies_scope",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "owner_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "agent_id"], ["agents.tenant_id", "agents.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "created_by"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_access_policies_tenant_scope",
        "access_policies",
        ["tenant_id", "scope", "owner_id", "agent_id"],
    )
    op.create_table(
        "erasure_requests",
        sa.Column("subject_type", sa.String(length=20), nullable=False),
        sa.Column("memory_id", sa.Uuid(), nullable=True),
        sa.Column("candidate_id", sa.Uuid(), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "status", sa.String(length=20), server_default=sa.text("'requested'"), nullable=False
        ),
        sa.Column(
            "result",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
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
            "status IN ('requested', 'processing', 'completed', 'failed')",
            name="ck_erasure_requests_status",
        ),
        sa.CheckConstraint(
            "subject_type IN ('memory', 'candidate', 'content_hash')",
            name="ck_erasure_requests_subject_type",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "requested_by"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_erasure_requests_tenant_status",
        "erasure_requests",
        ["tenant_id", "status", "created_at"],
    )
    _tenant_rls("access_policies")
    _tenant_rls("erasure_requests")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON access_policies TO memguard_app")
    op.execute("GRANT SELECT, INSERT, UPDATE ON erasure_requests TO memguard_app")
    op.execute(
        "GRANT DELETE ON memories, memory_candidates, memory_sources, memory_versions, "
        "memory_relations, memory_embeddings_1536 TO memguard_app"
    )


def downgrade() -> None:
    op.execute(
        "REVOKE DELETE ON memories, memory_candidates, memory_sources, memory_versions, "
        "memory_relations, memory_embeddings_1536 FROM memguard_app"
    )
    op.execute("DROP POLICY IF EXISTS erasure_requests_tenant_isolation ON erasure_requests")
    op.execute("DROP POLICY IF EXISTS access_policies_tenant_isolation ON access_policies")
    op.drop_index("ix_erasure_requests_tenant_status", table_name="erasure_requests")
    op.drop_table("erasure_requests")
    op.drop_index("ix_access_policies_tenant_scope", table_name="access_policies")
    op.drop_table("access_policies")
