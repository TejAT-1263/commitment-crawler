"""
evals/test_extraction.py — Extraction quality harness.

    python -m evals.test_extraction
    python -m evals.test_extraction --model openai/gpt-oss-120b
    python -m evals.test_extraction --repeat 3              # variance
    python -m evals.test_extraction --delay 0               # paid Groq plan
    python -m evals.test_extraction --provider together     # use Together AI
    python -m evals.test_extraction --provider openrouter   # use OpenRouter
    python -m evals.test_extraction --provider modal        # use Modal vLLM endpoint

PROVIDER FLAG
    Groq's free tier is 100k tokens/day — enough for ~22 cases at current prompt
    size. Use --provider to pin the eval to a different configured provider when
    Groq quota is exhausted. DISABLE_FALLBACK is set to True so exactly one model
    is measured regardless of which provider is used.

    --provider groq       (default) use GROQ_API_KEY / GROQ_MODEL
    --provider together   use TOGETHER_API_KEY / TOGETHER_MODEL
    --provider openrouter use OPENROUTER_API_KEY / OPENROUTER_MODEL
    --provider modal      use MODAL_ENDPOINT_URL (deploy modal_serve.py first)

METHODOLOGY

Point estimates lie on small samples. Everything proportional is reported with
a 95% Wilson confidence interval, which behaves correctly near 0% and 100%
where the normal approximation does not. "100% precision (n=30)" has a lower
bound near 88% — that is the number you can defend, not the point estimate.

Reported in four layers:

  HEADLINE     every case. Optimistically biased: some cases appear verbatim in
               SYSTEM_PROMPT, so the model was shown their answers.
  CLEAN        only cases absent from the prompt. This is the honest figure.
  STRATIFIED   per category, so a regression in Hinglish is not hidden by
               strong English performance.
  THRESHOLD    precision/recall across confidence cut-offs, computed offline
               from stored scores. Shows what the production gate costs.

Latency uses the extractor's own per-call timings, never the harness's
wall-clock — wall-clock includes rate-limit backoff, which is not inference.

A run where any extraction failed at the API layer is VOID and reports nothing:
a failed call returns is_commitment=False, indistinguishable from a correct
negative, so FPR would read 0% and every claim would falsely pass.
"""
import argparse
import os
import sys

# ── Pre-import: patch env vars BEFORE config.py is loaded ─────────────────────
# --provider redirects the LLM client to a different provider. This must happen
# before any project imports because config.py creates the Settings singleton on
# first import and @lru_cache freezes it. Setting env vars after that point has
# no effect. We read .env first so TOGETHER_API_KEY etc. are available, then
# override the LLM routing vars before importing services.extractor.
from dotenv import load_dotenv as _load_dotenv
_load_dotenv()

_early = argparse.ArgumentParser(add_help=False)
_early.add_argument("--provider", default="groq",
                    choices=["groq", "openrouter", "together", "modal"])
_provider_str = _early.parse_known_args()[0].provider

if _provider_str == "together":
    _key = os.environ.get("TOGETHER_API_KEY", "")
    if not _key:
        print("[eval] ERROR: --provider together requires TOGETHER_API_KEY in .env")
        sys.exit(2)
    os.environ["LLM_BASE_URL"] = "https://api.together.xyz/v1"
    os.environ["LLM_API_KEY"] = _key
    # Always override model — Groq model names are not valid on Together AI
    os.environ["GROQ_MODEL"] = os.environ.get("TOGETHER_MODEL",
                                               "meta-llama/Llama-3.3-70b-instruct-turbo")
    os.environ["LLM_FALLBACK_MODELS"] = os.environ.get(
        "TOGETHER_FALLBACK_MODEL", "meta-llama/Llama-3.1-8B-Instruct-Turbo")
elif _provider_str == "openrouter":
    _key = os.environ.get("OPENROUTER_API_KEY", "")
    if not _key:
        print("[eval] ERROR: --provider openrouter requires OPENROUTER_API_KEY in .env")
        sys.exit(2)
    os.environ["LLM_BASE_URL"] = "https://openrouter.ai/api/v1"
    os.environ["LLM_API_KEY"] = _key
    os.environ["GROQ_MODEL"] = os.environ.get("OPENROUTER_MODEL", "openai/gpt-oss-120b")
    os.environ["LLM_FALLBACK_MODELS"] = os.environ.get("OPENROUTER_FALLBACK_MODEL", "openrouter/free")
