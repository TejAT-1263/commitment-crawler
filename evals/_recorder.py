"""
evals/_recorder.py — Persist every eval run to disk.

Terminal output is ephemeral and scrolls away. Every run writes two artifacts:

  evals/results/<UTC timestamp>__<script>__<model>.txt
      Full transcript of the run, exactly as printed.

  evals/results/history.jsonl
      One JSON object per run. Machine-readable, append-only, so quality and
      latency can be tracked over time and regressions spotted between runs.

Usage:

    from evals._recorder import Recorder

    with Recorder("test_extraction", model="llama-3.3-70b-versatile") as rec:
        ...                       # everything printed is captured
        rec.summary(valid=True, precision=0.93, ...)
"""
import io
import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone

RESULTS_DIR = os.path.join(os.path.dirname(__file__), "results")
HISTORY_PATH = os.path.join(RESULTS_DIR, "history.jsonl")


def _git_rev() -> str | None:
    """Short commit hash, so a result can be tied to the code that produced it."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            capture_output=True, text=True, timeout=5,
        )
        rev = out.stdout.strip()
        return rev or None
    except Exception:  # noqa: BLE001
        return None


def _git_dirty() -> bool | None:
    """True if the working tree has uncommitted changes at run time."""
    try:
        out = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            capture_output=True, text=True, timeout=5,
        )
        return bool(out.stdout.strip())
    except Exception:  # noqa: BLE001
        return None


class _Tee(io.TextIOBase):
    """Write to the real stdout and an in-memory buffer simultaneously."""

    def __init__(self, stream, buffer: io.StringIO):
        self._stream = stream
        self._buffer = buffer

    def write(self, s: str) -> int:
        self._stream.write(s)
        self._buffer.write(s)
        return len(s)

    def flush(self) -> None:
        self._stream.flush()


class Recorder:
    def __init__(self, script: str, model: str | None = None, **meta):
        self.script = script
        self.model = model
        self.meta = meta
        self.started = datetime.now(timezone.utc)
        self._buffer = io.StringIO()
        self._orig_stdout = None
        self._summary: dict = {}
        self.transcript_path: str | None = None

    def __enter__(self) -> "Recorder":
        os.makedirs(RESULTS_DIR, exist_ok=True)
        self._orig_stdout = sys.stdout
        sys.stdout = _Tee(self._orig_stdout, self._buffer)
        return self

    def summary(self, **fields) -> None:
        """Record structured metrics for history.jsonl. Call before exiting."""
        self._summary.update(fields)

    def __exit__(self, exc_type, exc, tb) -> bool:
        if self._orig_stdout is not None:
            sys.stdout = self._orig_stdout

        finished = datetime.now(timezone.utc)
        stamp = self.started.strftime("%Y-%m-%dT%H-%M-%SZ")
        safe_model = (self.model or "default").replace("/", "-")
        fname = f"{stamp}__{self.script}__{safe_model}.txt"
        self.transcript_path = os.path.join(RESULTS_DIR, fname)

        transcript = self._buffer.getvalue()
        if exc is not None:
            transcript += f"\n\n!!! RUN RAISED {exc_type.__name__}: {exc}\n"

        header = (
            f"# {self.script}\n"
            f"# started   {self.started.isoformat(timespec='seconds')}\n"
            f"# finished  {finished.isoformat(timespec='seconds')}\n"
            f"# model     {self.model or '(config default)'}\n"
            f"# git       {_git_rev() or 'unknown'}"
            f"{' (dirty)' if _git_dirty() else ''}\n"
            f"# python    {platform.python_version()} on {platform.platform()}\n"
            + "#" * 68 + "\n\n"
        )

        try:
            with open(self.transcript_path, "w", encoding="utf-8") as f:
                f.write(header + transcript)
        except Exception as write_exc:  # noqa: BLE001
            print(f"[recorder] could not write transcript: {write_exc}")

        record = {
            "timestamp": self.started.isoformat(timespec="seconds"),
            "script": self.script,
            "model": self.model,
            "git": _git_rev(),
            "git_dirty": _git_dirty(),
            "duration_s": round((finished - self.started).total_seconds(), 2),
            "crashed": exc is not None,
            **self.meta,
            **self._summary,
        }
        try:
            with open(HISTORY_PATH, "a", encoding="utf-8") as f:
                f.write(json.dumps(record) + "\n")
        except Exception as write_exc:  # noqa: BLE001
            print(f"[recorder] could not append history: {write_exc}")

        print(f"\n[recorder] transcript -> {self.transcript_path}")
        print(f"[recorder] history    -> {HISTORY_PATH}")

        return False  # never swallow exceptions
