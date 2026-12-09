"""
tests/test_admin_roles.py — role split for platform-owner access.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from config import Settings


def test_superadmin_emails_override_legacy_admin_emails():
    settings = Settings(
        _env_file=None,
        admin_emails="legacy@example.com",
        superadmin_emails="owner@example.com, second@example.com",
    )

    assert settings.admin_email_set == {"legacy@example.com"}
    assert settings.superadmin_email_set == {
        "owner@example.com",
        "second@example.com",
    }


def test_superadmin_emails_fall_back_to_legacy_admin_emails():
    settings = Settings(_env_file=None, admin_emails="founder@example.com", superadmin_emails="")

    assert settings.superadmin_email_set == {"founder@example.com"}
