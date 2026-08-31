#!/usr/bin/env python3
"""
Submit URLs to IndexNow (Bing + other search engines).
Run this after deploying new or updated pages:

    python3 submit_indexnow.py
"""
import urllib.request
import json
import sys
import ssl

# macOS ships with Python that doesn't use the system cert store by default.
# This creates a context that skips verification — safe for a one-off submit script.
ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

KEY = "d0ae673c5fc2b12dbc4203ff8856daf4"
HOST = "www.commitmentcrawler.com"
KEY_LOCATION = f"https://{HOST}/{KEY}.txt"

# Add new URLs here whenever you publish new pages or update existing ones
URLS = [
    # Blog posts (Aug 2026)
    "https://www.commitmentcrawler.com/blog/best-slack-accountability-bots-2026",
    "https://www.commitmentcrawler.com/blog/how-to-track-action-items-in-slack",
    "https://www.commitmentcrawler.com/blog/slack-follow-up-bot",
    "https://www.commitmentcrawler.com/blog/remote-team-accountability-slack",
    "https://www.commitmentcrawler.com/blog/slack-commitment-tracking-vs-asana-notion",
    # SEO pages (Aug 2026)
    "https://www.commitmentcrawler.com/slack-accountability-bot",
    "https://www.commitmentcrawler.com/track-slack-tasks",
    "https://www.commitmentcrawler.com/commitment-tracker",
    # Blog index
    "https://www.commitmentcrawler.com/blog",
    # Trust layer pages (Aug 2026)
    "https://www.commitmentcrawler.com/customers",
    "https://www.commitmentcrawler.com/press",
    "https://www.commitmentcrawler.com/vs-geekbot",
    "https://www.commitmentcrawler.com/vs-threadpatrol",
]

payload = json.dumps({
    "host": HOST,
    "key": KEY,
    "keyLocation": KEY_LOCATION,
    "urlList": URLS
}).encode("utf-8")

print(f"Submitting {len(URLS)} URLs to IndexNow...")
req = urllib.request.Request(
    "https://api.indexnow.org/indexnow",
    data=payload,
    headers={"Content-Type": "application/json; charset=utf-8"},
    method="POST"
)
try:
    with urllib.request.urlopen(req, timeout=15, context=ctx) as resp:
        print(f"✓ {resp.status} {resp.reason} — URLs queued for indexing")
except urllib.error.HTTPError as e:
    body = e.read().decode()
    print(f"✗ HTTP {e.code}: {e.reason}")
    if body:
        print(f"  {body[:300]}")
    sys.exit(1)
except Exception as ex:
    print(f"✗ {ex}")
    sys.exit(1)
