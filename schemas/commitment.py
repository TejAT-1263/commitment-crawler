"""
schemas/commitment.py — Core data contract for extracted commitments.
This is the single source of truth for the shape of a commitment object
throughout the entire pipeline.
"""
from pydantic import BaseModel, Field
from datetime import datetime
from typing import Optional
from enum import Enum


class UrgencyTier(str, Enum):
    HIGH = "high"       # today / tomorrow
    MEDIUM = "medium"   # this week
    LOW = "low"         # vague horizon / someday


class CommitmentExtraction(BaseModel):
    """
    Structured output produced by the LLM extraction agent.
    Every field maps directly to a column in the `commitments` Supabase table.
    """
    is_commitment: bool = Field(
        description=(
            "True strictly if the sender explicitly OR implicitly obligated themselves "
            "to complete a concrete action for someone else. False for vague interest, "
            "casual chatter, or tasks assigned TO the sender by others."
        )
    )
    task_summary: str = Field(
        default="",
        description=(
            "Action-oriented, clear ≤8-word summary of the operational promise. "
            "Example: 'Send updated invoice to Rahul'. Empty string if is_commitment=False."
        )
    )
    deadline: Optional[datetime] = Field(
        default=None,
        description=(
            "Extracted absolute ISO 8601 timestamp for the completion window. "
            "Null if the conversational syntax is non-specific."
        )
    )
    recipient_identity: str = Field(
        default="",
        description=(
            "Name, username, or handle of the person to whom the commitment was made. "
            "Empty string if is_commitment=False."
        )
    )
    urgency_classification: UrgencyTier = Field(
        default=UrgencyTier.LOW,
        description=(
            "Urgency tier based on implicit deadline signals: "
            "'high' = today/tomorrow, 'medium' = this week, 'low' = vague."
        )
    )
    raw_context_snippet: str = Field(
        default="",
        description=(
            "The exact raw conversational substring that triggered this extraction. "
            "Used for user validation in the one-tap confirmation flow."
        )
    )
    confidence_score: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Calibrated extraction accuracy score from 0.0 to 1.0.",
    )
    is_meeting: bool = Field(
        default=False,
        description=(
            "True if the commitment involves a synchronous meeting, call, or catch-up "
            "(e.g. 'let's jump on a call', 'I'll schedule a meeting', 'can we sync tomorrow'). "
            "False for async deliverables like sending docs, reviewing PRs, etc."
        )
    )
    task_owner: str = Field(
        default="sender",
        description=(
            "'sender' if the message sender is the one doing the task. "
            "'assignee' if the sender is directing the task at a @mentioned person "
            "(e.g. 'Hey @Daemian, can you send the report?')."
        )
    )


class CommitmentRecord(CommitmentExtraction):
    """
    CommitmentExtraction + metadata added by the pipeline before DB insert.
    """
    id: Optional[str] = None
    user_id: str = Field(description="Slack user ID of the message sender")
    org_id: Optional[str] = Field(default=None, description="Organization UUID (from Slack team_id lookup)")
    channel_id: str = Field(description="Slack channel where commitment was detected")
    message_ts: str = Field(description="Slack message timestamp (unique ID)")
    source_platform: str = Field(default="slack")
    confirmed: bool = Field(default=False, description="Has user tapped 👍 to confirm?")
    completed: bool = Field(default=False, description="Has user marked as done?")
    dismissed: bool = Field(default=False, description="Has user dismissed this as not a real commitment?")
    created_at: Optional[datetime] = None
    # ── Eval feedback loop fields ─────────────────────────────────────────────
    # Stored at insert time so dismissed records can be replayed as eval cases
    # without losing the exact LLM input. See evals/LOOP.md step 7.
    original_message_text: str = Field(default="", description="Full raw message text sent to the LLM.")
    llm_context_used: str = Field(default="", description="Thread/channel context prepended to the LLM call, if any.")
