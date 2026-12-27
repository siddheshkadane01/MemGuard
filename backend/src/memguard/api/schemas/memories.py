"""Memory, candidate, search, and audit API DTOs."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

MemoryType = Literal["working", "episodic", "semantic", "procedural"]
VolatilityClass = Literal[
    "volatile_ephemeral",
    "time_bounded",
    "durable",
    "permanent_until_revoked",
]


class CandidateCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    memory_type: MemoryType
    volatility_class: VolatilityClass
    subject_key: str | None = Field(default=None, max_length=300)
    content: str = Field(min_length=1, max_length=8000)
    source_type: str = Field(default="api", min_length=1, max_length=50)
    source_ref: str | None = Field(default=None, max_length=1000)
    evidence_excerpt: str | None = Field(default=None, max_length=1000)
    source_authority: float = Field(default=0.8, ge=0, le=1)
    confidence: float = Field(default=0.8, ge=0, le=1)
    explicit_request: bool = False
    valid_until: datetime | None = None


class CandidateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: str
    memory_type: str
    volatility_class: str
    subject_key: str | None
    content: str
    content_hash: str
    source_type: str
    source_ref: str | None
    source_authority: float
    admission_score: float | None
    decision_reason: str | None
    policy_version: str | None
    admitted_memory_id: UUID | None
    created_at: datetime
    updated_at: datetime
    reviewed_by: UUID | None = None
    reviewed_at: datetime | None = None


class AdmissionDecisionResponse(BaseModel):
    candidate_id: UUID
    status: str
    score: float
    reason: str
    policy_version: str
    memory_id: UUID | None = None


class CandidateSubmissionResponse(BaseModel):
    candidate: CandidateResponse
    decision: AdmissionDecisionResponse


class CandidateReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["admit", "reject"]
    reason: str = Field(min_length=1, max_length=500)
    explicit_correction: bool = False
    valid_until: datetime | None = None


class ConflictResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    left_memory_id: UUID
    right_memory_id: UUID
    subject_key: str
    status: str
    confidence: float
    detection_reason: str
    authority_snapshot: dict[str, Any]
    resolution: str | None
    resolution_note: str | None
    resolved_by: UUID | None
    resolved_at: datetime | None
    created_at: datetime


class ConflictResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolution: Literal["dismiss", "confirm", "defer"]
    note: str | None = Field(default=None, max_length=500)


class AccessPolicyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: Literal["user_private", "agent_private", "user_shared_agents", "tenant_shared"]
    owner_id: UUID | None = None
    agent_id: UUID | None = None
    memory_type: MemoryType | None = None
    allow_read: bool = True
    allow_write: bool = False
    expires_at: datetime | None = None
    policy_version: str = Field(default="policy-v1", min_length=1, max_length=100)
    policy_metadata: dict[str, Any] = Field(default_factory=dict)


class AccessPolicyPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allow_read: bool | None = None
    allow_write: bool | None = None
    expires_at: datetime | None = None
    policy_version: str | None = Field(default=None, min_length=1, max_length=100)
    policy_metadata: dict[str, Any] | None = None


class AccessPolicyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    scope: str
    owner_id: UUID | None
    agent_id: UUID | None
    memory_type: str | None
    allow_read: bool
    allow_write: bool
    expires_at: datetime | None
    policy_version: str
    policy_metadata: dict[str, Any]
    created_by: UUID
    created_at: datetime
    updated_at: datetime


class ErasureRequestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_type: Literal["memory", "candidate", "content_hash"]
    memory_id: UUID | None = None
    candidate_id: UUID | None = None
    content_hash: str | None = Field(default=None, min_length=64, max_length=64)
    reason: str = Field(min_length=1, max_length=500)


class ErasureRequestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    subject_type: str
    memory_id: UUID | None
    candidate_id: UUID | None
    content_hash: str | None
    reason: str
    status: str
    result: dict[str, Any]
    error_message: str | None
    requested_by: UUID
    completed_at: datetime | None
    created_at: datetime


class MemoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    owner_id: UUID
    agent_id: UUID | None
    scope: str
    memory_type: str
    volatility_class: str
    subject_key: str | None
    content: str
    summary: str | None
    content_hash: str
    confidence: float
    trust_level: float
    importance: float
    status: str
    valid_from: datetime
    valid_until: datetime | None
    expires_at: datetime | None
    extra_metadata: dict[str, Any]
    version: int
    created_at: datetime
    updated_at: datetime


class MemoryPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    change_reason: str = Field(min_length=1, max_length=500)
    content: str | None = Field(default=None, min_length=1, max_length=8000)
    summary: str | None = Field(default=None, max_length=8000)
    confidence: float | None = Field(default=None, ge=0, le=1)
    trust_level: float | None = Field(default=None, ge=0, le=1)
    importance: float | None = Field(default=None, ge=0, le=1)
    subject_key: str | None = Field(default=None, max_length=300)
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    expires_at: datetime | None = None
    extra_metadata: dict[str, Any] | None = None


class MemoryFlag(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500)


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query_text: str | None = Field(default=None, max_length=2000)
    query_vector: list[float] | None = Field(default=None, min_length=1536, max_length=1536)
    top_k: int = Field(default=10, ge=1, le=50)
    include_score_breakdown: bool = False


class SearchResult(BaseModel):
    memory: MemoryResponse
    score: float
    vector_score: float
    text_score: float
    vector_rank: int | None
    text_rank: int | None
    disposition: str = "apply"
    score_breakdown: dict[str, float] | None = None


class HistoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    version_number: int
    snapshot: dict[str, Any]
    change_reason: str
    actor_id: UUID | None
    created_at: datetime


class AuditEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    memory_id: UUID | None
    candidate_id: UUID | None
    actor_id: UUID | None
    event_type: str
    policy_version: str | None
    event_data: dict[str, Any]
    request_id: str | None
    created_at: datetime
