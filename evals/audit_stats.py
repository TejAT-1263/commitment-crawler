"""
evals/audit_stats.py — Can we stand behind the numbers on the homepage?

The extraction eval (evals/test_extraction.py) verifies model behaviour.
It CANNOT verify product-outcome claims, because those are assertions about
real users, not about the classifier. This script checks those against the
actual production database.

Run:
    python -m evals.audit_stats

Requires SUPABASE_URL and SUPABASE_SERVICE_KEY in .env.

Claims audited here:
  index.html:473  "89% average follow-through rate"
  index.html:475  "8% false positive rate"        (dismissal-rate proxy)
  index.html:474  "<1s commitment detection time" (pointer to logfire)

This is deliberately blunt about sample size. A 100% follow-through rate over
4 commitments is not evidence for "89% average follow-through rate" on a public
marketing page — it is noise. MIN_SAMPLE below is the floor at which the
script is willing to call a claim supported at all.
"""
import asyncio
import sys
from datetime import datetime, timezone

from evals._recorder import Recorder

# Below this many confirmed commitments, no percentage claim is defensible.
MIN_SAMPLE = 100

CLAIMED_FOLLOW_THROUGH_PCT = 89
CLAIMED_FALSE_POSITIVE_PCT = 8


def _rule(char="=", n=72):
    print(char * n)


async def main() -> int:
    with Recorder("audit_stats") as rec:
        code, metrics = await _run()
        rec.summary(**metrics)
    return code


