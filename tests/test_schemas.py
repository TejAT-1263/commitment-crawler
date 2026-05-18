"""
tests/test_schemas.py — Schema validation tests.
Run with: pytest tests/test_schemas.py -v
No API keys needed.
"""
import pytest
from datetime import datetime, timezone
from pydantic import ValidationError

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from schemas.commitment import (
    CommitmentExtraction,
    CommitmentRecord,
    UrgencyTier,
)


class TestCommitmentExtraction:

    def test_valid_commitment(self):
        ext = CommitmentExtraction(
            is_commitment=True,
            task_summary="Send invoice to Rahul",
            deadline=datetime(2026, 5, 20, 17, 0, tzinfo=timezone.utc),
            recipient_identity="Rahul",
            urgency_classification=UrgencyTier.HIGH,
            raw_context_snippet="I will send the invoice to Rahul by 5 PM tomorrow.",
            confidence_score=0.97,
        )
        assert ext.is_commitment is True
        assert ext.task_summary == "Send invoice to Rahul"
        assert ext.urgency_classification == UrgencyTier.HIGH
        assert ext.confidence_score == 0.97

    def test_not_a_commitment(self):
        ext = CommitmentExtraction(
            is_commitment=False,
            confidence_score=0.08,
        )
        assert ext.is_commitment is False
        assert ext.task_summary == ""
        assert ext.deadline is None

    def test_confidence_score_bounds(self):
        # Valid bounds
        CommitmentExtraction(is_commitment=False, confidence_score=0.0)
        CommitmentExtraction(is_commitment=False, confidence_score=1.0)

        # Out of bounds — should raise
        with pytest.raises(ValidationError):
            CommitmentExtraction(is_commitment=False, confidence_score=1.1)
        with pytest.raises(ValidationError):
            CommitmentExtraction(is_commitment=False, confidence_score=-0.1)

    def test_urgency_enum_values(self):
        assert UrgencyTier.HIGH.value == "high"
        assert UrgencyTier.MEDIUM.value == "medium"
        assert UrgencyTier.LOW.value == "low"

    def test_invalid_urgency_raises(self):
        with pytest.raises(ValidationError):
            CommitmentExtraction(
                is_commitment=True,
                urgency_classification="critical",  # not a valid tier
                confidence_score=0.9,
            )

    def test_commitment_record_requires_user_fields(self):
        ext = CommitmentExtraction(
            is_commitment=True,
            task_summary="Push fix to main",
            confidence_score=0.95,
            urgency_classification=UrgencyTier.HIGH,
        )
        record = CommitmentRecord(
            **ext.model_dump(),
            user_id="U012AB3CD",
            channel_id="C012AB3CD",
            message_ts="1234567890.123456",
        )
        assert record.user_id == "U012AB3CD"
        assert record.source_platform == "slack"
        assert record.confirmed is False
        assert record.completed is False

    def test_model_dump_serialises_enum(self):
        ext = CommitmentExtraction(
            is_commitment=True,
            urgency_classification=UrgencyTier.MEDIUM,
            confidence_score=0.8,
        )
        data = ext.model_dump()
        # Enum should serialise to its value for DB storage
        assert data["urgency_classification"] == UrgencyTier.MEDIUM
