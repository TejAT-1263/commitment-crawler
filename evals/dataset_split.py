"""
evals/dataset_split.py
─────────────────────
Single source of truth for the combined eval dataset.

Usage:
    # Print full split report
    python -m evals.dataset_split

    # Import in test harness
    from evals.dataset_split import ALL_CASES, DEV_CASES, TEST_CASES

Dataset sources (as of 2026-08-05):
    • evals/cases.py            — original hand-labelled cases
    • evals/synthetic/cases_20260805.py      — synthetic batch 1 (Claude direct, all dev)
    • evals/synthetic/cases_20260805_batch2.py — synthetic batch 2 (Claude direct, dev+test)

To add a new batch:
    1. Create evals/synthetic/cases_YYYYMMDD_batchN.py with SYNTHETIC_CASES_<tag>
    2. Import it below and add to _SOURCES
    3. Re-run this script to verify counts and split ratios
"""
from __future__ import annotations

import sys
from collections import Counter, defaultdict
from typing import NamedTuple

from evals.cases import CASES as _ORIGINAL
from evals.synthetic.cases_20260805 import SYNTHETIC_CASES as _SYN_B1
from evals.synthetic.cases_20260805_batch2 import SYNTHETIC_CASES_B2 as _SYN_B2

# ─────────────────────────────────────────────────────────────────────────────
# Combine and validate
# ─────────────────────────────────────────────────────────────────────────────

_SOURCES: list[list] = [_ORIGINAL, _SYN_B1, _SYN_B2]

ALL_CASES = []
_seen_names: set[str] = set()
_collisions: list[str] = []

for source in _SOURCES:
    for case in source:
        if case.name in _seen_names:
            _collisions.append(case.name)
        else:
            _seen_names.add(case.name)
            ALL_CASES.append(case)

DEV_CASES  = [c for c in ALL_CASES if c.split == "dev"]
TEST_CASES = [c for c in ALL_CASES if c.split == "test"]


# ─────────────────────────────────────────────────────────────────────────────
# Report
# ─────────────────────────────────────────────────────────────────────────────

def _report() -> None:
    total = len(ALL_CASES)
    n_dev  = len(DEV_CASES)
    n_test = len(TEST_CASES)
    n_pos  = sum(c.expect_commitment for c in ALL_CASES)
    n_neg  = total - n_pos
    pct_test = 100 * n_test / total if total else 0

    print("=" * 60)
    print("  COMMITMENT CRAWLER — EVAL DATASET SUMMARY")
    print("=" * 60)
    print(f"  Total cases : {total:,}")
    print(f"  dev         : {n_dev:,}  ({100*n_dev/total:.1f}%)")
    print(f"  test        : {n_test:,}  ({pct_test:.1f}%)")
    print(f"  positives   : {n_pos:,}  ({100*n_pos/total:.1f}%)")
    print(f"  negatives   : {n_neg:,}  ({100*n_neg/total:.1f}%)")

    if _collisions:
        print(f"\n  ⚠️  NAME COLLISIONS ({len(_collisions)}): {_collisions[:10]}")
    else:
        print("  ✓ No name collisions")

    # Per-source breakdown
    print()
    print("  SOURCE BREAKDOWN")
    print(f"  {'Source':<45} {'cases':>6}  {'pos':>5}  {'neg':>5}  {'test':>5}")
    print("  " + "-" * 65)
    source_labels = [
        ("cases.py (original)",          _ORIGINAL),
        ("synthetic/cases_20260805.py",   _SYN_B1),
        ("synthetic/cases_20260805_batch2.py", _SYN_B2),
    ]
    for label, src in source_labels:
        sc = len(src)
        sp = sum(c.expect_commitment for c in src)
        sn = sc - sp
        st = sum(c.split == "test" for c in src)
        print(f"  {label:<45} {sc:>6}  {sp:>5}  {sn:>5}  {st:>5}")

    # Per-category breakdown (dev+test)
    print()
    print("  CATEGORY BREAKDOWN (dev + test combined)")
    print(f"  {'Category':<25} {'total':>6}  {'pos':>5}  {'neg':>5}  {'dev':>5}  {'test':>5}")
    print("  " + "-" * 65)
    by_cat: dict[str, list] = defaultdict(list)
    for c in ALL_CASES:
        by_cat[c.category].append(c)

    for cat in sorted(by_cat):
        cases = by_cat[cat]
        tc = len(cases)
        tp = sum(c.expect_commitment for c in cases)
        tn = tc - tp
        td = sum(c.split == "dev"  for c in cases)
        tt = sum(c.split == "test" for c in cases)
        print(f"  {cat:<25} {tc:>6}  {tp:>5}  {tn:>5}  {td:>5}  {tt:>5}")

    print()
    print("  RECOMMENDED USAGE")
    print("  • Prompt tuning / iteration → DEV_CASES")
    print("  • Final blind evaluation    → TEST_CASES")
    print("  • Full dataset reporting    → ALL_CASES")
    print()
    print("  IMPORT")
    print("  from evals.dataset_split import ALL_CASES, DEV_CASES, TEST_CASES")
    print("=" * 60)


if __name__ == "__main__":
    _report()
    if _collisions:
        sys.exit(1)
