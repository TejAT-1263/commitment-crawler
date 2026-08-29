"""
growth/reddit/worker.py

Scans target subreddits for posts where people describe the
commitment-tracking and Slack accountability pain point.

Each post is classified by the LLM (classifier.py) and saved to
the reddit_posts Supabase table. The scheduler in services/scheduler.py
calls scan_reddit() every 6 hours.
"""
from __future__ import annotations

import asyncio
import praw
import logfire

from config import settings
from db.client import get_supabase
from .classifier import classify_post, RedditOpportunity

# ── Target subreddits and search queries ──────────────────────────────
TARGETS: list[tuple[str, list[str]]] = [
    ("Slack", [
        "commitment",
        "accountability",
        "action items lost",
        "follow up",
        "promises disappear",
        "things slip through",
    ]),
    ("productivity", [
        "slack accountability",
        "team commitments",
        "follow through",
        "dropped ball",
        "missed follow up",
    ]),
    ("SaaS", [
        "slack accountability",
        "commitment tracking",
        "team follow ups",
    ]),
    ("entrepreneur", [
        "slack productivity",
        "team accountability",
        "missed deadlines slack",
        "dropped commitments",
    ]),
    ("startups", [
        "slack commitments",
        "team accountability",
        "dropped balls",
        "action items",
    ]),
    ("remotework", [
        "slack follow up",
        "commitments lost",
        "accountability remote",
    ]),
    ("sales", [
        "slack follow up slipping",
        "crm slack gap",
        "missed follow ups",
    ]),
]

LIMIT_PER_QUERY = 20   # Reddit submissions per search call
MIN_SCORE = -5          # filter out very downvoted posts


# ── Reddit client ─────────────────────────────────────────────────────
def _make_reddit() -> praw.Reddit:
    return praw.Reddit(
        client_id=settings.reddit_client_id,
        client_secret=settings.reddit_client_secret,
        username=settings.reddit_username,
        password=settings.reddit_password,
        user_agent=(
            f"CommitmentCrawler:growth-scanner:1.0 (by u/{settings.reddit_username})"
        ),
    )


# ── Main entry point ──────────────────────────────────────────────────
async def scan_reddit() -> dict:
    """
    Scan all target subreddits, classify posts with the LLM, and save
    results to Supabase. Called by the APScheduler job.

    Returns a summary dict: {scanned, opportunities, errors}.
    """
    reddit = _make_reddit()
    db = get_supabase()

    seen_ids = _load_seen_ids(db)
    new_posts: list[praw.models.Submission] = []

    # ── Collect new posts ─────────────────────────────────────────────
    for subreddit_name, queries in TARGETS:
        sub = reddit.subreddit(subreddit_name)
        for query in queries:
            try:
                results = sub.search(
                    query,
                    sort="new",
                    time_filter="week",
                    limit=LIMIT_PER_QUERY,
                )
                for post in results:
                    if post.id in seen_ids:
                        continue
                    if post.score < MIN_SCORE:
                        continue
                    if not post.is_self:   # skip link posts
                        continue
                    seen_ids.add(post.id)
                    new_posts.append(post)
            except Exception as exc:
                logfire.warning(
                    "Reddit search failed",
                    subreddit=subreddit_name,
                    query=query,
                    error=str(exc),
                )

    logfire.info("Reddit scan: new posts found", count=len(new_posts))

    # ── Classify and save ─────────────────────────────────────────────
    opportunities = 0
    errors = 0

    for post in new_posts:
        try:
            classification = await classify_post(post)
            row = _build_row(post, classification)
            db.table("reddit_posts").upsert(row, on_conflict="id").execute()
            if classification.is_opportunity:
                opportunities += 1
                logfire.info(
                    "Reddit opportunity found",
                    post_id=post.id,
                    subreddit=post.subreddit.display_name,
                    problem_score=classification.problem_score,
                    icp_score=classification.icp_score,
                    action=classification.recommended_action,
                )
        except Exception as exc:
            errors += 1
            logfire.error(
                "Post classification failed",
                post_id=post.id,
                error=str(exc),
            )

    summary = {
        "scanned": len(new_posts),
        "opportunities": opportunities,
        "errors": errors,
    }
    logfire.info("Reddit scan complete", **summary)
    return summary


# ── Helpers ───────────────────────────────────────────────────────────
def _load_seen_ids(db) -> set[str]:
    """Return the set of post IDs already stored, to skip reprocessing."""
    try:
        res = db.table("reddit_posts").select("id").execute()
        return {row["id"] for row in (res.data or [])}
    except Exception as exc:
        logfire.warning("Could not load seen reddit post IDs", error=str(exc))
        return set()


def _build_row(post: praw.models.Submission, c: RedditOpportunity) -> dict:
    return {
        "id": post.id,
        "subreddit": post.subreddit.display_name,
        "title": post.title,
        "body": (post.selftext or "")[:4000],
        "author": str(post.author) if post.author else "[deleted]",
        "url": f"https://reddit.com{post.permalink}",
        "score": post.score,
        "num_comments": post.num_comments,
        "is_opportunity": c.is_opportunity,
        "problem_score": c.problem_score,
        "icp_score": c.icp_score,
        "commercial_intent": c.commercial_intent,
        "self_promotion_risk": c.self_promotion_risk,
        "response_opportunity": c.response_opportunity,
        "persona": c.persona,
        "pain_summary": c.pain_summary,
        "exact_language": c.exact_language,
        "recommended_action": c.recommended_action,
        "reply_angle": c.reply_angle,
        "draft_reply": c.draft_reply,
        "reply_approved": False,
        "reply_posted": False,
    }