async def _run() -> "tuple[int, dict]":
    from config import settings

    if not settings.supabase_url or not settings.supabase_service_key:
        print("ERROR: SUPABASE_URL / SUPABASE_SERVICE_KEY not set in .env")
        return 2, {"valid": False, "reason": "missing_supabase_credentials"}

    from db.client import _get_client
    client = _get_client()

    print()
    _rule()
    print("  PRODUCTION STATS AUDIT")
    print(f"  {datetime.now(timezone.utc).isoformat(timespec='seconds')}")
    _rule()

    # ── Pull every commitment ever recorded ───────────────────────────────────
    #
    # There is no `dismissed` column. routers/slack.py encodes the four states
    # across two booleans:
    #
    #   confirmed  completed   meaning
    #   ---------  ---------   -------------------------------------------
    #   False      False       detected, user never responded
    #   False      True        DISMISSED  ("not a real commitment")
    #   True       False       confirmed, still open
    #   True       True        confirmed and done
    #
    # Overloading `completed=True` to mean "dismissed" is fragile — any future
    # query that reads completed as "work finished" will silently count
    # dismissals as successes. Worth a dedicated `dismissed` column.
    try:
        resp = (
            client.table("commitments")
            .select("id, confirmed, completed, created_at, org_id")
            .execute()
        )
        rows = resp.data or []
    except Exception as exc:  # noqa: BLE001
        print(f"  QUERY FAILED: {exc}")
        print("  Cannot audit. Check Supabase credentials and table name.")
        return 2, {"valid": False, "reason": "query_failed", "error": str(exc)[:300]}

    def _state(r):
        return bool(r.get("confirmed")), bool(r.get("completed"))

    total_detected = len(rows)
    n_pending   = sum(1 for r in rows if _state(r) == (False, False))
    n_dismissed = sum(1 for r in rows if _state(r) == (False, True))
    n_open      = sum(1 for r in rows if _state(r) == (True, False))
    n_done      = sum(1 for r in rows if _state(r) == (True, True))
    n_confirmed = n_open + n_done

    print(f"\n  commitments detected      {total_detected}")
    print(f"    never responded to      {n_pending}")
    print(f"    dismissed               {n_dismissed}")
    print(f"    confirmed, still open   {n_open}")
    print(f"    confirmed and done      {n_done}")
    orgs = {r.get("org_id") for r in rows if r.get("org_id")}
    print(f"  distinct orgs             {len(orgs)}")

    n_completed = n_done

    # ── CLAIM: 89% average follow-through ─────────────────────────────────────
    print()
    _rule("-")
    print('  CLAIM  index.html:473  "89% average follow-through rate"')
    _rule("-")

    rate = None
    lo = hi = None
    if n_confirmed == 0:
        print("  VERDICT: UNSUPPORTED — zero confirmed commitments on record.")
        print("  There is no data behind this number. Remove it or replace it")
        print("  with a non-numeric statement until you have real usage.")
        follow_ok = False
    else:
        from evals.test_extraction import wilson
        rate = 100.0 * n_completed / n_confirmed
        lo, hi = wilson(n_completed, n_confirmed)
        print(f"  measured   {rate:.1f}%  ({n_completed}/{n_confirmed} confirmed)")
        print(f"  95% CI     [{lo * 100:.1f}% – {hi * 100:.1f}%]")
        print(f"  claimed    {CLAIMED_FOLLOW_THROUGH_PCT}%")
        print()
        print("  A follow-through claim is a LOWER-bound claim: 'at least X%'.")
        print("  So the defensible number is the bottom of the interval, not the")
        print(f"  point estimate. On this data you may claim at most "
              f"{lo * 100:.0f}%.")

        if n_confirmed < MIN_SAMPLE:
            print()
            print(f"  VERDICT: NOT DEFENSIBLE — sample of {n_confirmed}, below the")
            print(f"  {MIN_SAMPLE} minimum. The interval spans "
                  f"{(hi - lo) * 100:.0f} percentage points, which is not a")
            print("  measurement. Remove the number until real usage exists.")
            follow_ok = False
        elif lo * 100 >= CLAIMED_FOLLOW_THROUGH_PCT:
            print("\n  VERDICT: SUPPORTED — lower bound clears the claim.")
            follow_ok = True
        else:
            print()
            print(f"  VERDICT: OVERSTATED. Lower bound is {lo * 100:.1f}%, not "
                  f"{CLAIMED_FOLLOW_THROUGH_PCT}%.")
            print(f"  Either publish {lo * 100:.0f}% or collect more data.")
            follow_ok = False

        # How much data would justify the claim as written?
        if not follow_ok and n_confirmed:
            observed = n_completed / n_confirmed
            need = None
            for n_try in range(n_confirmed, 20_001):
                k_try = round(observed * n_try)
                l_try, _ = wilson(k_try, n_try)
                if l_try is not None and l_try * 100 >= CLAIMED_FOLLOW_THROUGH_PCT:
                    need = n_try
                    break
            print()
            if need and observed * 100 > CLAIMED_FOLLOW_THROUGH_PCT:
                print(f"  If the true rate really is {observed * 100:.0f}%, you would need")
                print(f"  about {need} confirmed commitments before the lower bound")
                print(f"  reaches {CLAIMED_FOLLOW_THROUGH_PCT}%. You have {n_confirmed}.")
            else:
                print(f"  At the observed rate of {observed * 100:.0f}%, NO sample size")
                print(f"  will ever support a {CLAIMED_FOLLOW_THROUGH_PCT}% claim — the")
                print("  rate itself is below the claim. More data cannot fix this.")

    # ── CLAIM: 8% false positive rate (production proxy) ──────────────────────
    print()
    _rule("-")
    print('  CLAIM  index.html:475  "8% false positive rate"')
    _rule("-")
    print("  Proxy: dismissal rate among commitments the user actually acted on.")
    print("  Pressing Dismiss is the closest production signal to 'this was not")
    print("  really a commitment'. Directional only — evals/test_extraction.py")
    print("  measures FPR properly against labelled data.")
    print(f"  Note: {n_pending} detections were never responded to and are")
    print("  excluded. If that number is large relative to the rest, the")
    print("  dismissal rate is biased — silence is not the same as approval.")

    decided = n_confirmed + n_dismissed
    dismiss_rate = None
    if decided == 0:
        print("\n  VERDICT: UNSUPPORTED — no user has confirmed or dismissed anything.")
        fp_ok = False
    else:
        dismiss_rate = 100.0 * n_dismissed / decided
        print(f"\n  measured   {dismiss_rate:.1f}%  ({n_dismissed}/{decided} decided)")
        print(f"  claimed    <{CLAIMED_FALSE_POSITIVE_PCT}%")
        if decided < MIN_SAMPLE:
            print(f"  VERDICT: NOT DEFENSIBLE — sample of {decided} below {MIN_SAMPLE}.")
            fp_ok = False
        elif dismiss_rate <= CLAIMED_FALSE_POSITIVE_PCT:
            print("  VERDICT: CONSISTENT")
            fp_ok = True
        else:
            print(f"  VERDICT: OVERSTATED — real users dismiss {dismiss_rate:.1f}%.")
            fp_ok = False

    # ── CLAIM: <1s detection ──────────────────────────────────────────────────
    print()
    _rule("-")
    print('  CLAIM  index.html:474  "<1s commitment detection time"')
    _rule("-")
    print("  Not answerable from the database — no latency column is stored.")
    print("  Two sources of truth instead:")
    print("    1. evals/test_extraction.py  -> p50/p95 against labelled data")
    print("    2. Logfire 'Extraction latency' events -> wall/server/queue/network")
    print("       split from real production traffic (added in services/extractor.py)")
    print("  Use the Logfire p95, not the eval p95, for a public claim — the eval")
    print("  runs from your laptop and its network leg is not representative.")

    print()
    _rule()
    verdict_ok = follow_ok and fp_ok
    print(f"  OVERALL: {'claims supported' if verdict_ok else 'AT LEAST ONE CLAIM IS NOT SUPPORTED'}")
    _rule()
    print()

    metrics = {
        "valid": True,
        "ok": verdict_ok,
        "total_detected": total_detected,
        "never_responded": n_pending,
        "dismissed": n_dismissed,
        "confirmed_open": n_open,
        "confirmed_done": n_done,
        "confirmed_total": n_confirmed,
        "distinct_orgs": len(orgs),
        "min_sample_required": MIN_SAMPLE,
        "follow_through_pct": round(rate, 2) if rate is not None else None,
        "follow_through_claimed_pct": CLAIMED_FOLLOW_THROUGH_PCT,
        "follow_through_supported": follow_ok,
        "dismissal_rate_pct": round(dismiss_rate, 2) if dismiss_rate is not None else None,
        "false_positive_claimed_pct": CLAIMED_FALSE_POSITIVE_PCT,
        "false_positive_supported": fp_ok,
    }
    return (0 if verdict_ok else 1), metrics


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
