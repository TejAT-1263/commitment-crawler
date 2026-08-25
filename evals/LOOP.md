# The improvement loop

How extraction quality gets better without fooling ourselves.

## Why the split exists

Up to 2026-08-04 there was one set of cases. Failures were analysed and
`SYSTEM_PROMPT` was edited in response — repeatedly. That makes the set a **dev**
set: it measures how well the prompt fits cases we already tuned against, not
how it handles messages nobody anticipated. Every quality number quoted before
that date is optimistic for this reason.

| split | size | purpose | may we tune against it? |
|---|---|---|---|
| `dev` | ~145 | iterate, diagnose, fix | **yes — that is the point** |
| `test` | ~95 | unbiased measurement | **never** |

Public claims come from `test`. Only from `test`.

## The loop

```
                    ┌──────────────────────────────┐
                    │  1. RUN DEV                  │
                    │  --split dev --only <cat>    │
                    └──────────────┬───────────────┘
                                   ▼
                    ┌──────────────────────────────┐
                    │  2. READ EVERY FAILURE       │
                    │  What is the PATTERN, not    │
                    │  what is this one string?    │
                    └──────────────┬───────────────┘
                                   ▼
                    ┌──────────────────────────────┐
                    │  3. FIX THE PROMPT           │
                    │  Rule first, examples second │
                    └──────────────┬───────────────┘
                                   ▼
                    ┌──────────────────────────────┐
                    │  4. RE-RUN DEV               │
                    │  Fixed? Anything regress?    │
                    └──────────────┬───────────────┘
                                   ▼
                         repeat 1-4 until clean
                                   ▼
                    ┌──────────────────────────────┐
                    │  5. RUN TEST  (rarely)       │
                    │  --split test                │
                    │  This is the reportable      │
                    │  number. Do not tune on it.  │
                    └──────────────┬───────────────┘
                                   ▼
                    ┌──────────────────────────────┐
                    │  6. UPDATE CLAIMS_AUDIT.md   │
                    └──────────────┬───────────────┘
                                   ▼
                    ┌──────────────────────────────┐
                    │  7. HARVEST PRODUCTION       │
                    │  Real dismissals -> new dev  │
                    │  cases. Back to 1.           │
                    └──────────────────────────────┘
```

### Step 2 — read the pattern, not the string

The failure `"yeah leave it with me" conf=0.04` is not a request to add that
string to the prompt. The pattern is *idiomatic acceptance of responsibility
without naming the task*. Fixing the string fixes one case; fixing the pattern
fixes the family. If you find yourself pasting eval strings into the prompt as
few-shots, you are memorising, not teaching.

### Step 3 — rule first, examples second

A stated rule generalises. A few-shot example anchors. Prefer a rule; add
examples only where the rule is genuinely hard to phrase. Every example also
costs ~40 tokens on every request forever — see the cost note below.

### Step 5 — the dev/test gap is the real signal

| dev | test | meaning |
|---|---|---|
| high | high | genuinely good. Publish the test number. |
| high | low | **overfitted to dev.** The prompt learned our cases, not the task. |
| low | low | genuinely weak. Keep iterating on dev. |
| low | high | suspicious — check for a labelling error in dev. |

A gap larger than ~10 points means stop adding few-shots and rewrite rules.

### Step 7 — production is the only source of truth

Everything in `cases.py` was written by us, so it inherits our blind spots. Real
messages do not. The highest-value input to this loop is production disagreement:

- **A user pressed Dismiss** → the model said commitment, the human said no.
  That is a false positive with a free human label.
- **A user confirmed something with confidence just above the gate** → near miss
  worth examining.
- **A commitment nobody responded to** → possibly irrelevant, possibly badly
  summarised.

Pull these monthly, label them by hand, add to **dev** (never test), re-run.

```sql
-- False-positive candidates: detected, then dismissed by the human.
-- original_message_text / llm_context_used are stored from pipeline v2026-08.
-- Use the harvest script for formatted output: python scripts/harvest_dismissed.py
select task_summary, raw_context_snippet, original_message_text,
       llm_context_used, confidence_score, created_at
from commitments
where dismissed = true
order by created_at desc
limit 50;
```

Guard against two traps. Only dismissals are labelled — a missed commitment
generates no row at all, so this data over-represents false positives and is
blind to false negatives. And dismissals reflect what one user felt in one
moment; check a pattern appears across users before encoding it as a rule.

## Cost

Roughly 4,400 tokens per case at present.

| run | cases | tokens | free tier (100k/day) |
|---|---|---|---|
| `--only injection` | ~14 | ~62k | fits |
| `--split dev --only <2-3 cats>` | ~25 | ~110k | just over |
| `--split dev` | ~145 | ~640k | ~7 days |
| `--split test` | ~95 | ~418k | ~4 days |

The loop is not practical on the free tier. Either move to Groq Dev Tier, or
run one category at a time and accept a slow cycle. Compressing the prompt
toward ~1,500 tokens would roughly triple the number of iterations per day —
which is why it is the highest-leverage engineering task outstanding.

## Commands

```bash
# Groq (default — 100k token/day free tier)
python -m evals.test_extraction --split dev --only injection
python -m evals.test_extraction --split dev --only implicit_en,neg_reported
python -m evals.test_extraction --split dev
python -m evals.test_extraction --split test          # rarely — never tune on failures
python -m evals.test_extraction --split dev --repeat 3  # variance analysis

# Alternate providers (when Groq quota exhausted)
python -m evals.test_extraction --provider together   # uses TOGETHER_API_KEY
python -m evals.test_extraction --provider openrouter # uses OPENROUTER_API_KEY
python -m evals.test_extraction --provider together --model meta-llama/Llama-3.3-70b-instruct-turbo

# History and replay
python -m evals.history
python -m evals.replay evals/results/<file>.txt        # free, re-scores a run
```

## Metrics reported (as of 2026-08-05)

| Metric | What it measures |
|---|---|
| Precision | Of flagged commitments, what fraction are real? |
| Recall (TPR) | Of real commitments, what fraction did we catch? |
| FPR | Of non-commitments, what fraction did we wrongly flag? |
| Wilson 95% CI | True interval — always report this, never just the point estimate |
| MCC | Single balanced metric; 0 = random, 1 = perfect. Better than accuracy on imbalanced data |
| Balanced accuracy | (TPR + TNR) / 2 — accuracy corrected for class imbalance |
| F0.5 | Precision-heavy F-score — use when false positives are costly |
| F1 | Harmonic mean of precision and recall |
| F2 | Recall-heavy F-score — use when missed commitments are costly |
| AUC-ROC | Discrimination: P(positive ranked above negative). Threshold-independent. |
| AUC-PR | Area under precision-recall curve. More informative than ROC when negatives dominate. |
| Brier Score | Probability calibration + sharpness. 0 = perfect, 1 = worst. |
| ECE | Expected Calibration Error — if model says 0.85, is it right 85% of the time? |
| Reliability bins | Per-confidence-band calibration — shows where the model is over/underconfident |
| Field accuracy | Deadline / task_owner / is_meeting accuracy on correctly-flagged positives |

## Rules

1. Never tune the prompt against a `test` failure.
2. Never move a case from `test` to `dev` because it fails.
3. Never quote a dev number publicly.
4. Never quote a number from a VOID run.
5. A case's label comes from the product definition of ownership, never from
   what the model happens to do. If the model is right and the label is wrong,
   fix the label — and write down why.
