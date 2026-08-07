# Eval results

Written automatically by `evals/_recorder.py`. Do not edit by hand.

## Contents

**`history.jsonl`** — append-only, one JSON object per run. Machine-readable
summary: metrics, model, git commit, whether the working tree was dirty, and
whether the run was valid. This is the audit trail — **commit it**.

**`<timestamp>__<script>__<model>.txt`** — full transcript of each run, exactly
as printed to the terminal, with a header recording the model, git revision and
Python/OS version. Useful for diffing two runs to see which cases changed.
These accumulate; prune old ones freely.

## Reading it back

```bash
python -m evals.history                        # table of recent runs
python -m evals.history --script test_extraction
python -m evals.history --limit 5
```

## Interpreting `valid`

A run marked `VOID` (`"valid": false`) means extractions failed at the API layer
— bad key, unsupported parameter, rate limit, network. Those runs carry **no
information about model quality**: every case returns `is_commitment=False` by
default, so FPR reads 0%, injection resistance reads 100%, and latency measures
error round-trips. Never quote numbers from a VOID run.

## Where the conclusions live

`CLAIMS_AUDIT.md` in the project root is the human-facing summary — which public
claims are supported, which are not, and the evidence. Update it after each run.
