"""
tests/test_extraction.py — Extraction engine tests with mocked LLM.
Run with: pytest tests/test_extraction.py -v
No API keys needed — the LLM (AsyncOpenAI client) is fully mocked.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone
from types import SimpleNamespace

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from schemas.commitment import CommitmentExtraction, UrgencyTier


# ── Helpers ────────────────────────────────────────────────────────────────────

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


def _llm_response_for(extraction: CommitmentExtraction) -> str:
    """Build the JSON string the LLM would return for a given extraction."""
    import json
    deadline_str = extraction.deadline.isoformat() if extraction.deadline else None
    return json.dumps({
        "is_commitment": extraction.is_commitment,
        "task_summary": extraction.task_summary,
        "deadline": deadline_str,
        "recipient_identity": extraction.recipient_identity,
        "urgency_classification": extraction.urgency_classification.value,
        "raw_context_snippet": extraction.raw_context_snippet,
        "confidence_score": extraction.confidence_score,
        "is_meeting": getattr(extraction, "is_meeting", False),
        "task_owner": getattr(extraction, "task_owner", "sender"),
    })


def mock_openai_client(response_text: str):
    """
    Build a mock AsyncOpenAI client whose chat.completions.create()
    returns a fake completion with the given text content.
    """
    choice = MagicMock()
    choice.message.content = response_text
    choice.finish_reason = "stop"

    completion = MagicMock()
    completion.choices = [choice]
    completion.usage = SimpleNamespace(
        total_time=0.12,
        queue_time=0.01,
        prompt_tokens=123,
        completion_tokens=45,
    )

    client = MagicMock()
    client.chat = MagicMock()
    client.chat.completions = MagicMock()
    client.chat.completions.create = AsyncMock(return_value=completion)
    return client


# ── Tests ──────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_extract_real_commitment():
    """A clear commitment message should return is_commitment=True."""
    expected = make_extraction()
    fake_client = mock_openai_client(_llm_response_for(expected))

    with patch("services.extractor._get_client", return_value=fake_client):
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
        raw_context_snippet="",
    )
    fake_client = mock_openai_client(_llm_response_for(expected))

    with patch("services.extractor._get_client", return_value=fake_client):
        from services.extractor import extract_commitment
        result = await extract_commitment("yeah sounds good lol", sender_name="Tej")

    assert result.is_commitment is False
    assert result.confidence_score < 0.5


@pytest.mark.asyncio
async def test_empty_message_returns_safe_default():
    """Empty string must never reach the LLM — returns safe default immediately."""
    from services.extractor import extract_commitment
    result = await extract_commitment("")
    assert result.is_commitment is False
    assert result.confidence_score == 0.0


@pytest.mark.asyncio
async def test_whitespace_only_message():
    """Whitespace-only messages are skipped without calling the LLM."""
    from services.extractor import extract_commitment
    result = await extract_commitment("   \n  ")
    assert result.is_commitment is False


@pytest.mark.asyncio
async def test_model_fallback_on_error():
    """
    If the primary model raises, the extractor tries fallback models.
    If all fail, it returns a safe default without raising.
    """
    fake_client = MagicMock()
    fake_client.chat = MagicMock()
    fake_client.chat.completions = MagicMock()
    fake_client.chat.completions.create = AsyncMock(side_effect=Exception("Rate limit hit"))

    with (
        patch("services.extractor._get_client", return_value=fake_client),
        patch("services.extractor._get_openrouter_client", return_value=fake_client),
        patch("services.extractor._get_together_client", return_value=fake_client),
    ):
        from services.extractor import extract_commitment
        result = await extract_commitment(
            "I'll send the report by Friday.", sender_name="Tej"
        )

    assert result.is_commitment is False
    assert result.confidence_score == 0.0


@pytest.mark.asyncio
async def test_low_confidence_returned_not_filtered():
    """
    The extractor returns low-confidence results as-is.
    The pipeline's threshold filter lives in the Slack router, not here.
    """
    expected = make_extraction(confidence_score=0.55, is_commitment=True)
    fake_client = mock_openai_client(_llm_response_for(expected))

    with patch("services.extractor._get_client", return_value=fake_client):
        from services.extractor import extract_commitment
        result = await extract_commitment("I might send that doc over later.")

    assert result.is_commitment is True
    assert result.confidence_score == 0.55


@pytest.mark.asyncio
async def test_hinglish_commitment():
    """Hinglish commitments should be extracted correctly."""
    expected = make_extraction(
        task_summary="Send report",
        deadline=datetime(2026, 5, 30, 17, 0, tzinfo=timezone.utc),
        urgency_classification=UrgencyTier.MEDIUM,
        raw_context_snippet="main kal tak report bhej deta hun",
        confidence_score=0.92,
    )
    fake_client = mock_openai_client(_llm_response_for(expected))

    with patch("services.extractor._get_client", return_value=fake_client):
        from services.extractor import extract_commitment
        result = await extract_commitment("main kal tak report bhej deta hun", sender_name="Tej")

    assert result.is_commitment is True
    assert result.task_summary == "Send report"


@pytest.mark.asyncio
async def test_markdown_fenced_json_parsed():
    """The LLM sometimes wraps JSON in ```json fences — parser must handle this."""
    import json
    expected = make_extraction(task_summary="Review PR")
    raw = f"```json\n{_llm_response_for(expected)}\n```"

    fake_client = mock_openai_client(raw)
    with patch("services.extractor._get_client", return_value=fake_client):
        from services.extractor import extract_commitment
        result = await extract_commitment("sure, I'll review the PR")

    assert result.is_commitment is True
    assert result.task_summary == "Review PR"


# ── should_skip unit tests ─────────────────────────────────────────────────────

class TestShouldSkip:
    def test_empty_string(self):
        from services.extractor import should_skip
        assert should_skip("") is True

    def test_whitespace_only(self):
        from services.extractor import should_skip
        assert should_skip("   ") is True

    def test_emoji_only(self):
        from services.extractor import should_skip
        assert should_skip("👍") is True

    def test_multiple_emojis(self):
        from services.extractor import should_skip
        assert should_skip("👍👍👍") is True

    def test_normal_english(self):
        from services.extractor import should_skip
        assert should_skip("ok") is False

    def test_hinglish(self):
        from services.extractor import should_skip
        assert should_skip("le leta hun") is False

    def test_symbols_only(self):
        from services.extractor import should_skip
        assert should_skip("!@#$%") is True


# ── Deadline parser unit tests ────────────────────────────────────────────────
# The LLM now computes deadlines and returns ISO 8601 UTC strings.
# _parse_iso_deadline handles parsing that output — these tests cover it.

class TestResolveDeadline:
    def test_none_returns_none(self):
        from services.extractor import _parse_iso_deadline
        assert _parse_iso_deadline(None) is None

    def test_null_string_returns_none(self):
        from services.extractor import _parse_iso_deadline
        assert _parse_iso_deadline("null") is None

    def test_iso_utc_z_suffix(self):
        from services.extractor import _parse_iso_deadline
        from datetime import datetime, timezone
        result = _parse_iso_deadline("2026-06-05T11:30:00Z")
        assert result == datetime(2026, 6, 5, 11, 30, tzinfo=timezone.utc)

    def test_iso_utc_offset(self):
        from services.extractor import _parse_iso_deadline
        from datetime import datetime, timezone
        result = _parse_iso_deadline("2026-06-05T11:30:00+00:00")
        assert result == datetime(2026, 6, 5, 11, 30, tzinfo=timezone.utc)

    def test_result_is_utc(self):
        from services.extractor import _parse_iso_deadline
        from datetime import timezone
        result = _parse_iso_deadline("2026-06-05T11:30:00Z")
        assert result.tzinfo == timezone.utc

    def test_empty_string_returns_none(self):
        from services.extractor import _parse_iso_deadline
        assert _parse_iso_deadline("") is None

    def test_ist_eod_iso(self):
        # 17:00 IST = 11:30 UTC — LLM should output this, we just parse it
        from services.extractor import _parse_iso_deadline
        from datetime import datetime, timezone
        result = _parse_iso_deadline("2026-06-04T11:30:00Z")
        assert result is not None
        assert result.hour == 11 and result.minute == 30

    def test_friday_eod_ist_iso(self):
        from services.extractor import _parse_iso_deadline
        from datetime import datetime, timezone
        result = _parse_iso_deadline("2026-06-05T11:30:00Z")
        assert result is not None
        assert result.weekday() == 4  # Friday


# ── Parametrised few-shot examples ────────────────────────────────────────────

FEW_SHOT_CASES = [
    ("That design looks wild! Let's grab lunch sometime next month.", False, 0.12),
    ("I will build out the FastAPI endpoints and push them before 5 PM tomorrow.", True, 0.98),
    ("Sure, I'll send you the proposal draft by end of week.", True, 0.92),
    ("lol yeah totally", False, 0.05),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("text,expected_commit,expected_conf", FEW_SHOT_CASES)
async def test_few_shot_cases(text, expected_commit, expected_conf):
    """Verify the extraction results match the blueprint's few-shot examples."""
    extraction = make_extraction(
        is_commitment=expected_commit,
        confidence_score=expected_conf,
        urgency_classification=UrgencyTier.LOW,
        raw_context_snippet="" if not expected_commit else text,
    )
    fake_client = mock_openai_client(_llm_response_for(extraction))

    with patch("services.extractor._get_client", return_value=fake_client):
        from services.extractor import extract_commitment
        result = await extract_commitment(text)

    assert result.is_commitment == expected_commit
    assert abs(result.confidence_score - expected_conf) < 0.01
