"""Embedding model registry (vector tables are added with the selected model)."""

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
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