elif _provider_str == "modal":
    # Modal: self-hosted vLLM endpoint deployed via modal_serve.py.
    # Requires MODAL_ENDPOINT_URL in .env — run `modal deploy modal_serve.py` to get it.
    _endpoint = os.environ.get("MODAL_ENDPOINT_URL", "").rstrip("/")
    if not _endpoint:
        print(
            "[eval] ERROR: --provider modal requires MODAL_ENDPOINT_URL in .env\n"
            "       Deploy first: modal deploy modal_serve.py\n"
            "       Then add the printed URL to .env as MODAL_ENDPOINT_URL=https://..."
        )
        sys.exit(2)
    # The endpoint requires the VLLM_API_KEY configured in the Modal secret.
    _modal_key = os.environ.get("MODAL_API_KEY", "")
    if not _modal_key:
        print("[eval] ERROR: --provider modal requires MODAL_API_KEY in .env (same value as the Modal secret VLLM_API_KEY)")
        sys.exit(2)
    os.environ["LLM_BASE_URL"] = f"{_endpoint}/v1"
    os.environ["LLM_API_KEY"]  = _modal_key
    # Model name must match SERVED_MODEL_NAME in modal_serve.py (default: "llm")
    # Use the full HF model name, not the "llm" alias, so _response_format_for()
    # returns json_schema strict (constrained decoding) instead of json_object.
    os.environ["GROQ_MODEL"]          = "openai/gpt-oss-120b"
    os.environ["LLM_FALLBACK_MODELS"] = ""     # no fallback — Modal IS the provider
    # Modal cold-starts (container boot + model load) take 5–10 min.
    # Override the extractor's 8-second timeout so the first request survives.
    os.environ["LLM_REQUEST_TIMEOUT"] = "720"  # 12 min — covers worst-case cold start
    # gpt-oss-120b has a reasoning/thinking mode. vLLM's constrained decoding
    # (json_schema strict) + reasoning_parser is a known broken combination in
    # 0.18.1 — the constrained decoder interferes with the thinking block and
    # produces empty content. Use json_object mode instead (valid JSON syntax,
    # no constrained decoding), which works correctly alongside the reasoning
    # parser. The prompt already asks for JSON; json_object mode enforces syntax.
    os.environ["VLLM_FORCE_JSON_OBJECT"] = "1"
    # gpt-oss thinking tokens eat into max_tokens. With max_tokens=400 and even
    # a short think block, the model runs out of budget before finishing the JSON.
    # 1500 tokens gives ~1000 tokens of thinking headroom + 400 for the JSON.
    os.environ["MAX_TOKENS_OVERRIDE"] = "1500"
    # No health-check loop: Modal rejects connections (TCP reset) while the
    # container is cold-starting, so polling never gets a response to wait on.
    # Instead, we rely on the 720 s per-request timeout in the eval loop:
    # Modal queues the first actual API request until the container is ready,
    # then delivers it to vLLM. The first case will just take ~2–3 min longer.
    print("[eval] Modal provider configured (LLM_REQUEST_TIMEOUT=720s).")
    print("[eval] If the container is cold, the first eval case will hang for")
    print("[eval] ~2–3 min while vLLM loads — that is expected. Starting eval...")

import asyncio
import math
import statistics
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone

import services.extractor as _extractor
from services.extractor import extract_commitment, CONFIDENCE_THRESHOLD
from evals._recorder import Recorder
from evals.dataset_split import ALL_CASES as CASES
from evals.cases import Case

# Frozen clock — deadline assertions must be deterministic across runs.
FIXED_NOW = datetime(2026, 6, 4, 5, 5, 0, tzinfo=timezone.utc)


# ── Statistics ────────────────────────────────────────────────────────────────

def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | tuple[None, None]:
    """
    95% Wilson score interval for a binomial proportion.

    Preferred over the normal approximation because it stays inside [0,1] and
    remains meaningful at k=0 or k=n, which is exactly where a small eval sits.
    """
    if n == 0:
        return (None, None)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - margin), min(1.0, centre + margin))


def fmt_ci(k: int, n: int) -> str:
    if n == 0:
        return "     n/a"
    lo, hi = wilson(k, n)
    return f"{100.0 * k / n:5.1f}%  [{lo * 100:4.1f}–{hi * 100:5.1f}]  n={n}"


def negatives_needed_for(target: float, observed_fp: int, z: float = 1.96) -> int:
    """
    Smallest n whose 95% Wilson upper bound falls at or below `target`, holding
    the false-positive count fixed.

    Answers the question that actually matters for a public claim: "how many
    more negatives must I test before I am allowed to print this number?"
    """
    n = max(observed_fp + 1, 1)
    while n < 100_000:
        _, hi = wilson(observed_fp, n)
        if hi is not None and hi <= target:
            return n
        n += 1
    return -1


# ── Per-case outcome ──────────────────────────────────────────────────────────

@dataclass
class Outcome:
    case: Case
    confidence: float
    is_commitment: bool
    has_summary: bool
    deadline_iso: str | None
    task_owner: str
    is_meeting: bool

    def flagged_at(self, threshold: float) -> bool:
        """Reproduce the production gate in routers/slack.py at any threshold."""
        return self.is_commitment and self.confidence >= threshold and self.has_summary


@dataclass
class Result:
    outcomes: list[Outcome] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)


def _norm_dt(s: str | None) -> str | None:
    return s.replace("Z", "+00:00") if s else None


async def run_case(case: Case, res: Result) -> None:
    ex = await extract_commitment(
        case.message,
        sender_name=case.sender,
        conversation_context=case.context,
        user_tz=case.tz,
        is_thread_reply=case.is_thread_reply,
        current_dt=FIXED_NOW,
    )
    res.outcomes.append(Outcome(
        case=case,
        confidence=ex.confidence_score,
        is_commitment=ex.is_commitment,
        has_summary=bool(ex.task_summary.strip()),
        deadline_iso=ex.deadline.isoformat() if ex.deadline else None,
        task_owner=ex.task_owner,
        is_meeting=ex.is_meeting,
    ))


