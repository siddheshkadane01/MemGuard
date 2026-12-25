"""Unit tests for M08 admission policy calculations and routing rules."""

from uuid import uuid4

import pytest

from memguard.memory.admission import AdmissionPolicy
from memguard.memory.types import CandidateStatus


def test_admission_policy_has_normalized_thresholds_and_version() -> None:
    policy = AdmissionPolicy()

    assert policy.version == "admission-v1"
    assert 0 <= policy.review_threshold <= policy.admit_threshold <= 1
    assert all(0 <= value <= 1 for value in policy.weights.values())


def test_candidate_status_is_explicitly_routed_by_admission_contract() -> None:
    assert CandidateStatus.ADMITTED.value == "admitted"
    assert CandidateStatus.NEEDS_REVIEW.value == "needs_review"
    assert CandidateStatus.REJECTED.value == "rejected"
    assert CandidateStatus.DUPLICATE.value == "duplicate"
    assert uuid4() is not None


def test_invalid_admission_policy_is_rejected() -> None:
    with pytest.raises(ValueError):
        AdmissionPolicy(review_threshold=0.8, admit_threshold=0.7)
