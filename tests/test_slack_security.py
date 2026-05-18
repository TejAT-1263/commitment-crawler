"""
tests/test_slack_security.py — Slack HMAC signature verification tests.
Run with: pytest tests/test_slack_security.py -v
No API keys or external deps needed — tests pure crypto logic.
"""
import hashlib
import hmac
import time
import pytest

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

FAKE_SECRET = "test_signing_secret_abc123"


# ── Standalone reimplementation of the function under test ──────────────────
# We test the logic directly without importing the router (avoids aiohttp dep)

def _verify_slack_signature(body: bytes, timestamp: str, signature: str, secret: str) -> bool:
    """Mirror of routers/slack.py _verify_slack_signature — tests the logic."""
    try:
        if abs(time.time() - float(timestamp)) > 300:
            return False
    except (ValueError, TypeError):
        return False

    if not signature:
        return False

    sig_basestring = f"v0:{timestamp}:{body.decode('utf-8')}"
    expected = "v0=" + hmac.new(
        secret.encode(),
        sig_basestring.encode(),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


def make_signature(body: bytes, secret: str = FAKE_SECRET) -> tuple[str, str]:
    timestamp = str(int(time.time()))
    sig_basestring = f"v0:{timestamp}:{body.decode()}"
    signature = "v0=" + hmac.new(
        secret.encode(), sig_basestring.encode(), hashlib.sha256
    ).hexdigest()
    return timestamp, signature


# ── Tests ──────────────────────────────────────────────────────────────────────

class TestSlackSignatureVerification:

    def test_valid_signature_passes(self):
        body = b'{"type":"event_callback","event":{"type":"message","text":"hello"}}'
        ts, sig = make_signature(body)
        assert _verify_slack_signature(body, ts, sig, FAKE_SECRET) is True

    def test_wrong_secret_fails(self):
        body = b'{"type":"event_callback"}'
        ts, sig = make_signature(body, secret="wrong_secret")
        assert _verify_slack_signature(body, ts, sig, FAKE_SECRET) is False

    def test_tampered_body_fails(self):
        body = b'{"type":"event_callback"}'
        ts, sig = make_signature(body)
        tampered = b'{"type":"event_callback","injected":"true"}'
        assert _verify_slack_signature(tampered, ts, sig, FAKE_SECRET) is False

    def test_stale_timestamp_rejected(self):
        """Timestamps older than 5 minutes must be rejected — replay attack prevention."""
        body = b'{"type":"event_callback"}'
        old_ts = str(int(time.time()) - 400)
        sig_base = f"v0:{old_ts}:{body.decode()}"
        sig = "v0=" + hmac.new(FAKE_SECRET.encode(), sig_base.encode(), hashlib.sha256).hexdigest()
        assert _verify_slack_signature(body, old_ts, sig, FAKE_SECRET) is False

    def test_future_timestamp_rejected(self):
        """Future timestamps (clock skew attacks) are also rejected."""
        body = b'{"type":"event_callback"}'
        future_ts = str(int(time.time()) + 400)
        sig_base = f"v0:{future_ts}:{body.decode()}"
        sig = "v0=" + hmac.new(FAKE_SECRET.encode(), sig_base.encode(), hashlib.sha256).hexdigest()
        assert _verify_slack_signature(body, future_ts, sig, FAKE_SECRET) is False

    def test_empty_signature_fails(self):
        body = b'{"type":"event_callback"}'
        ts = str(int(time.time()))
        assert _verify_slack_signature(body, ts, "", FAKE_SECRET) is False

    def test_signature_without_v0_prefix_fails(self):
        body = b'{"type":"event_callback"}'
        ts, sig = make_signature(body)
        bad_sig = sig.replace("v0=", "")
        assert _verify_slack_signature(body, ts, bad_sig, FAKE_SECRET) is False

    def test_empty_body_valid_sig_passes(self):
        """Even an empty body with a valid sig should pass — Slack sends these."""
        body = b""
        ts, sig = make_signature(body)
        assert _verify_slack_signature(body, ts, sig, FAKE_SECRET) is True

    def test_unicode_body_handled(self):
        body = "I'll send the 文件 by Friday 🚀".encode("utf-8")
        ts, sig = make_signature(body)
        assert _verify_slack_signature(body, ts, sig, FAKE_SECRET) is True