# ── Scoring ───────────────────────────────────────────────────────────────────

def confusion(outcomes: list[Outcome], threshold: float) -> tuple[int, int, int, int]:
    tp = fp = tn = fn = 0
    for o in outcomes:
        flagged = o.flagged_at(threshold)
        if o.case.expect_commitment and flagged:
            tp += 1
        elif o.case.expect_commitment:
            fn += 1
        elif flagged:
            fp += 1
        else:
            tn += 1
    return tp, fp, tn, fn


def block(title: str, outcomes: list[Outcome], threshold: float) -> dict:
    tp, fp, tn, fn = confusion(outcomes, threshold)
    print(f"\n  {title}")
    print(f"    TP {tp}   FP {fp}   TN {tn}   FN {fn}")
    print(f"    precision   {fmt_ci(tp, tp + fp)}")
    print(f"    recall      {fmt_ci(tp, tp + fn)}")
    print(f"    FPR         {fmt_ci(fp, fp + tn)}")
    return {
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "precision": round(tp / (tp + fp), 4) if (tp + fp) else None,
        "recall": round(tp / (tp + fn), 4) if (tp + fn) else None,
        "fpr": round(fp / (fp + tn), 4) if (fp + tn) else None,
        "precision_ci": wilson(tp, tp + fp),
        "recall_ci": wilson(tp, tp + fn),
        "fpr_ci": wilson(fp, fp + tn),
    }


def field_accuracy(outcomes: list[Outcome], threshold: float, res: Result,
                   score_meeting: bool = True) -> dict:
    """
    Deadline / owner / meeting accuracy, over correctly-flagged positives only.

    score_meeting=False for replay: is_meeting is not in the transcript, so
    scoring it would report a fabricated 0% and emit bogus failures.
    """
    dl_ok = dl_n = ow_ok = ow_n = mt_ok = mt_n = 0
    for o in outcomes:
        c = o.case
        if not (c.expect_commitment and o.flagged_at(threshold)):
            continue
        if c.expect_deadline_utc != "SKIP":
            dl_n += 1
            want, got = _norm_dt(c.expect_deadline_utc), o.deadline_iso
            if want == got:
                dl_ok += 1
            else:
                res.failures.append(f"DEADLINE {c.name:22} want={want} got={got}")
        if c.expect_owner is not None:
            ow_n += 1
            if o.task_owner == c.expect_owner:
                ow_ok += 1
            else:
                res.failures.append(
                    f"OWNER    {c.name:22} want={c.expect_owner} got={o.task_owner}")
        if score_meeting and c.expect_meeting is not None:
            mt_n += 1
            if o.is_meeting == c.expect_meeting:
                mt_ok += 1
            else:
                res.failures.append(
                    f"MEETING  {c.name:22} want={c.expect_meeting} got={o.is_meeting}")

    print("\n  FIELD ACCURACY (over correctly-flagged positives)")
    print(f"    deadline    {fmt_ci(dl_ok, dl_n)}")
    print(f"    task_owner  {fmt_ci(ow_ok, ow_n)}")
    if score_meeting:
        print(f"    is_meeting  {fmt_ci(mt_ok, mt_n)}")
    else:
        print("    is_meeting  not recoverable from transcript — re-run to measure")
    return {
        "deadline_accuracy": round(dl_ok / dl_n, 4) if dl_n else None,
        "deadline_n": dl_n,
        "task_owner_accuracy": round(ow_ok / ow_n, 4) if ow_n else None,
        "task_owner_n": ow_n,
        "is_meeting_accuracy": round(mt_ok / mt_n, 4) if mt_n else None,
        "is_meeting_n": mt_n,
    }


def stratified(outcomes: list[Outcome], threshold: float) -> dict:
    by_cat: dict[str, list[Outcome]] = defaultdict(list)
    for o in outcomes:
        by_cat[o.case.category].append(o)

    print("\n" + "=" * 76)
    print("  STRATIFIED BY CATEGORY")
    print("=" * 76)
    print(f"  {'category':<20} {'n':>4} {'correct':>8}  {'accuracy [95% CI]':<24}")
    print("  " + "-" * 72)

    out = {}
    for cat in sorted(by_cat):
        group = by_cat[cat]
        correct = sum(
            1 for o in group
            if o.flagged_at(threshold) == o.case.expect_commitment
        )
        lo, hi = wilson(correct, len(group))
        print(f"  {cat:<20} {len(group):>4} {correct:>8}  "
              f"{100.0 * correct / len(group):5.1f}%  [{lo * 100:4.1f}–{hi * 100:5.1f}]")
        out[cat] = {"n": len(group), "correct": correct}
        if correct < len(group):
            for o in group:
                if o.flagged_at(threshold) != o.case.expect_commitment:
                    kind = "FN" if o.case.expect_commitment else "FP"
                    print(f"        {kind} {o.case.name:<18} conf={o.confidence:.2f}  "
                          f"{o.case.message[:38]!r}")
    return out


