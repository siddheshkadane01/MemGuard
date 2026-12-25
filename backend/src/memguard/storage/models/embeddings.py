"""Embedding model registry (vector tables are added with the selected model)."""

from datetime import datetime
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from memguard.storage.base import Base


class EmbeddingModel(Base):
    __tablename__ = "embedding_models"
    __table_args__ = (
        CheckConstraint("dimension > 0", name="ck_embedding_models_dimension_positive"),
        CheckConstraint(
            "distance_metric IN ('cosine', 'l2', 'inner_product')",
            name="ck_embedding_models_distance_metric",
        ),
        Index(
            "uq_embedding_models_single_active",
            "is_active",
            unique=True,
            postgresql_where=text("is_active"),
        ),
    )

    model_key: Mapped[str] = mapped_column(String(200), primary_key=True)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    model_name: Mapped[str] = mapped_column(String(200), nullable=False)
    dimension: Mapped[int] = mapped_column(Integer, nullable=False)
    distance_metric: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="cosine",
        server_default=text("'cosine'"),
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class MemoryEmbedding1536(Base):
    """The locked first embedding space for M09 retrieval."""

    __tablename__ = "memory_embeddings_1536"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "memory_id"],
            ["memories.tenant_id", "memories.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["model_key"],
            ["embedding_models.model_key"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("memory_id", "model_key", name="uq_memory_embeddings_1536_memory_model"),
        UniqueConstraint("tenant_id", "id", name="uq_memory_embeddings_1536_tenant_id_id"),
        Index("ix_memory_embeddings_1536_tenant_memory", "tenant_id", "memory_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    memory_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    model_key: Mapped[str] = mapped_column(String(200), nullable=False)
    embedding: Mapped[list[float]] = mapped_column(Vector(1536), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
