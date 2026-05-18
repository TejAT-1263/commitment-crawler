"""
tests/test_extraction.py — Extraction engine tests with mocked LLM.
Run with: pytest tests/test_extraction.py -v
No API keys needed — the LLM is mocked.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# Skip entire module if pydantic_ai not installed (CI / sandbox without full deps)
pydantic_ai = pytest.importorskip("pydantic_ai", reason="pydantic_ai not installed")

from schemas.commitment import CommitmentExtraction, UrgencyTier


# ── Fixtures ───────────────────────────────────────────────────────────────────

def make_extraction(**kwargs) -> CommitmentExtraction:
    defaults = dict(
        is_commitment=True,
        task_summary="Send proposal to client",
        deadline=datetime(2026, 5, 21, 17, 0, tzinfo=timezone.utc),
        recipient_identity="client",
        urgency_classification=UrgencyTier.HIGH,
        raw_context_snippet="I'll send you the proposal by Thursday 5 PM.",
        confidence_score=0.97,
    )
    defaults.update(kwargs)
    return CommitmentExtraction(**defaults)


# ── Mock agent helper ──────────────────────────────────────────────────────────

def mock_agent_result(extraction: CommitmentExtraction):
    """Returns a mock that mimics pydantic_ai Agent.run() return value."""
    result = MagicMock()
    result.data = extraction
    return result


# ── Tests ──────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_extract_real_commitment():
    """A clear commitment message should return is_commitment=True."""
    expected = make_extraction()

    with patch("services.extractor._build_agent") as mock_build:
        mock_agent = MagicMock()
        mock_agent.run = AsyncMock(return_value=mock_agent_result(expected))
        mock_build.return_value = mock_agent

        from services.extractor import extract_commitment
        result = await extract_commitment(
            "I'll send you the proposal by Thursday 5 PM.",
            sender_name="Tej",
        )

    assert result.is_commitment is True
    assert result.confidence_score == 0.97
    assert result.urgency_classification == UrgencyTier.HIGH


@pytest.mark.asyncio
async def test_extract_casual_message():
    """Casual messages should return is_commitment=False."""
    expected = make_extraction(
        is_commitment=False,
        task_summary="",
        confidence_score=0.08,
        urgency_classification=UrgencyTier.LOW,
    )

    with patch("services.extractor._build_agent") as mock_build:
        mock_agent = MagicMock()
        mock_agent.run = AsyncMock(return_value=mock_agent_result(expected))
        mock_build.return_value = mock_agent

        from services.extractor import extract_commitment
        result = await extract_commitment("yeah sounds good lol", sender_name="Tej")

    assert result.is_commitment is False
    assert result.confidence_score < 0.5


@pytest.mark.asyncio
async def test_empty_message_returns_safe_default():
    """Empty string should never hit the LLM — returns safe default immediately."""
    from services.extractor import extract_commitment
    result = await extract_commitment("")
    assert result.is_commitment is False
    assert result.confidence_score == 0.0


@pytest.mark.asyncio
async def test_whitespace_only_message():
    from services.extractor import extract_commitment
    result = await extract_commitment("   \n  ")
    assert result.is_commitment is False


@pytest.mark.asyncio
async def test_model_fallback_on_error():
    """
    If the primary model raises, the extractor should try fallback models
    and eventually return a safe default if all fail.
    """
    with patch("services.extractor._build_agent") as mock_build:
        mock_agent = MagicMock()
        mock_agent.run = AsyncMock(side_effect=Exception("Rate limit hit"))
        mock_build.return_value = mock_agent

        from services.extractor import extract_commitment
        result = await extract_commitment(
            "I'll send the report by Friday.", sender_name="Tej"
        )

    # Should not raise — returns safe default
    assert result.is_commitment is False
    assert result.confidence_score == 0.0


@pytest.mark.asyncio
async def test_low_confidence_flagged_but_returned():
    """
    Low confidence extractions (< 0.75) should still be returned —
    the threshold filter happens in the router, not the extractor.
    """
    expected = make_extraction(confidence_score=0.55, is_commitment=True)

    with patch("services.extractor._build_agent") as mock_build:
        mock_agent = MagicMock()
        mock_agent.run = AsyncMock(return_value=mock_agent_result(expected))
        mock_build.return_value = mock_agent

        from services.extractor import extract_commitment
        result = await extract_commitment("I might send that doc over later.")

    assert result.is_commitment is True
    assert result.confidence_score == 0.55


# ── Parametrised few-shot examples from the blueprint ─────────────────────────

FEW_SHOT_CASES = [
    (
        "That design looks wild! Let's grab lunch sometime next month.",
        False, 0.12,
    ),
    (
        "I will build out the FastAPI endpoints and push them before 5 PM tomorrow.",
        True, 0.98,
    ),
    (
        "Sure, I'll send you the proposal draft by end of week.",
        True, 0.92,
    ),
    (
        "lol yeah totally",
        False, 0.05,
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("text,expected_commit,expected_conf", FEW_SHOT_CASES)
async def test_few_shot_cases(text, expected_commit, expected_conf):
    """Verify the extraction results match the blueprint's few-shot examples."""
    extraction = make_extraction(
        is_commitment=expected_commit,
        confidence_score=expected_conf,
        urgency_classification=UrgencyTier.LOW,
    )

    with patch("services.extractor._build_agent") as mock_build:
        mock_agent = MagicMock()
        mock_agent.run = AsyncMock(return_value=mock_agent_result(extraction))
        mock_build.return_value = mock_agent

        from services.extractor import extract_commitment
        result = await extract_commitment(text)

    assert result.is_commitment == expected_commit
    assert abs(result.confidence_score - expected_conf) < 0.01