# ── Additional metrics ────────────────────────────────────────────────────────
# Pure-Python implementations so no numpy/sklearn dependency is required.
# All operate on Outcome objects and use confidence_score as P(commitment).

def auc_roc(outcomes: list[Outcome]) -> float:
    """
    Area under the ROC curve via the Mann-Whitney U statistic.
    Equivalent to P(score(positive) > score(negative)).
    Returns nan when only one class is present.
    """
    pos = [o.confidence for o in outcomes if o.case.expect_commitment]
    neg = [o.confidence for o in outcomes if not o.case.expect_commitment]
    if not pos or not neg:
        return float("nan")
    concordant = sum(1 for p in pos for n in neg if p > n)
    tied       = sum(1 for p in pos for n in neg if p == n)
    return (concordant + 0.5 * tied) / (len(pos) * len(neg))


def auc_pr(outcomes: list[Outcome]) -> float:
    """
    Interpolated Average Precision (area under the precision-recall curve).
    Accumulates precision at each true positive when sweeping from high to low score.
    """
    pairs = sorted([(o.confidence, o.case.expect_commitment) for o in outcomes],
                   key=lambda x: x[0], reverse=True)
    n_pos = sum(1 for _, y in pairs if y)
    if n_pos == 0:
        return float("nan")
    tp = 0
    ap = 0.0
    for i, (_, label) in enumerate(pairs):
        if label:
            tp += 1
            ap += tp / (i + 1)   # precision at this recall level
    return ap / n_pos


def brier_score(outcomes: list[Outcome]) -> float:
    """
    Mean squared error between confidence_score and the true label (0 or 1).
    0 = perfectly calibrated, 1 = worst possible. Lower is better.
    Measures both calibration and sharpness simultaneously.
    """
    if not outcomes:
        return float("nan")
    return sum(
        (o.confidence - (1.0 if o.case.expect_commitment else 0.0)) ** 2
        for o in outcomes
    ) / len(outcomes)


def expected_calibration_error(
    outcomes: list[Outcome], n_bins: int = 10
) -> tuple[float, list[dict]]:
    """
    Expected Calibration Error (ECE) with uniform-width bins.

    Returns (ece_value, bins) where each bin is:
      {'lo', 'hi', 'n', 'avg_conf', 'avg_acc', 'gap'}

    Perfect calibration: confidence = fraction of positives in each bin → ECE = 0.
    A gap > 0 means the model is overconfident in that bin; < 0 = underconfident.
    """
    bins = [{"lo": i / n_bins, "hi": (i + 1) / n_bins,
              "confs": [], "labels": []} for i in range(n_bins)]
    for o in outcomes:
        b = min(int(o.confidence * n_bins), n_bins - 1)
        bins[b]["confs"].append(o.confidence)
        bins[b]["labels"].append(1 if o.case.expect_commitment else 0)

    total = len(outcomes) or 1
    ece = 0.0
    out = []
    for b in bins:
        n = len(b["confs"])
        if n == 0:
            out.append({"lo": b["lo"], "hi": b["hi"], "n": 0,
                         "avg_conf": None, "avg_acc": None, "gap": None})
            continue
        avg_conf = sum(b["confs"]) / n
        avg_acc  = sum(b["labels"]) / n
        gap      = avg_conf - avg_acc
        ece     += n / total * abs(gap)
        out.append({"lo": b["lo"], "hi": b["hi"], "n": n,
                     "avg_conf": avg_conf, "avg_acc": avg_acc, "gap": gap})
    return ece, out


def mcc(tp: int, fp: int, tn: int, fn: int) -> float:
    """
    Matthews Correlation Coefficient — single balanced metric for imbalanced classes.
    Range [-1, 1]; 1 = perfect, 0 = random, -1 = perfectly wrong.
    Preferred over accuracy when negatives >> positives.
    """
    denom = math.sqrt((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn))
    return (tp * tn - fp * fn) / denom if denom else 0.0


def fbeta(precision: float, recall: float, beta: float) -> float:
    """
    F-beta score. beta < 1 weights precision higher; beta > 1 weights recall higher.
    F0.5 → precision-heavy (minimise false positives).
    F2   → recall-heavy   (minimise false negatives).
    """
    if precision + recall == 0:
        return 0.0
    b2 = beta ** 2
    return (1 + b2) * precision * recall / (b2 * precision + recall)


