"""
conftest.py — Shared pytest fixtures and configuration.
"""
import pytest
import os
import sys
import socket

# Make sure project root is on the path for all tests
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# Set dummy env vars so config.py doesn't fail on import during tests
os.environ.setdefault("SUPABASE_URL", "https://test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_KEY", "test-key")
os.environ.setdefault("OPENROUTER_API_KEY", "sk-or-test")
os.environ.setdefault("GROQ_API_KEY", "sk-test-groq-dummy-key")
os.environ.setdefault("SLACK_SIGNING_SECRET", "test-signing-secret")
os.environ.setdefault("SLACK_BOT_TOKEN", "test-bot-token-placeholder")
os.environ.setdefault("SLACK_CLIENT_ID", "test-client-id")
os.environ.setdefault("SLACK_CLIENT_SECRET", "test-client-secret")


def _is_local_address(address) -> bool:
    if isinstance(address, str):
        return True  # Unix sockets / platform-local endpoints.
    if not isinstance(address, tuple) or not address:
        return False
    host = str(address[0]).lower()
    return host in {"127.0.0.1", "localhost", "::1"}


@pytest.fixture(autouse=True)
def block_external_network(monkeypatch, request):
    """Fail fast if a test tries to reach the public network.

    Manual integration tests may opt out with @pytest.mark.allow_network.
    """
    if request.node.get_closest_marker("allow_network") or "manual_integration_test.py" in str(request.node.fspath):
        return

    real_create_connection = socket.create_connection
    real_connect = socket.socket.connect

    def guarded_create_connection(address, *args, **kwargs):
        if not _is_local_address(address):
            raise RuntimeError(f"External network blocked during tests: {address!r}")
        return real_create_connection(address, *args, **kwargs)

    def guarded_connect(self, address):
        if not _is_local_address(address):
            raise RuntimeError(f"External network blocked during tests: {address!r}")
        return real_connect(self, address)

    monkeypatch.setattr(socket, "create_connection", guarded_create_connection)
    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
