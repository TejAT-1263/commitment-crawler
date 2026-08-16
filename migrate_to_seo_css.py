#!/usr/bin/env python3
"""
migrate_to_seo_css.py

For every SEO/blog HTML page:
  1. Remove the shared inline <style> block (16 lines, identical across pages)
  2. Remove the Inter Google Fonts <link> (not needed — sc.css uses Geist)
  3. Add <link rel="stylesheet" href="/static/css/seo.css"/> before sc.css
  4. Fix apple-touch-icon: /static/logo.png → /apple-touch-icon.png

Also fixes about.html for the apple-touch-icon only (no inline style block there).
"""

import re
from pathlib import Path

STATIC = Path(__file__).parent / "static"

# 39 SEO/blog pages that carry the shared inline style block
SEO_PAGES = [
    "action-items-tracking.html",
    "agency-accountability-roi.html",
    "agency-accountability-slack.html",
    "ai-calendar-slack.html",
    "ai-commitment-detection.html",
    "blog-how-ai-commitment-detection-works.html",
    "blog-introducing-commitment-crawler.html",
    "blog-product-analytics-dashboard.html",
    "blog.html",
    "calendar-todo-list.html",
    "chat-platforms-comparison.html",
    "chat-responses-commitments.html",
    "client-communication-tracking.html",
    "client-deliverables-tracking.html",
    "commitment-tracker.html",
    "daily-task-list.html",
    "meeting-follow-up-accountability.html",
    "microsoft-teams-vs-slack-tasks.html",
    "remote-team-accountability.html",
    "sales-follow-up-tracking.html",
    "slack-action-item-tracker.html",
    "slack-ai-vs-commitment-crawler.html",
    "slack-alternatives-accountability.html",
    "slack-calendar-integration.html",
    "slack-deadline-tracking.html",
    "slack-email-integration.html",
    "slack-lists-vs-commitment-crawler.html",
    "slack-marketplace-apps.html",
    "slack-meeting-follow-up.html",
    "slack-notifications-guide.html",
    "slack-productivity-tools-2026.html",
    "slack-project-management.html",
    "slack-remote-teams.html",
    "slack-standup-automation.html",
    "slack-startup-guide.html",
    "slack-survey-feedback.html",
    "slack-task-management.html",
    "slack-workflow-automation.html",
    "vs-slack-reminders.html",
]

INTER_FONT_PATTERN = re.compile(
    r'\n?<link[^>]+fonts\.googleapis\.com[^>]+Inter[^>]*/>\n?',
    re.IGNORECASE,
)

INLINE_STYLE_PATTERN = re.compile(
    r'\n?<style>.*?</style>\n?',
    re.DOTALL,
)

APPLE_TOUCH_PATTERN = re.compile(
    r'(<link\s+rel="apple-touch-icon"[^>]+href=")[^"]+(")',
    re.IGNORECASE,
)

SC_CSS_LINK = '<link rel="stylesheet" href="/static/css/sc.css"/>'
SEO_CSS_LINK = '<link rel="stylesheet" href="/static/css/seo.css"/>'
INSERTION = f'{SEO_CSS_LINK}\n{SC_CSS_LINK}'

def migrate_seo_page(path: Path) -> dict:
    original = path.read_text(encoding="utf-8")
    html = original

    changes = []

    # 1. Remove Inter font link
    if "fonts.googleapis.com" in html and "Inter" in html:
        html = INTER_FONT_PATTERN.sub("\n", html)
        changes.append("removed Inter font link")

    # 2. Remove inline <style> block
    if "<style>" in html:
        html = INLINE_STYLE_PATTERN.sub("\n", html, count=1)
        changes.append("removed inline <style> block")

    # 3. Add seo.css before sc.css (only once)
    if SC_CSS_LINK in html and SEO_CSS_LINK not in html:
        html = html.replace(SC_CSS_LINK, INSERTION)
        changes.append("added seo.css link")

    # 4. Fix apple-touch-icon
    if "/static/logo.png" in html and 'apple-touch-icon' in html:
        html = APPLE_TOUCH_PATTERN.sub(r'\1/apple-touch-icon.png\2', html)
        changes.append("fixed apple-touch-icon href")

    if html != original:
        path.write_text(html, encoding="utf-8")
        return {"file": path.name, "ok": True, "changes": changes}
    else:
        return {"file": path.name, "ok": True, "changes": ["no changes needed"]}


def fix_about_icon(path: Path) -> dict:
    """about.html: only fix the apple-touch-icon, no style block."""
    if not path.exists():
        return {"file": "about.html", "ok": False, "changes": ["file not found"]}
    original = path.read_text(encoding="utf-8")
    html = APPLE_TOUCH_PATTERN.sub(r'\1/apple-touch-icon.png\2', original)
    if html != original:
        path.write_text(html, encoding="utf-8")
        return {"file": "about.html", "ok": True, "changes": ["fixed apple-touch-icon href"]}
    return {"file": "about.html", "ok": True, "changes": ["no changes needed"]}


def main():
    results = []
    missing = []

    for name in SEO_PAGES:
        p = STATIC / name
        if not p.exists():
            missing.append(name)
            results.append({"file": name, "ok": False, "changes": ["FILE NOT FOUND"]})
        else:
            results.append(migrate_seo_page(p))

    results.append(fix_about_icon(STATIC / "about.html"))

    # Summary
    print(f"\n{'='*60}")
    print(f"  seo.css migration — {len(results)} files processed")
    print(f"{'='*60}")
    ok = sum(1 for r in results if r["ok"])
    print(f"  OK: {ok}   FAILED: {len(results) - ok}")
    if missing:
        print(f"\n  MISSING FILES:")
        for m in missing:
            print(f"    - {m}")
    print()
    for r in results:
        status = "✓" if r["ok"] else "✗"
        print(f"  {status} {r['file']}")
        for c in r["changes"]:
            print(f"      → {c}")
    print()


if __name__ == "__main__":
    main()
