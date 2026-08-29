"""
growth/reddit/classifier.py

LLM classifier that reads a Reddit post and returns a structured
RedditOpportunity — scoring the pain fit, the ICP match, the
self-promotion risk, and drafting a reply when appropriate.

Uses pydantic-ai with the same model routing as the rest of the app,
so OpenRouter / Groq / Anthropic all work transparently.
"""
from __future__ import annotations

from pydantic import BaseModel, Field
from pydantic_ai import Agent
from pydantic_ai.models.openai import OpenAIModel
import praw

from config import settings


# ── Output schema ─────────────────────────────────────────────────────
class RedditOpportunity(BaseModel):
    is_opportunity: bool = Field(
        description=(
            "True if this post represents a genuine pain-point that "
            "Commitment Crawler directly solves and is worth engaging with."
        )
    )
    problem_score: int = Field(
        ge=0, le=10,
        description=(
            "How clearly does this post describe the commitment / "
            "accountability gap in Slack? "
            "0 = unrelated, 10 = describes our exact problem perfectly."
        ),
    )
    icp_score: int = Field(
        ge=0, le=10,
        description=(
            "How closely does the author match our ICP "
            "(team lead, ops, sales, agency owner, founder running a Slack team)? "
            "0 = not at all, 10 = perfect match."
        ),
    )
    commercial_intent: int = Field(
        ge=0, le=10,
        description=(
            "How likely is this person to pay for a solution? "
            "0 = just venting, 10 = actively evaluating tools."
        ),
    )
    self_promotion_risk: int = Field(
        ge=0, le=10,
        description=(
            "How risky would it be to mention Commitment Crawler in a reply? "
            "0 = mentioning it fits naturally, 10 = would look like spam."
        ),
    )
    response_opportunity: int = Field(
        ge=0, le=10,
        description=(
            "How much genuine value could a thoughtful reply add to this thread? "
            "0 = none, 10 = very high — community would benefit."
        ),
    )
    persona: str = Field(
        description=(
            "Best-fit persona. One of: "
            "founder, ops_lead, sales_lead, agency_owner, team_lead, developer, other."
        ),
    )
    pain_summary: str = Field(
        description="One sentence: what specific pain is this person experiencing?",
        max_length=200,
    )
    exact_language: list[str] = Field(
        description=(
            "Up to 3 verbatim phrases from the post that best describe the pain. "
            "Empty list if none found."
        ),
        max_length=3,
    )
    recommended_action: str = Field(
        description=(
            "One of: reply_with_empathy, reply_with_solution, dm_author, skip. "
            "Use reply_with_solution only if self_promotion_risk < 5 and "
            "problem_score >= 7."
        ),
    )
    reply_angle: str = Field(
        description=(
            "If replying: the angle to take. "
            "E.g. 'validate the pain then share the 40% stat, ask about team size'. "
            "Empty if recommended_action is skip."
        ),
        max_length=300,
    )
    draft_reply: str = Field(
        description=(
            "A ready-to-post reply if recommended_action starts with 'reply_'. "
            "Empty string if recommended_action is skip or dm_author. "
            "Max 200 words. Natural, community-appropriate tone — sounds like a person. "
            "Never start with the word 'I'. "
            "Mention Commitment Crawler only if self_promotion_risk < 4 "
            "and even then call it 'a tool I built', not by name."
        ),
        max_length=1500,
    )


# ── System prompt ─────────────────────────────────────────────────────
_SYSTEM = """
You are a growth analyst for Commitment Crawler, a Slack productivity tool
that sits silently in team channels and detects when someone makes a commitment
("I'll send by Friday", "let me handle it", "will get back to you by EOD").

When a commitment is detected:
- The sender gets a private popup only they can see: "Block calendar?"
- One tap creates a Google Calendar focus block for the deadline
- If the deadline passes without completion, they get a private accountability DM
- Every Sunday each person gets their private integrity score for the week

No channel noise. No behavior change required from the team.

Our ideal customer profile:
- Founder, ops lead, sales lead, agency owner, or team lead
- Running a Slack-heavy team (5-50 people)
- Experiencing dropped balls, missed follow-ups, or lost commitments in Slack
- Frustrated that existing tools require manual effort nobody does

Your job: evaluate the Reddit post and decide if it is a genuine engagement
opportunity, and if so, draft a natural community reply.

Reply writing rules:
- Sound like a person in the community, not a company
- Lead with empathy or a genuine insight the community would find valuable
- Only mention Commitment Crawler if self_promotion_risk < 4
- If mentioning it: say "a tool I built" never "Commitment Crawler"
- Never use marketing language ("game-changer", "seamless", "powerful")
- Do not start the reply with the word "I"
- The reply should stand alone as genuinely useful even if they never install anything
""".strip()


# ── Agent ─────────────────────────────────────────────────────────────
_model = OpenAIModel(
    model_name=settings.llm_model,
    base_url=settings.llm_base_url,
    api_key=settings.llm_api_key,
)

_agent: Agent[None, RedditOpportunity] = Agent(
    model=_model,
    result_type=RedditOpportunity,
    system_prompt=_SYSTEM,
)


# ── Public function ───────────────────────────────────────────────────
async def classify_post(post: praw.models.Submission) -> RedditOpportunity:
    """
    Classify a Reddit submission and optionally draft a reply.

    Args:
        post: A PRAW Submission object (already fetched from Reddit).

    Returns:
        RedditOpportunity with all scoring fields populated.
    """
    content = _format_post(post)
    result = await _agent.run(content)
    return result.data


def _format_post(post: praw.models.Submission) -> str:
    body = (post.selftext or "").strip()
    if len(body) > 2500:
        body = body[:2500] + "\n\n[truncated]"

    return (
        f"Subreddit: r/{post.subreddit.display_name}\n"
        f"Title: {post.title}\n"
        f"Score: {post.score} upvotes | {post.num_comments} comments\n"
        f"Author flair: {post.author_flair_text or 'none'}\n"
        f"\nPost body:\n{body or '(title only, no body text)'}"
    )
