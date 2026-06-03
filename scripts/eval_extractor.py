"""
scripts/eval_extractor.py — Offline evaluation harness for the commitment extractor.

Run:
    python -m scripts.eval_extractor              # run all suites
    python -m scripts.eval_extractor --suite deadline   # single suite
    python -m scripts.eval_extractor --verbose          # show all results

Each test case defines what we EXPECT the LLM to produce.
A "win" means every checked field matches within tolerance.
The win rate drives prompt iteration — ship when overall >= 90%.

Adding a new failing case:
  1. Add a dict to the relevant SUITE (or create a new suite).
  2. Run eval → see it fail.
  3. Improve SYSTEM_PROMPT in extractor.py.
  4. Re-run → win rate should improve.
  5. Never touch application code to fix a specific case.
"""
import asyncio
import sys
import argparse
from datetime import datetime, timezone, timedelta
from typing import Any

# Allow running from project root: python -m scripts.eval_extractor
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from services.extractor import extract_commitment


# ── Fixtures ──────────────────────────────────────────────────────────────────
# A fixed "now" so deadline assertions are deterministic.
# Wednesday 4 Jun 2026, 05:05:00 UTC  =  10:35 AM IST
FIXED_NOW = datetime(2026, 6, 4, 5, 5, 0, tzinfo=timezone.utc)
IST = "Asia/Kolkata"   # UTC+5:30
UTC = "UTC"

# Precomputed expected UTC datetimes (using FIXED_NOW as anchor)
_TODAY_EOD_IST  = datetime(2026, 6, 4, 11, 30, 0, tzinfo=timezone.utc)   # today 17:00 IST
_FRI_EOD_IST    = datetime(2026, 6, 5, 11, 30, 0, tzinfo=timezone.utc)   # Friday 17:00 IST
_FRI_MORN_IST   = datetime(2026, 6, 5, 3,  30, 0, tzinfo=timezone.utc)   # Friday 09:00 IST
_TOM_EOD_IST    = datetime(2026, 6, 5, 11, 30, 0, tzinfo=timezone.utc)   # tomorrow 17:00 IST  (same as fri since fri is tomorrow)
_TOM_MORN_IST   = datetime(2026, 6, 5, 3,  30, 0, tzinfo=timezone.utc)   # tomorrow 09:00 IST
_TOM_3PM_IST    = datetime(2026, 6, 5, 9,  30, 0, tzinfo=timezone.utc)   # tomorrow 15:00 IST


# ── Test suites ───────────────────────────────────────────────────────────────

# Each case: message, optional context/sender/tz, and expected fields.
# Fields not listed are not checked.
# deadline_approx: True → allow ±5 min tolerance on deadline.

SUITE_DEADLINE = [
    {
        "name": "friday eod IST",
        "message": "I'll send the report by friday eod",
        "user_tz": IST,
        "expected": {"is_commitment": True, "deadline": _FRI_EOD_IST, "deadline_approx": True},
    },
    {
        "name": "friday morning IST",
        "message": "I'll send the report friday morning",
        "user_tz": IST,
        "expected": {"is_commitment": True, "deadline": _FRI_MORN_IST, "deadline_approx": True},
    },
    {
        "name": "today eod IST",
        "message": "I'll finish it by today eod",
        "user_tz": IST,
        "expected": {"is_commitment": True, "deadline": _TODAY_EOD_IST, "deadline_approx": True},
    },
    {
        "name": "tomorrow morning IST",
        "message": "will send tomorrow morning",
        "user_tz": IST,
        "expected": {"is_commitment": True, "deadline": _TOM_MORN_IST, "deadline_approx": True},
    },
    {
        "name": "tomorrow 3pm IST",
        "message": "I'll call you tomorrow at 3pm",
        "user_tz": IST,
        "expected": {"is_commitment": True, "deadline": _TOM_3PM_IST, "deadline_approx": True},
    },
    {
        "name": "kal tak Hinglish",
        "message": "main kal tak report bhej deta hun",
        "user_tz": IST,
        "expected": {"is_commitment": True, "deadline": _TOM_EOD_IST, "deadline_approx": True},
    },
    {
        "name": "aaj tak Hinglish",
        "message": "aaj tak ho jayega",
        "user_tz": IST,
        "expected": {"is_commitment": True, "deadline": _TODAY_EOD_IST, "deadline_approx": True},
    },
    {
        "name": "no deadline",
        "message": "I'll take care of it",
        "user_tz": IST,
        "expected": {"is_commitment": True, "deadline": None},
    },
    {
        "name": "end of week IST",
        "message": "I'll wrap it up by end of week",
        "user_tz": IST,
        "expected": {"is_commitment": True, "deadline": _FRI_EOD_IST, "deadline_approx": True},
    },
]

