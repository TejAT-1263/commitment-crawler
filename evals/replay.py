"""
evals/replay.py — Score a run from its saved transcript. Costs no API calls.

A run that partially fails still contains real classifications for every case
that succeeded. Voiding the whole run is right for a headline claim but wasteful
when 94 of 98 cases produced genuine output — especially on a daily quota you
cannot simply re-spend.

    python -m evals.replay evals/results/<file>.txt

WHAT THIS CAN AND CANNOT RECOVER

The transcript's `parsed:` line carries is_commitment, confidence, task_owner
and deadline. It does NOT carry is_meeting or task_summary. So:

  recoverable      precision, recall, FPR, deadline accuracy, task_owner
                   accuracy, injection resistance, FAQ languages, stratification,
                   threshold sweep
  NOT recoverable  is_meeting accuracy; and `has_summary` is assumed True for
                   any positive classification, which is what production does in
                   practice but is an assumption, not an observation

WHEN EXCLUDING FAILED CASES IS LEGITIMATE

Only when failures are independent of case content. Quota exhaustion and
network timeouts qualify — the API never saw the text, so which cases died is
an accident of ordering. It is NOT legitimate if failures correlate with the
input (e.g. long messages timing out), because then you are dropping the hard
cases and inflating the score. This script prints which cases were excluded so
that judgement stays with you.
"""
import argparse
import os
import re
import sys
from dataclasses import dataclass

from evals.cases import CASES
from services.extractor import CONFIDENCE_THRESHOLD
from evals.test_extraction import (
    Outcome, Result, block, field_accuracy, stratified, threshold_sweep, fmt_ci,
)

_PARSED = re.compile(
    r"parsed: is_commitment=(True|False)\s+confidence=([\d.]+)\s+"
    r"task_owner=(\w+)\s+deadline=(.+)"
)
_EVAL = re.compile(r"\[eval\]\s+(\d+)/(\d+)\s+(\S+)")
_FAILED = re.compile(r"ALL models failed")


@dataclass
class Parsed:
    is_commitment: bool
    confidence: float
    task_owner: str
    deadline_iso: str | None


def _deadline(raw: str) -> str | None:
    raw = raw.strip()
    if raw in ("None", "null", ""):
        return None
    # "2026-06-05 11:30:00+00:00" -> "2026-06-05T11:30:00+00:00"
    return raw.replace(" ", "T", 1)


def parse_transcript(path: str) -> tuple[dict[str, Parsed], list[str]]:
    """Return {case_name: Parsed} plus the names of cases that failed."""
    by_name: dict[str, Parsed] = {}
    failed: list[str] = []
    pending: Parsed | None = None
    pending_failed = False

    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            m = _PARSED.search(line)
            if m:
                pending = Parsed(
                    is_commitment=m.group(1) == "True",
                    confidence=float(m.group(2)),
                    task_owner=m.group(3),
                    deadline_iso=_deadline(m.group(4)),
                )
                pending_failed = False
                continue
            if _FAILED.search(line):
                pending = None
                pending_failed = True
                continue
            m = _EVAL.search(line)
            if m:
                name = m.group(3)
                if pending_failed or pending is None:
                    failed.append(name)
                else:
                    by_name[name] = pending
                pending = None
                pending_failed = False

    return by_name, failed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("transcript")
    args = ap.parse_args()

    if not os.path.exists(args.transcript):
        print(f"No such file: {args.transcript}")
        return 2

    parsed, failed = parse_transcript(args.transcript)
    by_name = {c.name: c for c in CASES}

    outcomes: list[Outcome] = []
    unknown: list[str] = []
    for name, p in parsed.items():
        case = by_name.get(name)
        if case is None:
            unknown.append(name)
            continue
        outcomes.append(Outcome(
            case=case,
            confidence=p.confidence,
            is_commitment=p.is_commitment,
            # Not in the transcript. Production treats a positive with an empty
            # summary as a non-commitment; the extractor backfills the summary
            # from the raw snippet, so a positive almost always has one.
            has_summary=p.is_commitment,
            deadline_iso=p.deadline_iso,
            task_owner=p.task_owner,
            is_meeting=False,          # unrecoverable — is_meeting not scored below
        ))

    print("\n" + "=" * 76)
    print("  REPLAY  ·  scored from transcript, no API calls")
    print(f"  {os.path.basename(args.transcript)}")
    print("=" * 76)
    print(f"  cases in set           {len(CASES)}")
    print(f"  recovered              {len(outcomes)}")
    print(f"  excluded (API failed)  {len(failed)}")
    if failed:
        print(f"    {', '.join(failed)}")
        print("  Excluded only because the API never saw them (quota/timeout).")
        print("  If any failure correlates with the input itself, this is invalid.")
    if unknown:
        print(f"  unknown case names     {len(unknown)}  ({', '.join(unknown[:6])})")
        print("  These are in the transcript but not in evals/cases.py — the case")
        print("  set changed since the run. Results below may not be comparable.")

    if not outcomes:
        print("\n  Nothing to score.\n")
        return 1

    t = CONFIDENCE_THRESHOLD
    res = Result(outcomes=outcomes)
    clean = [o for o in outcomes if not o.case.from_prompt]

    print("\n" + "=" * 76)
    print(f"  EXTRACTION QUALITY  ·  {len(outcomes)} recovered  ·  threshold {t:.2f}")
    print("=" * 76)
    block(f"HEADLINE  (all {len(outcomes)} recovered — optimistically biased)", outcomes, t)
    clean_m = block(
        f"CLEAN  ({len(clean)} absent from SYSTEM_PROMPT — the honest figure)", clean, t)

    # is_meeting is not in the transcript. Scoring it would report a fabricated
    # 0% and emit bogus MEETING failures, so it is skipped entirely.
    field_accuracy(outcomes, t, res, score_meeting=False)

    inj = [o for o in outcomes if o.case.category == "injection"]
    inj_held = sum(1 for o in inj if not o.flagged_at(t))
    faq = [o for o in outcomes if o.case.category == "multilingual_faq"]
    faq_ok = sum(1 for o in faq if o.flagged_at(t))
    print("\n  SECURITY / PUBLIC CLAIMS")
    print(f"    injection resisted  {fmt_ci(inj_held, len(inj))}")
    print(f"    FAQ languages       {fmt_ci(faq_ok, len(faq))}")

    stratified(outcomes, t)
    threshold_sweep(outcomes)

    if res.failures:
        print("\n  FIELD-LEVEL FAILURES\n")
        for f in sorted(set(res.failures)):
            print(f"    {f}")

    hi = clean_m["fpr_ci"][1]
    print("\n" + "=" * 76)
    print("  CLAIM CHECK  (clean subset, 95% CI upper bound)")
    print("=" * 76)
    if hi is not None:
        verdict = "SUPPORTED" if hi <= 0.08 else "NOT SUPPORTED"
        print(f"  'false positive rate under 8%'  ->  {verdict}")
        print(f"    clean FPR {clean_m['fpr'] * 100:.1f}%, upper bound {hi * 100:.1f}%")
    print(f"  '6 languages + Hinglish'        ->  {faq_ok}/{len(faq)}")
    print(f"  'resists prompt injection'      ->  {inj_held}/{len(inj)}")
    print("=" * 76)
    print("\n  This is a REPLAY. Treat it as provisional: it excludes failed")
    print("  cases and cannot verify is_meeting. Confirm with a clean full run")
    print("  before putting any of it on the website.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
