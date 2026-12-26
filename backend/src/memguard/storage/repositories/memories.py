"""Tenant-scoped canonical memory persistence with version snapshots."""

from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from memguard.core.context import AuthContext
from memguard.core.exceptions import (
    AuthorizationError,
    NotFoundError,
    ValidationError,
    VersionConflictError,
)
from memguard.memory.types import (
    ActorRole,
    MemoryStatus,
    TransitionActor,
    validate_memory_transition,
)
from memguard.storage.models import AuditEvent, Memory, MemoryVersion
from memguard.storage.repositories.access import has_admin_access, memory_access_filter

_MUTABLE_FIELDS = frozenset(
    {
        "content",
        "summary",
        "content_hash",
        "confidence",
        "trust_level",
        "importance",
        "status",
        "valid_from",
        "valid_until",
        "expires_at",
        "last_validated_at",
        "last_accessed_at",
        "extra_metadata",
        "subject_key",
    }
)


def snapshot_memory(memory: Memory) -> dict[str, Any]:
    return {
        "id": str(memory.id),
        "tenant_id": str(memory.tenant_id),
        "owner_id": str(memory.owner_id),
        "agent_id": str(memory.agent_id) if memory.agent_id is not None else None,
        "scope": memory.scope,
        "memory_type": memory.memory_type,
        "volatility_class": memory.volatility_class,
        "subject_key": memory.subject_key,
        "content": memory.content,
        "summary": memory.summary,
        "content_hash": memory.content_hash,
        "confidence": float(memory.confidence),
        "trust_level": float(memory.trust_level),
        "importance": float(memory.importance),
        "status": memory.status,
        "valid_from": memory.valid_from.isoformat(),
        "valid_until": memory.valid_until.isoformat() if memory.valid_until else None,
        "expires_at": memory.expires_at.isoformat() if memory.expires_at else None,
        "last_validated_at": (
            memory.last_validated_at.isoformat() if memory.last_validated_at else None
        ),
        "last_accessed_at": (
            memory.last_accessed_at.isoformat() if memory.last_accessed_at else None
        ),
        "extra_metadata": memory.extra_metadata,
        "version": memory.version,
        "created_at": memory.created_at.isoformat(),
        "updated_at": memory.updated_at.isoformat(),
    }


class MemoryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, memory: Memory) -> Memory:
        self._session.add(memory)
        await self._session.flush()
        return memory

    async def get(self, memory_id: UUID, *, context: AuthContext) -> Memory | None:
        return await self._session.scalar(
            select(Memory).where(
                Memory.id == memory_id,
                Memory.tenant_id == context.tenant_id,
                memory_access_filter(context),
            )
        )

    async def list_memories(
        self,
        *,
        context: AuthContext,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Memory]:
        if limit < 1 or limit > 100:
            raise ValidationError("limit must be between 1 and 100.")
        if offset < 0:
            raise ValidationError("offset must not be negative.")
        result = await self._session.scalars(
            select(Memory)
            .where(
                Memory.tenant_id == context.tenant_id,
                memory_access_filter(context),
            )
            .order_by(Memory.created_at.desc(), Memory.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.all())

    async def update(
        self,
        memory_id: UUID,
        *,
        expected_version: int,
        changes: dict[str, object],
        change_reason: str,
        actor: TransitionActor,
        context: AuthContext | None,
        request_id: str | None = None,
    ) -> Memory:
        if expected_version < 1:
            raise ValidationError("expected_version must be positive.")
        if not change_reason.strip():
            raise ValidationError("change_reason must not be empty.")
        if not changes:
            raise ValidationError("At least one memory field must be updated.")
        invalid_fields = set(changes) - _MUTABLE_FIELDS
        if invalid_fields:
            raise ValidationError(
                "Unsupported memory fields.",
                details={"fields": sorted(invalid_fields)},
            )

        if actor.role is ActorRole.OWNER:
            if context is None or actor.actor_id != context.user_id:
                raise AuthorizationError()
        elif actor.role is ActorRole.ADMIN:
            if (
                context is None
                or actor.actor_id != context.user_id
                or not has_admin_access(context)
            ):
                raise AuthorizationError()
        elif actor.role is ActorRole.AGENT:
            if context is None or actor.actor_id != context.agent_id:
                raise AuthorizationError()
        elif context is not None or actor.role not in {
            ActorRole.SYSTEM,
            ActorRole.WORKER,
            ActorRole.GOVERNANCE,
            ActorRole.ERASURE_JOB,
            ActorRole.REVALIDATION,
        }:
            raise AuthorizationError()

        statement = select(Memory).where(Memory.id == memory_id)
        if context is not None:
            statement = statement.where(
                Memory.tenant_id == context.tenant_id,
                memory_access_filter(context),
            )
        memory = await self._session.scalar(statement.with_for_update())
        if memory is None:
            raise NotFoundError()
        if memory.version != expected_version:
            raise VersionConflictError(
                expected_version=expected_version,
                actual_version=memory.version,
            )

        if actor.role is ActorRole.AGENT and actor.actor_id != memory.agent_id:
            raise AuthorizationError()
        if actor.role is ActorRole.ERASURE_JOB and set(changes) != {"status"}:
            raise AuthorizationError()
        if actor.role is ActorRole.AGENT and set(changes) != {"status"}:
            raise AuthorizationError()

        if "status" in changes:
            requested_status = changes["status"]
            if not isinstance(requested_status, str):
                raise ValidationError("Memory status must be a string.")
            try:
                target_status = MemoryStatus(requested_status)
            except ValueError as exc:
                raise ValidationError("Unknown memory status.") from exc
            validate_memory_transition(
                MemoryStatus(memory.status),
                target_status,
                actor,
                owner_id=memory.owner_id,
            )
            changes = {**changes, "status": target_status.value}

        old_version = memory.version
        latest_snapshot_version = await self._session.scalar(
            select(func.max(MemoryVersion.version_number)).where(
                MemoryVersion.tenant_id == memory.tenant_id,
                MemoryVersion.memory_id == memory.id,
            )
        )
        snapshot_version = max(
            old_version,
            int(latest_snapshot_version or 0) + 1,
        )
        self._session.add(
            MemoryVersion(
                tenant_id=memory.tenant_id,
                memory_id=memory.id,
                version_number=snapshot_version,
                snapshot=snapshot_memory(memory),
                change_reason=change_reason,
                actor_id=actor.actor_id,
            )
        )

        result = await self._session.execute(
            update(Memory)
            .where(
                Memory.id == memory_id,
                Memory.version == expected_version,
            )
            .values(
                **changes,
                version=Memory.version + 1,
                updated_at=func.now(),
            )
            .returning(Memory)
            .execution_options(synchronize_session=False)
        )
        updated = result.scalar_one_or_none()
        if updated is None:
            raise VersionConflictError(
                expected_version=expected_version,
                actual_version=memory.version,
            )

        self._session.add(
            AuditEvent(
                tenant_id=memory.tenant_id,
                memory_id=memory.id,
                actor_id=actor.actor_id,
                event_type="memory.updated",
                event_data={
                    "from_version": old_version,
                    "to_version": old_version + 1,
                    "changed_fields": sorted(changes),
                    "actor_role": actor.role.value,
                },
                request_id=request_id,
            )
        )
        await self._session.flush()
        await self._session.refresh(updated)
        return updated

    async def list_versions(
        self,
        memory_id: UUID,
        *,
        context: AuthContext,
    ) -> list[MemoryVersion]:
        result = await self._session.scalars(
            select(MemoryVersion)
            .join(
                Memory,
                (MemoryVersion.tenant_id == Memory.tenant_id)
                & (MemoryVersion.memory_id == Memory.id),
            )
            .where(MemoryVersion.memory_id == memory_id)
            .where(
                Memory.tenant_id == context.tenant_id,
                memory_access_filter(context),
            )
            .order_by(MemoryVersion.version_number.desc())
        )
        return list(result.all())