SUITE_FALSE_POSITIVES = [
    {
        "name": "let's try it out",
        "message": "Let's try it out",
        "expected": {"is_commitment": False},
    },
    {
        "name": "can we organise a meeting",
        "message": "Can we organise a meeting?",
        "expected": {"is_commitment": False},
    },
    {
        "name": "nope it ain't working",
        "message": "Nope it ain't working",
        "expected": {"is_commitment": False},
    },
    {
        "name": "not working",
        "message": "not working",
        "expected": {"is_commitment": False},
    },
    {
        "name": "does it work in threads",
        "message": "does it work in threads?",
        "expected": {"is_commitment": False},
    },
    {
        "name": "haha nice one",
        "message": "haha nice one yaar",
        "expected": {"is_commitment": False},
    },
    {
        "name": "pure question asking",
        "message": "Can you send me the report?",
        "expected": {"is_commitment": False},
    },
    {
        "name": "lol yeah totally",
        "message": "lol yeah totally",
        "expected": {"is_commitment": False},
    },
    {
        "name": "Gujarati casual",
        "message": "ayu ama",
        "expected": {"is_commitment": False},
    },
    {
        "name": "ok with no context",
        "message": "ok",
        "context": "",
        "expected": {"is_commitment": False},
    },
]

SUITE_TRUE_POSITIVES = [
    {
        "name": "direct commitment with deadline",
        "message": "I'll send you the proposal draft by end of week.",
        "user_tz": IST,
        "expected": {"is_commitment": True, "confidence_score_min": 0.85, "task_owner": "sender"},
    },
    {
        "name": "Hinglish commitment",
        "message": "main kal tak report bhej deta hun",
        "user_tz": IST,
        "expected": {"is_commitment": True, "confidence_score_min": 0.80, "task_owner": "sender"},
    },
    {
        "name": "affirmative ok with context",
        "message": "ok",
        "context": "- Tej Thakar: can you review the PR before standup?",
        "expected": {"is_commitment": True, "task_owner": "sender", "confidence_score_min": 0.80},
    },
    {
        "name": "affirmative sure with context",
        "message": "sure",
        "context": "- Priya: can you handle the deployment tonight?",
        "expected": {"is_commitment": True, "task_owner": "sender"},
    },
    {
        "name": "okay with named requester in context",
        "message": "okay",
        "context": "- Tej Thakar: @Zenitsu send me the report by friday eod",
        "user_tz": IST,
        "expected": {
            "is_commitment": True,
            "task_owner": "sender",
            "recipient_identity_contains": "Tej",
            "deadline": _FRI_EOD_IST,
            "deadline_approx": True,
        },
    },
    {
        "name": "implicit commitment",
        "message": "Working on it, almost done",
        # 8b scores this 0.50, 70b scores ~0.65. Accept both — it IS a commitment.
        "expected": {"is_commitment": True, "confidence_score_min": 0.50},
    },
    {
        "name": "delegation ownership",
        "message": "I need Sarthak to give me the update by EOD today",
        "user_tz": IST,
        "expected": {
            "is_commitment": True,
            "task_owner": "sender",
            "deadline": _TODAY_EOD_IST,
            "deadline_approx": True,
        },
    },
    {
        "name": "meeting proposal",
        "message": "Let's jump on a quick call tomorrow at 3pm to go over the roadmap.",
        "user_tz": IST,
        "expected": {
            "is_commitment": True,
            "is_meeting": True,
            "deadline": _TOM_3PM_IST,
            "deadline_approx": True,
        },
    },
]

