"""Candidate, canonical memory, provenance, version, and relation models."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from memguard.storage.base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin

SCOPE_CHECK = "scope IN ('user_private', 'agent_private', 'user_shared_agents', 'tenant_shared')"
MEMORY_TYPE_CHECK = "memory_type IN ('working', 'episodic', 'semantic', 'procedural')"
VOLATILITY_CHECK = (
    "volatility_class IN ('volatile_ephemeral', 'time_bounded', 'durable', "
    "'permanent_until_revoked')"
)


class MemoryCandidate(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "memory_candidates"
    __table_args__ = (
        CheckConstraint(SCOPE_CHECK, name="ck_memory_candidates_scope"),
        CheckConstraint(MEMORY_TYPE_CHECK, name="ck_memory_candidates_memory_type"),
        CheckConstraint(VOLATILITY_CHECK, name="ck_memory_candidates_volatility_class"),
        CheckConstraint(
            "status IN ('pending', 'admitted', 'rejected', 'needs_review', 'duplicate', 'expired')",
            name="ck_memory_candidates_status",
        ),
        CheckConstraint(
            "status <> 'admitted' OR admitted_memory_id IS NOT NULL",
            name="ck_memory_candidates_admitted_memory_required",
        ),
        CheckConstraint(
            "source_authority >= 0 AND source_authority <= 1",
            name="ck_memory_candidates_source_authority",
        ),
        CheckConstraint(
            "admission_score IS NULL OR (admission_score >= 0 AND admission_score <= 1)",
            name="ck_memory_candidates_admission_score",
        ),
        CheckConstraint(
            "injection_risk IS NULL OR (injection_risk >= 0 AND injection_risk <= 1)",
            name="ck_memory_candidates_injection_risk",
        ),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["tenant_id", "owner_id"],
            ["users.tenant_id", "users.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "agent_id"],
            ["agents.tenant_id", "agents.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "admitted_memory_id"],
            ["memories.tenant_id", "memories.id"],
            ondelete="RESTRICT",
            use_alter=True,
            name="fk_memory_candidates_admitted_memory",
        ),
        UniqueConstraint("tenant_id", "id", name="uq_memory_candidates_tenant_id_id"),
        Index("ix_memory_candidates_tenant_owner_status", "tenant_id", "owner_id", "status"),
        Index(
            "uq_memory_candidates_tenant_idempotency",
            "tenant_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )

    owner_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    agent_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    scope: Mapped[str] = mapped_column(String(40), nullable=False)
    memory_type: Mapped[str] = mapped_column(String(30), nullable=False)
    volatility_class: Mapped[str] = mapped_column(String(40), nullable=False)
    subject_key: Mapped[str | None] = mapped_column(String(300))
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_type: Mapped[str] = mapped_column(String(50), nullable=False)
    source_ref: Mapped[str | None] = mapped_column(String(1000))
    evidence_excerpt: Mapped[str | None] = mapped_column(Text)
    source_authority: Mapped[float] = mapped_column(
        Numeric(4, 3),
        nullable=False,
        default=0.5,
        server_default=text("0.5"),
    )
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )
    admission_score: Mapped[float | None] = mapped_column(Numeric(5, 3))
    score_breakdown: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    decision_reason: Mapped[str | None] = mapped_column(Text)
    policy_version: Mapped[str | None] = mapped_column(String(100))
    pii_flags: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    injection_risk: Mapped[float | None] = mapped_column(Numeric(4, 3))
    admitted_memory_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    idempotency_key: Mapped[str | None] = mapped_column(String(200))
    reviewed_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Memory(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "memories"
    __table_args__ = (
        CheckConstraint(SCOPE_CHECK, name="ck_memories_scope"),
        CheckConstraint(
            "memory_type IN ('working', 'episodic', 'semantic', 'procedural')",
            name="ck_memories_memory_type",
        ),
        CheckConstraint(
            "volatility_class IN ('time_bounded', 'durable', 'permanent_until_revoked')",
            name="ck_memories_volatility_class",
        ),
        CheckConstraint(
            "status IN ('active', 'flagged', 'superseded', 'expired', 'archived', 'deleted')",
            name="ck_memories_status",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_memories_confidence",
        ),
        CheckConstraint(
            "trust_level >= 0 AND trust_level <= 1",
            name="ck_memories_trust_level",
        ),
        CheckConstraint(
            "importance >= 0 AND importance <= 1",
            name="ck_memories_importance",
        ),
        CheckConstraint("version > 0", name="ck_memories_version_positive"),
        CheckConstraint(
            "valid_until IS NULL OR valid_until > valid_from",
            name="ck_memories_validity_order",
        ),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["tenant_id", "owner_id"],
            ["users.tenant_id", "users.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "agent_id"],
            ["agents.tenant_id", "agents.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("tenant_id", "id", name="uq_memories_tenant_id_id"),
        Index(
            "ix_memories_tenant_owner_status_type_expiry",
            "tenant_id",
            "owner_id",
            "status",
            "memory_type",
            "expires_at",
        ),
        Index(
            "ix_memories_active_subject",
            "tenant_id",
            "owner_id",
            "subject_key",
            postgresql_where=text("status = 'active'"),
        ),
        Index(
            "ix_memories_active_content_hash",
            "tenant_id",
            "owner_id",
            "content_hash",
            postgresql_where=text("status = 'active'"),
        ),
        Index(
            "ix_memories_expiry",
            "status",
            "expires_at",
            postgresql_where=text("expires_at IS NOT NULL"),
        ),
        Index("ix_memories_search_tsv", "search_tsv", postgresql_using="gin"),
    )

    owner_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    agent_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    scope: Mapped[str] = mapped_column(String(40), nullable=False)
    memory_type: Mapped[str] = mapped_column(String(30), nullable=False)
    volatility_class: Mapped[str] = mapped_column(String(40), nullable=False)
    subject_key: Mapped[str | None] = mapped_column(String(300))
    content: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    confidence: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False)
    trust_level: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False)
    importance: Mapped[float] = mapped_column(
        Numeric(4, 3),
        nullable=False,
        default=0.5,
        server_default=text("0.5"),
    )
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="active",
        server_default=text("'active'"),
    )
    valid_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_accessed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    extra_metadata: Mapped[dict[str, Any]] = mapped_column(
        "extra_metadata",
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    search_tsv: Mapped[Any] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('english', coalesce(content, '') || ' ' || coalesce(summary, ''))",
            persisted=True,
        ),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
    )


class MemorySource(UUIDPrimaryKeyMixin, TenantMixin, Base):
    __tablename__ = "memory_sources"
    __table_args__ = (
        CheckConstraint(
            "source_authority >= 0 AND source_authority <= 1",
            name="ck_memory_sources_authority",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "memory_id"],
            ["memories.tenant_id", "memories.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("tenant_id", "id", name="uq_memory_sources_tenant_id_id"),
        Index("ix_memory_sources_tenant_memory", "tenant_id", "memory_id"),
    )

    memory_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_type: Mapped[str] = mapped_column(String(50), nullable=False)
    source_ref: Mapped[str | None] = mapped_column(String(1000))
    evidence_excerpt: Mapped[str | None] = mapped_column(Text)
    source_authority: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False)
    content_hash: Mapped[str | None] = mapped_column(String(64))
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class MemoryVersion(UUIDPrimaryKeyMixin, TenantMixin, Base):
    __tablename__ = "memory_versions"
    __table_args__ = (
        CheckConstraint("version_number > 0", name="ck_memory_versions_number_positive"),
        ForeignKeyConstraint(
            ["tenant_id", "memory_id"],
            ["memories.tenant_id", "memories.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "tenant_id",
            "memory_id",
            "version_number",
            name="uq_memory_versions_memory_number",
        ),
        Index("ix_memory_versions_tenant_memory", "tenant_id", "memory_id"),
    )

    memory_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    change_reason: Mapped[str] = mapped_column(Text, nullable=False)
    actor_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class MemoryRelation(UUIDPrimaryKeyMixin, TenantMixin, Base):
    __tablename__ = "memory_relations"
    __table_args__ = (
        CheckConstraint(
            "relation_type IN ('supersedes', 'contradicts', 'consolidated_from', "
            "'derived_from', 'confirms')",
            name="ck_memory_relations_type",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_memory_relations_confidence",
        ),
        CheckConstraint("from_memory_id <> to_memory_id", name="ck_memory_relations_not_self"),
        ForeignKeyConstraint(
            ["tenant_id", "from_memory_id"],
            ["memories.tenant_id", "memories.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "to_memory_id"],
            ["memories.tenant_id", "memories.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "from_memory_id",
            "to_memory_id",
            "relation_type",
            name="uq_memory_relations_edge",
        ),
        Index("ix_memory_relations_tenant_from", "tenant_id", "from_memory_id"),
        Index("ix_memory_relations_tenant_to", "tenant_id", "to_memory_id"),
    )

    from_memory_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    to_memory_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    relation_type: Mapped[str] = mapped_column(String(30), nullable=False)
    confidence: Mapped[float] = mapped_column(
        Numeric(4, 3),
        nullable=False,
        default=1.0,
        server_default=text("1.0"),
    )
    reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
