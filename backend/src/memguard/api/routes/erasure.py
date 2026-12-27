"""End-to-end erasure request API."""

from fastapi import APIRouter, Request, status

from memguard.api.dependencies import CurrentAuth, DbSession
from memguard.api.schemas.memories import ErasureRequestCreate, ErasureRequestResponse
from memguard.core.config import Settings
from memguard.governance.erasure import request_erasure

router = APIRouter(prefix="/erasure-requests", tags=["governance"])


@router.post("", response_model=ErasureRequestResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_erasure_request(
    payload: ErasureRequestCreate,
    request: Request,
    session: DbSession,
    context: CurrentAuth,
) -> ErasureRequestResponse:
    settings = request.app.state.settings
    redis_url = settings.redis_url if isinstance(settings, Settings) else None
    erasure = await request_erasure(
        session,
        context=context,
        subject_type=payload.subject_type,
        memory_id=payload.memory_id,
        candidate_id=payload.candidate_id,
        content_hash=payload.content_hash,
        reason=payload.reason,
        redis_url=redis_url,
    )
    return ErasureRequestResponse.model_validate(erasure)
