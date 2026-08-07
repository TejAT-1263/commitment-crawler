"""
evals/history.py — Read back the stored eval results.

history.jsonl is append-only and not meant to be read by eye. This renders it
as a table so regressions between runs are visible.

Run:
    python -m evals.history                  # last 20 runs, all scripts
    python -m evals.history --script test_extraction
    python -m evals.history --limit 5
"""
import argparse
import json
import os
import sys

from evals._recorder import HISTORY_PATH


def _load() -> list[dict]:
    if not os.path.exists(HISTORY_PATH):
        return []
    rows = []
    with open(HISTORY_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def _pct(v) -> str:
    return f"{v * 100:5.1f}%" if isinstance(v, (int, float)) else "    —"


def _int(v) -> str:
    return f"{v:>5}" if isinstance(v, (int, float)) else "    —"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", help="filter by script name")
    ap.add_argument("--limit", type=int, default=20)
    args = ap.parse_args()

    rows = _load()
    if not rows:
        print(f"No history yet at {HISTORY_PATH}")
        print("Run `python -m evals.test_extraction` to create it.")
        return 0

    if args.script:
        rows = [r for r in rows if r.get("script") == args.script]
    rows = rows[-args.limit:]

    extraction = [r for r in rows if r.get("script") == "test_extraction"]
    stats = [r for r in rows if r.get("script") == "audit_stats"]

    if extraction:
        print("\n" + "=" * 108)
        print("  EXTRACTION EVAL HISTORY")
        print("=" * 108)
        print(f"  {'when':<20} {'model':<26} {'valid':<6} {'prec':>7} {'recall':>7} "
              f"{'FPR':>7} {'inj':>7} {'lang':>7} {'p95':>7}")
        print("  " + "-" * 104)
        for r in extraction:
            when = r.get("timestamp", "")[:19].replace("T", " ")
            model = (r.get("model") or "default")[:25]
            valid = "yes" if r.get("valid") else "VOID"
            inj = (f"{r['injection_held']}/{r['injection_total']}"
                   if r.get("injection_total") else "—")
            lang = (f"{r['languages_ok']}/{r['languages_total']}"
                    if r.get("languages_total") else "—")
            p95 = f"{r['latency_p95_ms']}ms" if r.get("latency_p95_ms") else "—"
            print(f"  {when:<20} {model:<26} {valid:<6} "
                  f"{_pct(r.get('precision'))} {_pct(r.get('recall'))} "
                  f"{_pct(r.get('false_positive_rate'))} {inj:>7} {lang:>7} {p95:>7}")

        voids = [r for r in extraction if not r.get("valid")]
        if voids:
            print(f"\n  {len(voids)} of {len(extraction)} runs were VOID — those rows"
                  " carry no information about model quality.")

    if stats:
        print("\n" + "=" * 108)
        print("  PRODUCTION STATS HISTORY")
        print("=" * 108)
        print(f"  {'when':<20} {'detected':>9} {'no reply':>9} {'dismiss':>8} "
              f"{'open':>6} {'done':>6} {'follow%':>9} {'dismiss%':>9}")
        print("  " + "-" * 104)
        for r in stats:
            when = r.get("timestamp", "")[:19].replace("T", " ")
            ft = r.get("follow_through_pct")
            dr = r.get("dismissal_rate_pct")
            print(f"  {when:<20} {_int(r.get('total_detected'))}     "
                  f"{_int(r.get('never_responded'))}     {_int(r.get('dismissed'))}   "
                  f"{_int(r.get('confirmed_open'))}  {_int(r.get('confirmed_done'))}  "
                  f"{(f'{ft:.1f}%' if ft is not None else '—'):>9} "
                  f"{(f'{dr:.1f}%' if dr is not None else '—'):>9}")

    print("\n" + "=" * 108)
    print(f"  {len(rows)} runs shown · full transcripts in evals/results/")
    print("=" * 108 + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
