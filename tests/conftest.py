"""
conftest.py — Shared pytest fixtures and configuration.
"""
import pytest
import os
import sys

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
