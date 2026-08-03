#!/usr/bin/env python3
"""
add_canonicals.py — Add <link rel="canonical"> to all public SEO/blog/legal pages.
Run from the project root: python3 add_canonicals.py
"""
import os

STATIC = os.path.join(os.path.dirname(__file__), "static")
BASE_URL = "https://www.commitmentcrawler.com"
ICON_PATTERN = '<link rel="icon" href="/static/favicon.png" type="image/png" sizes="64x64"/>'

# filename slug → canonical path
PAGES = {
    # SEO landing pages
    "vs-slack-reminders":               "/vs-slack-reminders",
    "slack-promises-disappear":          "/slack-promises-disappear",
    "slack-task-management":             "/slack-task-management",
    "ai-calendar-slack":                 "/ai-calendar-slack",
    "slack-alternatives-accountability": "/slack-alternatives-accountability",
    "chat-responses-commitments":        "/chat-responses-commitments",
    "slack-remote-teams":                "/slack-remote-teams",
    "slack-calendar-integration":        "/slack-calendar-integration",
    "daily-task-list":                   "/daily-task-list",
    "slack-notifications-guide":         "/slack-notifications-guide",
    "slack-marketplace-apps":            "/slack-marketplace-apps",
    "chat-platforms-comparison":         "/chat-platforms-comparison",
    "calendar-todo-list":                "/calendar-todo-list",
    "slack-workflow-automation":         "/slack-workflow-automation",
    "slack-survey-feedback":             "/slack-survey-feedback",
    "slack-startup-guide":               "/slack-startup-guide",
    "action-items-tracking":             "/action-items-tracking",
    "slack-meeting-follow-up":           "/slack-meeting-follow-up",
    "microsoft-teams-vs-slack-tasks":    "/microsoft-teams-vs-slack-tasks",
    "slack-project-management":          "/slack-project-management",
    "slack-deadline-tracking":           "/slack-deadline-tracking",
    "ai-commitment-detection":           "/ai-commitment-detection",
    "slack-standup-automation":          "/slack-standup-automation",
    "remote-team-accountability":        "/remote-team-accountability",
    "slack-email-integration":           "/slack-email-integration",
    "client-communication-tracking":     "/client-communication-tracking",
    "slack-productivity-tools-2026":     "/slack-productivity-tools-2026",
    # Blog
    "blog":                                      "/blog",
    "blog-product-analytics-dashboard":          "/blog/product-analytics-dashboard",
    "blog-introducing-commitment-crawler":       "/blog/introducing-commitment-crawler",
    "blog-how-ai-commitment-detection-works":    "/blog/how-ai-commitment-detection-works",
    # Company / legal
    "about":     "/about",
    "changelog": "/changelog",
    "support":   "/support",
    "security":  "/security",
    "privacy":   "/privacy",
    "terms":     "/terms",
    "refund":    "/refund",
}

updated = 0
skipped = 0
errors  = 0

for slug, path in PAGES.items():
    filepath = os.path.join(STATIC, f"{slug}.html")
    if not os.path.exists(filepath):
        print(f"⚠️  File not found: {slug}.html")
        errors += 1
        continue

    with open(filepath, "r", encoding="utf-8") as f:
        content = f.read()

    if 'rel="canonical"' in content:
        print(f"–  Already has canonical: {slug}.html")
        skipped += 1
        continue

    if ICON_PATTERN not in content:
        print(f"⚠️  Icon anchor not found in: {slug}.html — skipping")
        errors += 1
        continue

    canonical_tag = f'<link rel="canonical" href="{BASE_URL}{path}"/>\n'
    new_content = content.replace(ICON_PATTERN, canonical_tag + ICON_PATTERN, 1)

    with open(filepath, "w", encoding="utf-8") as f:
        f.write(new_content)

    print(f"✅ {slug}.html  →  {BASE_URL}{path}")
    updated += 1

print(f"\nDone. Updated: {updated}  |  Already had canonical: {skipped}  |  Errors: {errors}")