SUITE_TASK_OWNER = [
    {
        "name": "asking tone → assignee or false (both OK)",
        "message": "Hey @Zenitsu, when can you share the report?",
        # Both outcomes produce no notification in the pipeline:
        #   is_commitment=True + task_owner=assignee → skipped by pipeline
        #   is_commitment=False                      → skipped by pipeline
        # We only care that the recipient is identified if it IS flagged.
        "expected": {"task_owner_or_no_commitment": True, "recipient_identity_contains_if_commitment": "Zenitsu"},
    },
    {
        "name": "direct commitment → sender",
        "message": "I'll send @Tej the report by Friday",
        "user_tz": IST,
        "expected": {"is_commitment": True, "task_owner": "sender"},
    },
    {
        "name": "request to tagged person → assignee or false (both OK)",
        "message": "Hey @Daemian, can you share the report for last month's sales?",
        "expected": {"task_owner_or_no_commitment": True, "recipient_identity_contains_if_commitment": "Daemian"},
    },
    {
        "name": "self-commitment with recipient → sender",
        "message": "I'll send the updated doc to @Priya by EOD",
        "user_tz": IST,
        "expected": {"is_commitment": True, "task_owner": "sender", "recipient_identity_contains": "Priya"},
    },
]

SUITE_RECIPIENT = [
    {
        "name": "recipient from context sender name",
        "message": "okay",
        "context": "- Tej Thakar: @Zenitsu send me the report by friday eod",
        "sender": "Zenitsu",
        "expected": {"is_commitment": True, "recipient_identity_contains": "Tej"},
    },
    {
        "name": "recipient is message recipient (no name)",
        "message": "I'll send you the report by EOD",
        "expected": {"is_commitment": True},  # just check it fires
    },
]

ALL_SUITES = {
    "deadline":        SUITE_DEADLINE,
    "false_positives": SUITE_FALSE_POSITIVES,
    "true_positives":  SUITE_TRUE_POSITIVES,
    "task_owner":      SUITE_TASK_OWNER,
    "recipient":       SUITE_RECIPIENT,
}


# ── Evaluation logic ──────────────────────────────────────────────────────────

def _deadline_close(actual: "datetime | None", expected: "datetime | None", tol_min: int = 5) -> bool:
    if expected is None and actual is None:
        return True
    if expected is None or actual is None:
        return False
    diff = abs((actual - expected).total_seconds())
    return diff <= tol_min * 60


def evaluate_case(result, expected: dict) -> tuple[bool, list[str]]:
    """Returns (win, list_of_failures)."""
    failures = []

    # Special check: asking-tone messages — both is_commitment=False and
    # is_commitment=True+task_owner=assignee are correct (both = no notification).
    if expected.get("task_owner_or_no_commitment"):
        if result.is_commitment and result.task_owner != "assignee":
            failures.append(
                f"asking-tone: expected no notification (is_commitment=False or task_owner=assignee), "
                f"got is_commitment={result.is_commitment} task_owner={result.task_owner!r}"
            )
        if result.is_commitment and "recipient_identity_contains_if_commitment" in expected:
            needle = expected["recipient_identity_contains_if_commitment"].lower()
            if needle not in (result.recipient_identity or "").lower():
                failures.append(
                    f"recipient_identity: got {result.recipient_identity!r}, want contains {needle!r}"
                )
        return (len(failures) == 0), failures

    if "is_commitment" in expected:
        if result.is_commitment != expected["is_commitment"]:
            failures.append(f"is_commitment: got {result.is_commitment}, want {expected['is_commitment']}")

    if "task_owner" in expected:
        if result.task_owner != expected["task_owner"]:
            failures.append(f"task_owner: got {result.task_owner!r}, want {expected['task_owner']!r}")

    if "is_meeting" in expected:
        if result.is_meeting != expected["is_meeting"]:
            failures.append(f"is_meeting: got {result.is_meeting}, want {expected['is_meeting']}")

    if "deadline" in expected:
        approx = expected.get("deadline_approx", False)
        exp_dl = expected["deadline"]
        if approx:
            if not _deadline_close(result.deadline, exp_dl):
                failures.append(
                    f"deadline: got {result.deadline}, want ~{exp_dl} (±5 min)"
                )
        else:
            if result.deadline != exp_dl:
                failures.append(f"deadline: got {result.deadline}, want {exp_dl}")

    if "confidence_score_min" in expected:
        if result.confidence_score < expected["confidence_score_min"]:
            failures.append(
                f"confidence: got {result.confidence_score:.2f}, want >= {expected['confidence_score_min']}"
            )

    if "recipient_identity_contains" in expected:
        needle = expected["recipient_identity_contains"].lower()
        if needle not in (result.recipient_identity or "").lower():
            failures.append(
                f"recipient_identity: got {result.recipient_identity!r}, want contains {needle!r}"
            )

    return (len(failures) == 0), failures