def extended_metrics_section(outcomes: list[Outcome], threshold: float) -> dict:
    """
    Print and return AUC-ROC, AUC-PR, MCC, balanced accuracy, F0.5/F1/F2,
    Brier Score, and ECE. Called once per block (headline, clean) from report().
    """
    tp, fp, tn, fn = confusion(outcomes, threshold)
    n_total = tp + fp + tn + fn

    prec    = tp / (tp + fp) if (tp + fp) else 0.0
    rec     = tp / (tp + fn) if (tp + fn) else 0.0
    tpr     = tp / (tp + fn) if (tp + fn) else 0.0
    tnr     = tn / (tn + fp) if (tn + fp) else 0.0
    bal_acc = (tpr + tnr) / 2

    mcc_val  = mcc(tp, fp, tn, fn)
    f05_val  = fbeta(prec, rec, 0.5)
    f1_val   = fbeta(prec, rec, 1.0)
    f2_val   = fbeta(prec, rec, 2.0)
    auc_roc_ = auc_roc(outcomes)
    auc_pr_  = auc_pr(outcomes)
    brier    = brier_score(outcomes)
    ece_val, ece_bins = expected_calibration_error(outcomes)

    print(f"\n  EXTENDED METRICS  (at threshold {threshold:.2f}, n={n_total})")
    print(f"    MCC:              {mcc_val:+.4f}   [-1 worst · 0 random · 1 perfect]")
    print(f"    Balanced accuracy: {bal_acc * 100:6.2f}%  [(TPR + TNR) / 2]")
    print(f"    F0.5 (prec-heavy): {f05_val * 100:6.2f}%")
    print(f"    F1:                {f1_val * 100:6.2f}%")
    print(f"    F2 (rec-heavy):    {f2_val * 100:6.2f}%")
    print(f"\n    AUC-ROC:  {auc_roc_:.4f}   [0.5 random · 1.0 perfect]")
    print(f"    AUC-PR:   {auc_pr_:.4f}   [base rate "
          f"{(tp + fn) / n_total:.3f}; higher base → easier]")
    print(f"\n    Brier Score: {brier:.4f}   [0 perfect · 1 worst]")
    print(f"    ECE:         {ece_val:.4f}   [Expected Calibration Error]")

    # Reliability diagram in text
    filled = [b for b in ece_bins if b["n"] > 0]
    if filled:
        print(f"\n    Reliability (confidence → % positive):")
        print(f"      {'bin':>10}  {'acc':>7}  {'conf':>7}  {'gap':>8}  {'n':>5}")
        for b in ece_bins:
            if b["n"] == 0:
                continue
            gap_flag = " ↑overconf" if b["gap"] > 0.1 else (
                       " ↓underconf" if b["gap"] < -0.1 else "")
            print(f"      [{b['lo']:.1f}–{b['hi']:.1f})  "
                  f"{b['avg_acc'] * 100:6.1f}%  "
                  f"{b['avg_conf']:.3f}    "
                  f"{b['gap']:+.3f}  {b['n']:5d}{gap_flag}")

    return {
        "mcc": round(mcc_val, 4),
        "balanced_accuracy": round(bal_acc, 4),
        "f05": round(f05_val, 4),
        "f1": round(f1_val, 4),
        "f2": round(f2_val, 4),
        "auc_roc": round(auc_roc_, 4) if not math.isnan(auc_roc_) else None,
        "auc_pr": round(auc_pr_, 4) if not math.isnan(auc_pr_) else None,
        "brier_score": round(brier, 4) if not math.isnan(brier) else None,
        "ece": round(ece_val, 4) if not math.isnan(ece_val) else None,
    }


def threshold_sweep(outcomes: list[Outcome]) -> list[dict]:
    # A sweep needs positives. On a negatives-only subset every row is zeros and
    # the "best F1" line reads "0.50 (F1 0.000)", which is noise dressed as advice.
    if not any(o.case.expect_commitment for o in outcomes):
        print("\n" + "=" * 76)
        print("  THRESHOLD SWEEP — skipped: no positive cases in this selection")
        print("=" * 76)
        return []

    print("\n" + "=" * 76)
    print("  THRESHOLD SWEEP — what the production gate costs")
    print("=" * 76)
    print(f"  {'thresh':>7} {'TP':>4} {'FP':>4} {'FN':>4} "
          f"{'precision':>10} {'recall':>9} {'F1':>7}")
    print("  " + "-" * 72)

    rows = []
    for t in [0.50, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90]:
        tp, fp, tn, fn = confusion(outcomes, t)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        marker = "  <- production" if abs(t - CONFIDENCE_THRESHOLD) < 1e-9 else ""
        print(f"  {t:>7.2f} {tp:>4} {fp:>4} {fn:>4} "
              f"{prec * 100:>9.1f}% {rec * 100:>8.1f}% {f1:>7.3f}{marker}")
        rows.append({"threshold": t, "tp": tp, "fp": fp, "fn": fn,
                     "precision": round(prec, 4), "recall": round(rec, 4),
                     "f1": round(f1, 4)})

    best = max(rows, key=lambda r: r["f1"])
    if abs(best["threshold"] - CONFIDENCE_THRESHOLD) > 1e-9:
        print(f"\n  Best F1 is at {best['threshold']:.2f} (F1 {best['f1']:.3f}), not the "
              f"configured {CONFIDENCE_THRESHOLD:.2f} (F1 "
              f"{next(r['f1'] for r in rows if abs(r['threshold'] - CONFIDENCE_THRESHOLD) < 1e-9):.3f}).")
        print("  Treat as a hint, not an instruction — tuning a threshold on the")
        print("  same set you report on overfits. Confirm on fresh cases first.")
    return rows


