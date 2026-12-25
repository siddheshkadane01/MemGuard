"""Initial orchestration boundary for guarded extraction and admission."""

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from memguard.core.context import AuthContext
from memguard.memory.admission import AdmissionDecision, AdmissionEngine
from memguard.memory.extraction import extract_candidate
from memguard.providers.base import LLMProvider
from memguard.storage.models import MemoryCandidate
from memguard.storage.repositories.candidates import CandidateRepository


class MemoryManager:
    """Coordinate M07 extraction and M08 persistence without exposing SDK types."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def extract_and_admit(
        self,
        text: str,
        *,
        provider: LLMProvider,
        context: AuthContext,
        source_type: str,
        source_ref: str | None = None,
        explicit_request: bool = False,
        valid_until: datetime | None = None,
        request_id: str | None = None,
    ) -> AdmissionDecision:
        extraction = await extract_candidate(text, provider=provider)
        candidate = MemoryCandidate(
            tenant_id=context.tenant_id,
            owner_id=context.user_id,
            agent_id=context.agent_id,
            scope="user_private",
            memory_type=extraction.candidate.memory_type,
            volatility_class=extraction.candidate.volatility_class,
            subject_key=extraction.candidate.subject_key,
            content=extraction.candidate.content,
            content_hash=extraction.content_hash,
            source_type=source_type,
            source_ref=source_ref,
            evidence_excerpt=extraction.candidate.evidence_excerpt,
            source_authority=0.8 if explicit_request else 0.5,
            admission_score=extraction.candidate.confidence,
            pii_flags=list(extraction.scan.flags),
            injection_risk=extraction.injection.score,
        )
        await CandidateRepository(self._session).add(candidate)
        return await AdmissionEngine(self._session).admit(
            candidate.id,
            context=context,
            explicit_request=explicit_request,
            valid_until=valid_until,
            request_id=request_id,
        )
