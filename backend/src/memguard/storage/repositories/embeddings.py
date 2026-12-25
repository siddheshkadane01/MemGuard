"""Tenant-scoped writes for the locked 1536-dimensional embedding store."""

from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from memguard.core.context import AuthContext
from memguard.core.exceptions import NotFoundError, ValidationError
from memguard.providers.base import EmbeddingModelSpec
from memguard.storage.models import EmbeddingModel, Memory, MemoryEmbedding1536
from memguard.storage.repositories.access import memory_access_filter


class EmbeddingRepository:
    """Persist embeddings only for visible, active memories in the right space."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def upsert(
        self,
        memory_id: UUID,
        vector: list[float],
        *,
        spec: EmbeddingModelSpec,
        context: AuthContext,
    ) -> MemoryEmbedding1536:
        self._validate_vector(vector, spec)
        await self._validate_model(spec)
        memory = await self._session.scalar(
            select(Memory).where(
                Memory.id == memory_id,
                Memory.tenant_id == context.tenant_id,
                Memory.status == "active",
                memory_access_filter(context),
            )
        )
        if memory is None:
            raise NotFoundError()

        embedding = await self._session.scalar(
            select(MemoryEmbedding1536).where(
                MemoryEmbedding1536.tenant_id == context.tenant_id,
                MemoryEmbedding1536.memory_id == memory_id,
                MemoryEmbedding1536.model_key == spec.model_key,
            )
        )
        if embedding is None:
            embedding = MemoryEmbedding1536(
                id=uuid4(),
                tenant_id=context.tenant_id,
                memory_id=memory_id,
                model_key=spec.model_key,
                embedding=vector,
            )
            self._session.add(embedding)
        else:
            embedding.embedding = vector
        await self._session.flush()
        return embedding

    async def get(
        self,
        memory_id: UUID,
        *,
        model_key: str,
        context: AuthContext,
    ) -> MemoryEmbedding1536 | None:
        return await self._session.scalar(
            select(MemoryEmbedding1536)
            .join(Memory, Memory.id == MemoryEmbedding1536.memory_id)
            .where(
                MemoryEmbedding1536.tenant_id == context.tenant_id,
                MemoryEmbedding1536.memory_id == memory_id,
                MemoryEmbedding1536.model_key == model_key,
                memory_access_filter(context),
            )
        )

    async def _validate_model(self, spec: EmbeddingModelSpec) -> None:
        model = await self._session.scalar(
            select(EmbeddingModel).where(EmbeddingModel.model_key == spec.model_key)
        )
        if model is None or model.dimension != spec.dimension:
            raise ValidationError(
                "Embedding model is not registered with the expected dimension.",
                details={"model_key": spec.model_key, "dimension": spec.dimension},
            )
        if spec.dimension != 1536:
            raise ValidationError(
                "M09 only supports the locked 1536-dimensional embedding table.",
                details={"dimension": spec.dimension},
            )

    @staticmethod
    def _validate_vector(vector: list[float], spec: EmbeddingModelSpec) -> None:
        if len(vector) != spec.dimension:
            raise ValidationError(
                "Embedding vector dimension does not match the model specification.",
                details={"expected": spec.dimension, "actual": len(vector)},
            )
        if not all(isinstance(value, (int, float)) for value in vector):
            raise ValidationError("Embedding vector must contain only numeric values.")
