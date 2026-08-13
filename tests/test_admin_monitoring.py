"""
tests/test_admin_monitoring.py — owner monitor metrics.
"""
from datetime import datetime, timezone
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from routers.admin import _build_monitor_metrics


def test_build_monitor_metrics_rolls_up_activation_and_retention():
    now = datetime(2026, 8, 13, 12, 0, tzinfo=timezone.utc)
    orgs = [
        {
            "id": "org-1",
            "plan": "workspace",
            "plan_status": "active",
            "created_at": "2026-07-01T00:00:00+00:00",
        },
        {
            "id": "org-2",
            "plan": "sandbox",
            "plan_status": "active",
            "created_at": "2026-08-10T00:00:00+00:00",
        },
    ]
    users = [
        {
            "org_id": "org-1",
            "calendar_connected": True,
            "created_at": "2026-07-02T00:00:00+00:00",
        },
        {
            "org_id": "org-2",
            "calendar_connected": False,
            "created_at": "2026-08-10T12:00:00+00:00",
        },
    ]
    commitments = [
        {
            "org_id": "org-1",
            "created_at": "2026-07-20T00:00:00+00:00",
            "last_followup_at": "2026-08-11T00:00:00+00:00",
            "reminder_sent_at": None,
        },
        {
            "org_id": "org-2",
            "created_at": "2026-08-12T00:00:00+00:00",
            "last_followup_at": None,
            "reminder_sent_at": None,
        },
    ]

    metrics = _build_monitor_metrics(orgs, users, commitments, now=now)

    assert metrics["total_orgs"] == 2
    assert metrics["paid_orgs"] == 1
    assert metrics["calendar_connected_orgs"] == 1
    assert metrics["captured_orgs"] == 2
    assert metrics["followed_up_orgs"] == 1
    assert metrics["retention_eligible_orgs"] == 1
    assert metrics["retained_orgs"] == 1
    assert metrics["installs_7d"] == 1
    assert metrics["users_7d"] == 1
    assert metrics["commitments_7d"] == 1
    assert metrics["followups_7d"] == 1
    assert metrics["active_orgs_30d"] == 2
