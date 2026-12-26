"""Durable governance cases for contradictory canonical memories."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from memguard.storage.base import Base, TenantMixin, UUIDPrimaryKeyMixin


class ConflictCase(UUIDPrimaryKeyMixin, TenantMixin, Base):
    __tablename__ = "conflict_cases"
    __table_args__ = (
        CheckConstraint(
            "status IN ('open', 'resolved', 'dismissed')",
            name="ck_conflict_cases_status",
        ),
        CheckConstraint(
            "resolution IN ('supersede', 'dismiss', 'confirm', 'defer') OR resolution IS NULL",
            name="ck_conflict_cases_resolution",
        ),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_conflict_cases_confidence"),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["tenant_id", "left_memory_id"],
            ["memories.tenant_id", "memories.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "right_memory_id"],
            ["memories.tenant_id", "memories.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "resolved_by"],
            ["users.tenant_id", "users.id"],
            ondelete="RESTRICT",
        ),
        Index("ix_conflict_cases_tenant_status", "tenant_id", "status", "created_at"),
        Index(
            "ix_conflict_cases_tenant_memories", "tenant_id", "left_memory_id", "right_memory_id"
        ),
    )

    left_memory_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    right_memory_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    subject_key: Mapped[str] = mapped_column(String(300), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="open", server_default=text("'open'")
    )
    confidence: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False)
    detection_reason: Mapped[str] = mapped_column(Text, nullable=False)
    authority_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    resolution: Mapped[str | None] = mapped_column(String(20))
    resolution_note: Mapped[str | None] = mapped_column(Text)
    resolved_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
