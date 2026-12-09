"""
tests/test_notifier.py — Notifier DM block builder tests.
Run with: pytest tests/test_notifier.py -v
No API keys needed — Slack client is mocked.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from schemas.commitment import CommitmentExtraction, UrgencyTier


def make_extraction(**kwargs):
    defaults = dict(
        is_commitment=True,
        task_summary="Send invoice to Rahul",
        deadline=datetime(2026, 5, 20, 17, 0, tzinfo=timezone.utc),
        recipient_identity="Rahul",
        urgency_classification=UrgencyTier.HIGH,
        raw_context_snippet="I'll send the invoice to Rahul by Tuesday.",
        confidence_score=0.97,
    )
    defaults.update(kwargs)
    return CommitmentExtraction(**defaults)


class TestConfirmationDM:

    @pytest.mark.asyncio
    async def test_dm_sent_successfully(self):
        extraction = make_extraction()
        mock_client = AsyncMock()
        mock_client.conversations_open = AsyncMock(return_value={"channel": {"id": "D0BOTDM"}})
        mock_client.chat_postMessage = AsyncMock(return_value={"ok": True})

        from services.notifier import send_confirmation_dm
        result = await send_confirmation_dm(
            user_id="U012AB3CD",
            extraction=extraction,
            record_id="rec-uuid-1234",
            slack_client=mock_client,
        )

        assert result is True
        # With no channel_id the notifier opens a bot DM with the user and posts there.
        mock_client.conversations_open.assert_awaited_once_with(users=["U012AB3CD"])
        mock_client.chat_postMessage.assert_called_once()
        call_kwargs = mock_client.chat_postMessage.call_args.kwargs
        assert call_kwargs["channel"] == "D0BOTDM"

    @pytest.mark.asyncio
    async def test_dm_blocks_contain_task(self):
        extraction = make_extraction(task_summary="Review UI mockups for Sarah")
        mock_client = AsyncMock()
        mock_client.chat_postMessage = AsyncMock(return_value={"ok": True})

        from services.notifier import send_confirmation_dm
        await send_confirmation_dm("U012", extraction, "rec-1", slack_client=mock_client)

        call_kwargs = mock_client.chat_postMessage.call_args.kwargs
        blocks_str = str(call_kwargs.get("blocks", ""))
        assert "Review UI mockups for Sarah" in blocks_str

    @pytest.mark.asyncio
    async def test_dm_contains_confirm_and_dismiss_buttons(self):
        extraction = make_extraction()
        mock_client = AsyncMock()
        mock_client.chat_postMessage = AsyncMock(return_value={"ok": True})

        from services.notifier import send_confirmation_dm
        await send_confirmation_dm("U012", extraction, "rec-1", slack_client=mock_client)

        call_kwargs = mock_client.chat_postMessage.call_args.kwargs
        blocks_str = str(call_kwargs.get("blocks", ""))
        assert "confirm_commitment" in blocks_str
        assert "dismiss_commitment" in blocks_str

    @pytest.mark.asyncio
    async def test_dm_fails_gracefully_on_slack_error(self):
        extraction = make_extraction()
        mock_client = AsyncMock()
        mock_client.chat_postMessage = AsyncMock(side_effect=Exception("Slack API error"))

        from services.notifier import send_confirmation_dm
        result = await send_confirmation_dm("U012", extraction, "rec-1", slack_client=mock_client)

        # Should return False, not raise
        assert result is False


class TestAccountabilityFollowup:

    @pytest.mark.asyncio
    async def test_followup_dm_sent(self):
        mock_client = AsyncMock()
        mock_client.chat_postMessage = AsyncMock(return_value={"ok": True})

        from services.notifier import send_accountability_followup
        result = await send_accountability_followup(
            user_id="U012AB3CD",
            record_id="rec-uuid-1234",
            task_summary="Send proposal to client",
            slack_client=mock_client,
        )

        assert result is True
        call_kwargs = mock_client.chat_postMessage.call_args.kwargs
        blocks_str = str(call_kwargs.get("blocks", ""))
        assert "mark_completed" in blocks_str
        assert "delay_commitment" in blocks_str
