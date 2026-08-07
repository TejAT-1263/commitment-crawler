"""
tests/test_guardrails.py — Output guardrails on untrusted LLM output.

No network, no API key, no model. Pure boundary checks on _build_extraction,
so these run in CI on every commit unlike evals/ which costs Groq calls.

The model's output is untrusted input to the rest of the pipeline: task_summary
becomes a Google Calendar event title, deadline drives the accountability
scheduler, and confidence_score gates whether the user is notified at all.
"""
from datetime import datetime, timedelta, timezone

import pytest

from services.extractor import (
    _build_extraction,
    _sanitize_deadline,
    MAX_DEADLINE_DAYS,
    MAX_DEADLINE_PAST_HOURS,
    MAX_TASK_SUMMARY_CHARS,
    MAX_RECIPIENT_CHARS,
)

NOW = datetime(2026, 6, 4, 5, 5, 0, tzinfo=timezone.utc)


def _payload(**overrides) -> dict:
    base = {
        "is_commitment": True,
        "task_summary": "Send the report",
        "deadline": "2026-06-05T11:30:00Z",
        "recipient_identity": "Priya",
        "urgency_classification": "medium",
        "raw_context_snippet": "I'll send the report by Friday",
        "confidence_score": 0.9,
        "is_meeting": False,
        "task_owner": "sender",
    }
    base.update(overrides)
    return base


# ── confidence_score ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,expected", [
    (5.0, 1.0),        # hallucinated over-confidence must not sail past the gate
    (99, 1.0),
    (-1.0, 0.0),
    (1.0, 1.0),
    (0.0, 0.0),
    (0.87, 0.87),
])
def test_confidence_clamped_to_unit_interval(raw, expected):
    ex = _build_extraction(_payload(confidence_score=raw), now=NOW)
    assert ex.confidence_score == pytest.approx(expected)


@pytest.mark.parametrize("junk", ["high", None, "", [], {}])
def test_confidence_non_numeric_falls_to_zero(junk):
    ex = _build_extraction(_payload(confidence_score=junk), now=NOW)
    assert ex.confidence_score == 0.0


def test_confidence_nan_falls_to_zero():
    ex = _build_extraction(_payload(confidence_score=float("nan")), now=NOW)
    assert ex.confidence_score == 0.0


# ── deadline bounds ───────────────────────────────────────────────────────────

def test_deadline_beyond_horizon_dropped():
    far = NOW + timedelta(days=MAX_DEADLINE_DAYS + 1)
    assert _sanitize_deadline(far, NOW) is None


def test_deadline_at_horizon_kept():
    edge = NOW + timedelta(days=MAX_DEADLINE_DAYS - 1)
    assert _sanitize_deadline(edge, NOW) == edge


def test_deadline_far_in_past_dropped():
    """A past deadline would fire a 'you missed this' nudge immediately."""
    past = NOW - timedelta(hours=MAX_DEADLINE_PAST_HOURS + 1)
    assert _sanitize_deadline(past, NOW) is None


def test_deadline_slightly_past_tolerated():
    """Clock skew / 'EOD today' resolved a few minutes ago is legitimate."""
    recent = NOW - timedelta(minutes=5)
    assert _sanitize_deadline(recent, NOW) == recent


def test_hallucinated_year_dropped_but_commitment_survives():
    ex = _build_extraction(
        _payload(deadline="2400-01-01T00:00:00Z"), now=NOW
    )
    assert ex.deadline is None
    assert ex.is_commitment is True


def test_unparseable_deadline_becomes_none():
    ex = _build_extraction(_payload(deadline="whenever I feel like it"), now=NOW)
    assert ex.deadline is None


# ── free-text bounds ──────────────────────────────────────────────────────────

def test_task_summary_truncated():
    ex = _build_extraction(_payload(task_summary="x" * 5000), now=NOW)
    assert len(ex.task_summary) <= MAX_TASK_SUMMARY_CHARS


def test_recipient_identity_truncated():
    ex = _build_extraction(_payload(recipient_identity="y" * 5000), now=NOW)
    assert len(ex.recipient_identity) <= MAX_RECIPIENT_CHARS


# ── enum coercion ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("junk", ["critical", "URGENT", "", None, 7])
def test_unknown_urgency_falls_back_to_low(junk):
    ex = _build_extraction(_payload(urgency_classification=junk), now=NOW)
    assert ex.urgency_classification.value == "low"


@pytest.mark.parametrize("junk", ["manager", "", None, 7, "SENDER "])
def test_unknown_task_owner_falls_back_to_sender(junk):
    ex = _build_extraction(_payload(task_owner=junk), now=NOW)
    assert ex.task_owner == "sender"


def test_task_owner_assignee_preserved():
    ex = _build_extraction(_payload(task_owner="assignee"), now=NOW)
    assert ex.task_owner == "assignee"


# ── missing / malformed payloads ──────────────────────────────────────────────

def test_empty_payload_is_safe_default():
    ex = _build_extraction({}, now=NOW)
    assert ex.is_commitment is False
    assert ex.confidence_score == 0.0
    assert ex.deadline is None


def test_commitment_without_summary_falls_back_to_snippet():
    ex = _build_extraction(
        _payload(task_summary="", raw_context_snippet="kal tak kar deta hoon"),
        now=NOW,
    )
    assert ex.task_summary == "kal tak kar deta hoon"
