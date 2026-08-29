"""
add_adsense.py — Inserts the Google AdSense Auto Ads tag into all public
HTML pages under static/. Skips pages marked noindex (app.html, auth.html)
and any page that already has the tag.

Usage:
    python add_adsense.py ca-pub-XXXXXXXXXXXXXXXXXX

Replace ca-pub-XXXXXXXXXXXXXXXXXX with your real publisher ID from AdSense.
"""

import sys
import os
import glob

# ── Config ────────────────────────────────────────────────────────────────────

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")

# Pages that must never show ads.
# Includes: private/noindex pages + all pages linked in the site header/footer
# (brand pages, legal, company, compare pages, use-case nav pages).
# Ads will only appear on the deep SEO landing pages NOT listed here.
SKIP_FILES = {
    # ── Private / app pages ────────────────────────────────────────────────
    "app.html",
    "auth.html",
    # ── Header nav ────────────────────────────────────────────────────────
    "index.html",           # homepage
    "blog.html",            # blog index
    "changelog.html",
    # ── Footer — Use cases ────────────────────────────────────────────────
    "agency-accountability-slack.html",
    "client-deliverables-tracking.html",
    "sales-follow-up-tracking.html",
    "meeting-follow-up-accountability.html",
    # ── Footer — Compare ──────────────────────────────────────────────────
    "slack-lists-vs-commitment-crawler.html",
    "slack-ai-vs-commitment-crawler.html",
    "vs-slack-reminders.html",
    "chat-platforms-comparison.html",
    "slack-task-management.html",
    # ── Footer — Company ──────────────────────────────────────────────────
    "about.html",
    "support.html",
    # ── Footer — Legal ────────────────────────────────────────────────────
    "security.html",
    "privacy.html",
    "terms.html",
    "refund.html",
    # ── Other ────────────────────────────────────────────────────────────────────────────
    "slack-marketplace-apps.html",  # noindex — Google wont serve ads anyway
    "waitlist.html",                # conversion page — ads would hurt signups
}

# Marker — used to detect if the tag is already present (idempotent)
ADSENSE_MARKER = "pagead2.googlesyndication.com"

# ── Main ──────────────────────────────────────────────────────────────────────

def build_tag(publisher_id: str) -> str:
    return (
        "\n  <!-- Google AdSense Auto Ads -->\n"
        f'  <script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js'
        f'?client={publisher_id}" crossorigin="anonymous"></script>\n'
    )


def process(publisher_id: str) -> None:
    tag = build_tag(publisher_id)
    html_files = sorted(glob.glob(os.path.join(STATIC_DIR, "*.html")))

    added, skipped_private, skipped_exists, errors = 0, 0, 0, 0

    for path in html_files:
        filename = os.path.basename(path)

        if filename in SKIP_FILES:
            print(f"  [skip — private]  {filename}")
            skipped_private += 1
            continue

        with open(path, "r", encoding="utf-8") as f:
            content = f.read()

        if ADSENSE_MARKER in content:
            print(f"  [skip — exists]   {filename}")
            skipped_exists += 1
            continue

        # Insert just before </head>
        if "</head>" not in content:
            print(f"  [ERROR — no </head>] {filename}")
            errors += 1
            continue

        updated = content.replace("</head>", f"{tag}</head>", 1)

        with open(path, "w", encoding="utf-8") as f:
            f.write(updated)

        print(f"  [added]           {filename}")
        added += 1

    print(f"\nDone — {added} pages updated, "
          f"{skipped_private} private (skipped), "
          f"{skipped_exists} already had tag (skipped), "
          f"{errors} errors.")


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].startswith("ca-pub-"):
        print("Usage: python add_adsense.py ca-pub-XXXXXXXXXXXXXXXXXX")
        sys.exit(1)

    pub_id = sys.argv[1].strip()
    print(f"\nAdding AdSense Auto Ads tag (publisher: {pub_id})\n")
    process(pub_id)