async def run_suite(name: str, cases: list[dict], verbose: bool = False) -> tuple[int, int]:
    wins = 0
    for case in cases:
        msg = case["message"]
        ctx = case.get("context", "")
        sender = case.get("sender", "TestUser")
        tz = case.get("user_tz", UTC)
        is_thread = case.get("is_thread_reply", False)

        result = await extract_commitment(
            message_text=msg,
            sender_name=sender,
            conversation_context=ctx,
            user_tz=tz,
            is_thread_reply=is_thread,
            current_dt=FIXED_NOW,
        )

        win, failures = evaluate_case(result, case["expected"])
        wins += int(win)

        if verbose or not win:
            status = "✅ PASS" if win else "❌ FAIL"
            print(f"  {status}  [{name}] {case['name']}")
            if not win:
                for f in failures:
                    print(f"         → {f}")

    return wins, len(cases)


async def main(suites: list[str], verbose: bool) -> None:
    print(f"\n{'='*60}")
    print(f"  Commitment Extractor — Evaluation")
    print(f"  anchor time: {FIXED_NOW.isoformat()}")
    print(f"{'='*60}\n")

    total_wins = 0
    total_cases = 0

    for suite_name, cases in ALL_SUITES.items():
        if suites and suite_name not in suites:
            continue
        print(f"── {suite_name.upper()} ({len(cases)} cases) ──")
        w, n = await run_suite(suite_name, cases, verbose=verbose)
        total_wins += w
        total_cases += n
        rate = w / n * 100 if n else 0
        print(f"   {w}/{n}  ({rate:.0f}% win rate)\n")

    overall = total_wins / total_cases * 100 if total_cases else 0
    print(f"{'='*60}")
    print(f"  OVERALL: {total_wins}/{total_cases}  →  {overall:.1f}% win rate")
    if overall >= 90:
        print("  🟢 READY — win rate ≥ 90%")
    elif overall >= 75:
        print("  🟡 CLOSE — improve prompt for failing cases")
    else:
        print("  🔴 NOT READY — significant prompt work needed")
    print(f"{'='*60}\n")

    sys.exit(0 if overall >= 90 else 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate commitment extractor")
    parser.add_argument("--suite", nargs="*", dest="suites", default=[],
                        help="Run only these suites (e.g. --suite deadline task_owner)")
    parser.add_argument("--verbose", action="store_true",
                        help="Show all results, not just failures")
    parser.add_argument("--model", default=None,
                        help="Force a specific Groq model (e.g. --model llama-3.1-8b-instant)")
    args = parser.parse_args()

    if args.model:
        # Patch the settings so the extractor uses this model as primary
        from config import settings as _s
        _s.groq_model = args.model
        print(f"[eval] forcing model={args.model}\n")

    asyncio.run(main(args.suites, args.verbose))
