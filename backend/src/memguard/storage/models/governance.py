"""Database-backed access policy and erasure request models."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from memguard.storage.base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin


class AccessPolicy(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "access_policies"
    __table_args__ = (
        CheckConstraint(
            "scope IN ('user_private', 'agent_private', 'user_shared_agents', 'tenant_shared')",
            name="ck_access_policies_scope",
        ),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["tenant_id", "owner_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "agent_id"], ["agents.tenant_id", "agents.id"], ondelete="RESTRICT"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "created_by"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"
        ),
        Index("ix_access_policies_tenant_scope", "tenant_id", "scope", "owner_id", "agent_id"),
    )

    scope: Mapped[str] = mapped_column(String(40), nullable=False)
    owner_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    agent_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    memory_type: Mapped[str | None] = mapped_column(String(30))
    allow_read: Mapped[bool] = mapped_column(
        nullable=False, default=True, server_default=text("true")
    )
    allow_write: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("false")
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    policy_version: Mapped[str] = mapped_column(String(100), nullable=False, default="policy-v1")
    policy_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)


class ErasureRequest(UUIDPrimaryKeyMixin, TenantMixin, Base):
    __tablename__ = "erasure_requests"
    __table_args__ = (
        CheckConstraint(
            "status IN ('requested', 'processing', 'completed', 'failed')",
            name="ck_erasure_requests_status",
        ),
        CheckConstraint(
            "subject_type IN ('memory', 'candidate', 'content_hash')",
            name="ck_erasure_requests_subject_type",
        ),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["tenant_id", "requested_by"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"
        ),
        Index("ix_erasure_requests_tenant_status", "tenant_id", "status", "created_at"),
    )

    subject_type: Mapped[str] = mapped_column(String(20), nullable=False)
    memory_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    candidate_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    content_hash: Mapped[str | None] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="requested", server_default=text("'requested'")
    )
    result: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    error_message: Mapped[str | None] = mapped_column(Text)
    requested_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
