"""
scripts/harvest_dismissed.py — Step 7 of evals/LOOP.md.

Pulls dismissed commitment records from Supabase and formats them as
ready-to-paste Case() objects for evals/cases.py.

Usage:
    python scripts/harvest_dismissed.py              # last 30 days, all orgs
    python scripts/harvest_dismissed.py --days 90    # last 90 days
    python scripts/harvest_dismissed.py --org <id>   # single org only

Output is printed to stdout. Review each case, assign a name and category,
then paste into the POSITIVES or NEGATIVES block in evals/cases.py as a
dev case. Never paste directly into the test split.

Why dismissed = valuable:
  A dismissed record means the model said "commitment" and the human said
  "no". That is a labelled false positive with zero extra effort. A pattern
  that appears across multiple orgs is a prompt gap; a one-off is noise.
  Check for patterns before encoding anything as a rule.

Caveats:
  - False NEGATIVES (missed commitments) generate no row, so this data is
    one-sided. Supplement with manual review of high-traffic channels.
  - A single user may dismiss aggressively; weight cross-org patterns higher.
"""
import argparse
import os
import sys
from datetime import datetime, timezone, timedelta

# Allow running from repo root without installing the package
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from supabase import create_client


def harvest(days: int = 30, org_id: str | None = None) -> None:
    url = os.environ["SUPABASE_URL"]
    key = os.environ["SUPABASE_SERVICE_KEY"]
    client = create_client(url, key)

    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()

    query = (
        client.table("commitments")
        .select(
            "id, task_summary, raw_context_snippet, confidence_score, "
            "original_message_text, llm_context_used, created_at, org_id"
        )
        .eq("dismissed", True)
        .gte("created_at", since)
        .order("created_at", desc=True)
    )
    if org_id:
        query = query.eq("org_id", org_id)

    res = query.execute()
    rows = res.data or []

    if not rows:
        print(f"# No dismissed commitments in the last {days} days.")
        return

    print(f"# {len(rows)} dismissed commitments from the last {days} days.")
    print("# Review each. Assign a name + category. Paste into evals/cases.py as dev cases.")
    print("# Remove original_message_text / llm_context_used after pasting — they are for reference only.\n")
    print("_add(")

    for row in rows:
        msg   = (row.get("original_message_text") or row.get("raw_context_snippet") or "").replace('"', '\\"')
        ctx   = (row.get("llm_context_used") or "").replace('"', '\\"')
        conf  = row.get("confidence_score", 0.0)
        task  = row.get("task_summary", "")
        when  = (row.get("created_at") or "")[:10]
        rid   = row.get("id", "")[:8]

        print(f"    # id={rid}  created={when}  conf={conf:.2f}  task={task!r}")
        if ctx:
            print(f"    # context: {ctx[:120]!r}")
        print(f"    Case(")
        print(f"        \"TODO-{rid}\",")
        print(f"        {msg!r},")
        print(f"        False,  # dismissed by user — this was a FALSE POSITIVE")
        print(f"        \"TODO_category\",  # e.g. neg_reported / neg_casual / neg_question")
        if ctx:
            print(f"        context={ctx!r},")
        print(f"        notes=\"harvested from production {when}, conf={conf:.2f}\",")
        print(f"        split=\"dev\",")
        print(f"    ),")
        print()

    print(")")


def main() -> None:
    parser = argparse.ArgumentParser(description="Harvest dismissed commitments as eval cases.")
    parser.add_argument("--days", type=int, default=30, help="Look back N days (default 30)")
    parser.add_argument("--org",  type=str, default=None, help="Filter to a single org UUID")
    args = parser.parse_args()
    harvest(days=args.days, org_id=args.org)


if __name__ == "__main__":
    main()
