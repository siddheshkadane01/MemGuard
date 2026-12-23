"""Health check routes."""

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from memguard import __version__
from memguard.core.config import Settings

router = APIRouter(prefix="/health", tags=["health"])


class LiveHealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    version: str
    env: str


@router.get("/live", response_model=LiveHealthResponse, summary="Liveness probe")
async def liveness(request: Request) -> LiveHealthResponse:
    """Unauthenticated liveness probe confirming the API process is running."""
    settings: Settings = request.app.state.settings
    return LiveHealthResponse(
        status="ok",
        service=settings.service_name,
        version=__version__,
        env=settings.env,
    )
