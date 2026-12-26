"""Append-only audit event persistence."""

from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from memguard.core.context import AuthContext
from memguard.storage.models import AuditEvent, Memory, MemoryCandidate
from memguard.storage.repositories.access import (
    candidate_access_filter,
    memory_access_filter,
)


class AuditRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def append(self, event: AuditEvent) -> AuditEvent:
        self._session.add(event)
        await self._session.flush()
        return event

    async def list_for_memory(
        self,
        memory_id: UUID,
        *,
        context: AuthContext,
        limit: int = 100,
    ) -> list[AuditEvent]:
        if limit < 1:
            raise ValueError("limit must be positive.")
        result = await self._session.scalars(
            select(AuditEvent)
            .join(
                Memory,
                (AuditEvent.tenant_id == Memory.tenant_id) & (AuditEvent.memory_id == Memory.id),
            )
            .where(
                AuditEvent.memory_id == memory_id,
                AuditEvent.tenant_id == context.tenant_id,
                memory_access_filter(context),
            )
            .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
            .limit(limit)
        )
        return list(result.all())

    async def list_for_candidate(
        self,
        candidate_id: UUID,
        *,
        context: AuthContext,
        limit: int = 100,
    ) -> list[AuditEvent]:
        if limit < 1:
            raise ValueError("limit must be positive.")
        result = await self._session.scalars(
            select(AuditEvent)
            .join(
                MemoryCandidate,
                (AuditEvent.tenant_id == MemoryCandidate.tenant_id)
                & (AuditEvent.candidate_id == MemoryCandidate.id),
            )
            .where(
                AuditEvent.candidate_id == candidate_id,
                AuditEvent.tenant_id == context.tenant_id,
                candidate_access_filter(context),
            )
            .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
            .limit(limit)
        )
        return list(result.all())

    async def list_visible(
        self,
        *,
        context: AuthContext,
        limit: int = 100,
        offset: int = 0,
    ) -> list[AuditEvent]:
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100.")
        if offset < 0:
            raise ValueError("offset must not be negative.")
        result = await self._session.scalars(
            select(AuditEvent)
            .outerjoin(
                Memory,
                (AuditEvent.tenant_id == Memory.tenant_id) & (AuditEvent.memory_id == Memory.id),
            )
            .outerjoin(
                MemoryCandidate,
                (AuditEvent.tenant_id == MemoryCandidate.tenant_id)
                & (AuditEvent.candidate_id == MemoryCandidate.id),
            )
            .where(
                AuditEvent.tenant_id == context.tenant_id,
                or_(
                    and_(
                        AuditEvent.memory_id.is_not(None),
                        memory_access_filter(context),
                    ),
                    and_(
                        AuditEvent.candidate_id.is_not(None),
                        candidate_access_filter(context),
                    ),
                ),
            )
            .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.all())