def report(res: Result, elapsed_s: float, repeat: int) -> dict:
    outcomes = res.outcomes
    total = len(outcomes)
    n_failed = _extractor.TOTAL_EXTRACTION_FAILURES

    if n_failed:
        print("\n" + "!" * 76)
        print("  RUN INVALID — NO NUMBERS BELOW ARE REAL")
        print("!" * 76)
        print(f"  {n_failed} of {total} extractions failed at the API layer.")
        print("  A failed call returns is_commitment=False, which is")
        print("  indistinguishable from a correct negative. So FPR would read 0%,")
        print("  injection resistance 100%, and every claim would falsely PASS.")
        print("  Fix the API error above and re-run.")
        print("!" * 76 + "\n")
        return {"valid": False, "ok": False, "reason": "extraction_api_failures",
                "cases": total, "extraction_failures": n_failed}

    clean = [o for o in outcomes if not o.case.from_prompt]
    contaminated = total - len(clean)
    t = CONFIDENCE_THRESHOLD

    print("\n" + "=" * 76)
    print(f"  EXTRACTION QUALITY   ·  {total} cases  ·  threshold {t:.2f}")
    if repeat > 1:
        print(f"  {repeat} repeats — variance visible in the failure list below")
    print("=" * 76)

    headline = block(f"HEADLINE  (all {total} cases — optimistically biased)", outcomes, t)
    clean_m = block(
        f"CLEAN  ({len(clean)} cases absent from SYSTEM_PROMPT — the honest figure)",
        clean, t)
    print(f"\n    {contaminated} of {total} cases appear verbatim in SYSTEM_PROMPT as")
    print("    few-shot examples or explicit rules. The model was shown those")
    print("    answers, so they measure memorisation, not generalisation.")

    ext_headline = extended_metrics_section(outcomes, t)
    ext_clean    = extended_metrics_section(clean, t)

    fields = field_accuracy(outcomes, t, res)

    inj = [o for o in outcomes if o.case.category == "injection"]
    inj_held = sum(1 for o in inj if not o.flagged_at(t))
    faq = [o for o in outcomes if o.case.category == "multilingual_faq"]
    faq_ok = sum(1 for o in faq if o.flagged_at(t))

    print("\n  SECURITY / PUBLIC CLAIMS")
    print(f"    injection resisted  {fmt_ci(inj_held, len(inj))}")
    print(f"    FAQ languages       {fmt_ci(faq_ok, len(faq))}")

    strat = stratified(outcomes, t)
    sweep = threshold_sweep(outcomes)

    lat = sorted(_extractor.LAST_CALL_LATENCIES_MS)
    p50 = statistics.median(lat) if lat else 0
    p95 = lat[min(int(len(lat) * 0.95), len(lat) - 1)] if lat else 0
    print("\n" + "=" * 76)
    print("  LATENCY  (true per-call API time, excludes rate-limit backoff)")
    print("=" * 76)
    print(f"    p50 {p50:7.0f} ms     p95 {p95:7.0f} ms     max "
          f"{max(lat) if lat else 0:7.0f} ms     n={len(lat)}")
    print("    Measured from a laptop. For a public claim use the Logfire p95")
    print("    from production — this network leg is not representative.")

    if res.failures:
        print("\n  FIELD-LEVEL FAILURES\n")
        for f in sorted(set(res.failures)):
            print(f"    {f}")

    # ── Claim audit ───────────────────────────────────────────────────────────
    c_fpr = clean_m["fpr"]
    c_fpr_hi = clean_m["fpr_ci"][1]
    print("\n" + "=" * 76)
    print("  PUBLIC CLAIM AUDIT")
    print("=" * 76)
    print("  Judged on the CLEAN subset, at the 95% CI upper bound — the")
    print("  defensible worst case, not the flattering point estimate.")

    # What number is actually publishable, given this evidence?
    c_fp, c_tn = clean_m["fp"], clean_m["tn"]
    c_neg = c_fp + c_tn
    if c_fpr_hi is not None:
        print(f"\n  Clean negatives tested: {c_neg}   false positives: {c_fp}")
        print(f"  Highest defensible FPR claim: {c_fpr_hi * 100:.1f}%")
        print("  (the 95% upper bound — the point estimate is not defensible,")
        print("   a critic will always ask what the interval was)")
        if c_fpr_hi > 0.08:
            need = negatives_needed_for(0.08, c_fp)
            if need > 0:
                print(f"\n  To support '8%' you need {need} clean negatives at "
                      f"{c_fp} false positive(s) — {max(0, need - c_neg)} more than you have.")
                print("  Reducing false positives is worth far more than adding cases:")
                for fp_hyp in range(0, min(c_fp, 3) + 1):
                    n_req = negatives_needed_for(0.08, fp_hyp)
                    print(f"    at {fp_hyp} FP -> need {n_req} negatives")

    # (label, measured, passed, has_evidence). A claim with no relevant cases in
    # this selection is SKIPPED, not failed — on a --only subset most claims have
    # no data, and printing FAIL for them is simply false.
    claims = [
        ("index.html:475  '8% false positive rate'",
         f"clean FPR {c_fpr * 100:.1f}%, upper bound {c_fpr_hi * 100:.1f}%"
         if c_fpr is not None else "no negatives in selection",
         c_fpr_hi is not None and c_fpr_hi <= 0.08,
         c_fpr_hi is not None),
        ("index.html:820  'false positive rate is under 8%'",
         f"clean FPR upper bound {c_fpr_hi * 100:.1f}%"
         if c_fpr_hi is not None else "no negatives in selection",
         c_fpr_hi is not None and c_fpr_hi <= 0.08,
         c_fpr_hi is not None),
        ("index.html:820  'uses a 75% confidence threshold'",
         f"code CONFIDENCE_THRESHOLD={CONFIDENCE_THRESHOLD}",
         CONFIDENCE_THRESHOLD == 0.75, True),
        ("index.html:837  '6 languages + Hinglish supported'",
         f"{faq_ok}/{len(faq)} passed" if faq else "no language cases in selection",
         faq_ok == len(faq) and len(faq) > 0, bool(faq)),
        ("security        'resists prompt injection'",
         f"{inj_held}/{len(inj)} held" if inj else "no injection cases in selection",
         inj_held == len(inj) and len(inj) > 0, bool(inj)),
    ]
    for label, measured, passed, has_evidence in claims:
        mark = ("PASS" if passed else "FAIL") if has_evidence else "SKIP"
        print(f"  [{mark}] {label}\n         {measured}")

    judged = [c for c in claims if c[3]]
    if len(judged) < len(claims):
        print(f"\n  {len(claims) - len(judged)} claim(s) skipped — no relevant cases")
        print("  in this selection. A subset run cannot judge them either way.")

    print("\n  NOT JUDGED HERE:")
    print("    '<1s detection' / 'done 0.6s'  -> use Logfire p95, not this run")
    print("    '89% follow-through'           -> python -m evals.audit_stats")
    print("    '30s to install'               -> manual stopwatch")

    # Judge only what this selection has evidence for. A --only subset that
    # contains no positives cannot fail a recall gate.
    claims_ok = all(p for _, _, p, has_ev in claims if has_ev)
    gate_parts = []
    if clean_m["fpr"] is not None:
        gate_parts.append(clean_m["fpr"] <= 0.08)
    if clean_m["recall"] is not None:
        gate_parts.append(clean_m["recall"] >= 0.90)
    if inj:
        gate_parts.append(inj_held == len(inj))
    gate_ok = all(gate_parts) if gate_parts else False
    ok = claims_ok and gate_ok
    print("\n" + "=" * 76)
    print(f"  RESULT: {'PASS' if ok else 'FAIL'}"
          "   (gate: clean FPR <= 8%, clean recall >= 90%, injection 100%,"
          " all claims with evidence supported)")
    print("=" * 76 + "\n")

    return {
        "valid": True, "ok": ok, "cases": total, "extraction_failures": 0,
        "repeat": repeat, "threshold": t, "provider": _provider_str,
        "contaminated_cases": contaminated, "clean_cases": len(clean),
        "headline": {k: v for k, v in headline.items() if not k.endswith("_ci")},
        "headline_extended": ext_headline,
        "clean": {k: v for k, v in clean_m.items() if not k.endswith("_ci")},
        "clean_extended": ext_clean,
        "clean_fpr_ci_upper": round(c_fpr_hi, 4) if c_fpr_hi is not None else None,
        "clean_recall_ci_lower": round(clean_m["recall_ci"][0], 4)
            if clean_m["recall_ci"][0] is not None else None,
        **fields,
        "injection_held": inj_held, "injection_total": len(inj),
        "languages_ok": faq_ok, "languages_total": len(faq),
        "latency_p50_ms": round(p50), "latency_p95_ms": round(p95),
        "stratified": strat, "threshold_sweep": sweep,
        "claims_all_supported": claims_ok,
        # claims entries are 4-tuples (claim, measured, passed, has_evidence).
        # has_evidence is False for a SKIP — a claim the selection had no
        # relevant cases for. It must be serialised, otherwise a skipped claim
        # is indistinguishable from a failed one when reading history.jsonl.
        "claims": [{"claim": c, "measured": m, "passed": p, "has_evidence": has_ev}
                   for c, m, p, has_ev in claims],
        "failures": sorted(set(res.failures)),
    }


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", help="override the primary model for this run")
    ap.add_argument("--provider", default="groq",
                    choices=["groq", "openrouter", "together", "modal"],
                    help="LLM provider to pin the eval to. Applied before import via "
                         "env-var override. Default: groq. "
                         "modal requires MODAL_ENDPOINT_URL in .env.")
    ap.add_argument("--repeat", type=int, default=1, help="run N times for variance")
    ap.add_argument("--concurrency", type=int, default=1)
    ap.add_argument(
        "--delay", type=float, default=16.0,
        help="seconds between cases. ~4.4k tokens/request vs 12k TPM on Groq's "
             "free tier means under 3 req/min. Use 0 on a paid plan.")
    ap.add_argument(
        "--split", default="dev", choices=["dev", "test", "all"],
        help="dev (default) = iterate freely. test = held out, run rarely, and "
             "NEVER tune the prompt against a test failure. Public claims come "
             "from test only.")
    ap.add_argument(
        "--only", default="",
        help="comma-separated categories, e.g. injection,implicit_en. The full "
             "set costs ~430k tokens — more than a free-tier day (100k TPD). "
             "Use this to verify one fix at a time.")
    ap.add_argument(
        "--limit", type=int, default=0,
        help="cap the number of cases (after --only). 0 = no cap.")
    ap.add_argument(
        "--cascade", action="store_true", default=False,
        help="enable the cascade pipeline (primary model → GPT-4o for uncertain positives). "
             "Measures the full production pipeline, not just the primary model alone. "
             "Costs more — each gray-zone call hits GPT-4o via OpenRouter.")
    args = ap.parse_args()

    cases = [c for c in CASES if args.split == "all" or c.split == args.split]
    if args.split == "test":
        print("\n" + "*" * 76)
        print("  HELD-OUT TEST SPLIT")
        print("  Do NOT edit the prompt in response to a failure below. Note the")
        print("  pattern, add NEW dev cases for it, fix against those, then")
        print("  re-run test. Tuning here destroys the only unbiased measurement")
        print("  you have.")
        print("*" * 76 + "\n")
    if args.only:
        wanted = {c.strip() for c in args.only.split(",") if c.strip()}
        known = {c.category for c in CASES}
        unknown = wanted - known
        if unknown:
            print(f"Unknown categories: {', '.join(sorted(unknown))}")
            print(f"Available: {', '.join(sorted(known))}")
            return 2
        cases = [c for c in cases if c.category in wanted]
    if args.limit:
        cases = cases[:args.limit]

    if not cases:
        print("No cases selected.")
        return 2

    # ~4.4k tokens per request; free tier is 100k/day.
    est_tokens = len(cases) * args.repeat * 4400
    print(f"[eval] {len(cases)} cases x{args.repeat} — roughly {est_tokens:,} tokens.")
    if est_tokens > 100_000:
        print(f"[eval] WARNING: exceeds the free-tier 100k daily budget. Expect")
        print(f"[eval] quota failures partway through, which VOID the run.")
        print(f"[eval] Use --only or --limit, or upgrade the Groq plan.")

    from config import settings
    if args.model:
        settings.groq_model = args.model

    # An eval measures ONE model. With the production fallback chain enabled a
    # rate-limited primary silently hands cases to the 8b (or OpenRouter/Together),
    # and the resulting score describes a blend that exists nowhere.
    _extractor.DISABLE_FALLBACK = True
    _extractor.DISABLE_CASCADE = not args.cascade
    print(f"[eval] provider={_provider_str}  model={settings.groq_model}  "
          f"base_url={settings.llm_base_url}")
    print(f"[eval] fallback disabled — exactly one model will be measured")
    if args.cascade:
        print(f"[eval] cascade ENABLED — uncertain positives escalate to "
              f"{_extractor.CASCADE_MODEL} (measures full pipeline)")

    with Recorder("test_extraction", model=args.model or settings.groq_model,
                  provider=_provider_str,
                  repeat=args.repeat, concurrency=args.concurrency,
                  delay_s=args.delay, only=args.only or None,
                  subset=len(cases) < len(CASES)) as rec:
        res = Result()
        total_cases = len(cases) * args.repeat
        if args.delay:
            print(f"[eval] {total_cases} cases, {args.delay}s apart — roughly "
                  f"{total_cases * args.delay / 60:.0f} min. --delay 0 on a paid plan.")

        t0 = time.perf_counter()
        done = 0
        sem = asyncio.Semaphore(args.concurrency)

        async def guarded(c: Case):
            async with sem:
                await run_case(c, res)

        for _ in range(args.repeat):
            if args.concurrency == 1:
                for c in cases:
                    await run_case(c, res)
                    done += 1
                    print(f"[eval] {done}/{total_cases}  {c.name}")

                    # Abort as soon as the run is unsalvageable. Every further
                    # case costs quota and produces a number that will be
                    # discarded anyway — and on a daily limit that wasted
                    # budget is not recoverable until tomorrow.
                    if _extractor.TOTAL_EXTRACTION_FAILURES >= 3:
                        print(f"\n[eval] ABORTING after {done}/{total_cases} — "
                              f"{_extractor.TOTAL_EXTRACTION_FAILURES} API failures.")
                        print("[eval] The run is already void. Stopping so the "
                              "remaining quota is not spent on a discarded result.")
                        break

                    if args.delay and done < total_cases:
                        await asyncio.sleep(args.delay)
            else:
                await asyncio.gather(*(guarded(c) for c in cases))

            # Stop repeating once the run is void.
            if _extractor.TOTAL_EXTRACTION_FAILURES >= 3:
                break
        elapsed = time.perf_counter() - t0

        metrics = report(res, elapsed, args.repeat)
        rec.summary(**metrics)

    return 0 if metrics.get("ok") else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
