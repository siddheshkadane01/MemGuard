"""add the locked 1536-dimensional memory embedding table

Revision ID: 0003_memory_embeddings_1536
Revises: 0002_api_key_auth_lookup
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0003_memory_embeddings_1536"
down_revision: str | None = "0002_api_key_auth_lookup"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ACTIVE_MODEL_KEY = "openai:text-embedding-3-small:v1"


def upgrade() -> None:
    op.create_table(
        "memory_embeddings_1536",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("memory_id", sa.Uuid(), nullable=False),
        sa.Column("model_key", sa.String(length=200), nullable=False),
        sa.Column("embedding", Vector(1536), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "memory_id"],
            ["memories.tenant_id", "memories.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["model_key"],
            ["embedding_models.model_key"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "memory_id", "model_key", name="uq_memory_embeddings_1536_memory_model"
        ),
        sa.UniqueConstraint("tenant_id", "id", name="uq_memory_embeddings_1536_tenant_id_id"),
    )
    op.create_index(
        "ix_memory_embeddings_1536_tenant_memory",
        "memory_embeddings_1536",
        ["tenant_id", "memory_id"],
    )
    op.execute(
        """
        CREATE INDEX ix_memory_embeddings_1536_hnsw_cosine
        ON memory_embeddings_1536
        USING hnsw (embedding vector_cosine_ops)
        WHERE model_key = 'openai:text-embedding-3-small:v1'
        """
    )
    op.execute("ALTER TABLE memory_embeddings_1536 ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE memory_embeddings_1536 FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY memory_embeddings_1536_tenant_isolation
        ON memory_embeddings_1536
        USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        """
    )
    op.execute("REVOKE ALL ON memory_embeddings_1536 FROM PUBLIC")
    op.execute("GRANT SELECT, INSERT, UPDATE ON memory_embeddings_1536 TO memguard_app")


def downgrade() -> None:
    op.execute(
        "DROP POLICY IF EXISTS memory_embeddings_1536_tenant_isolation ON memory_embeddings_1536"
    )
    op.execute("DROP INDEX IF EXISTS ix_memory_embeddings_1536_hnsw_cosine")
    op.drop_index("ix_memory_embeddings_1536_tenant_memory", table_name="memory_embeddings_1536")
    op.drop_table("memory_embeddings_1536")
