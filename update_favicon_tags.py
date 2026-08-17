#!/usr/bin/env python3
"""
update_favicon_tags.py — Point every page at the new favicon set.

    python3 make_favicons.py        # generate the images first
    python3 update_favicon_tags.py  # then rewrite the <link> tags

Replaces the single line currently in every page:

    <link rel="icon" href="/static/favicon.png" type="image/png" sizes="64x64"/>
    <link rel="apple-touch-icon" sizes="180x180" href="/static/logo.png"/>

Two problems with that line. `sizes="64x64"` describes a file that is actually
1000x1000, and 64 is not one of the sizes search engines look for. And the
apple-touch-icon points at logo.png — the full wordmark — so anyone who adds the
site to an iOS home screen gets unreadable shrunken text instead of the mark.

Idempotent: skips any file already carrying the new block.
"""
import os
import re
import sys

STATIC = "static"

OLD_PATTERN = re.compile(
    r'<link rel="icon"[^>]*>\s*(?:<link rel="apple-touch-icon"[^>]*>)?',
    re.IGNORECASE,
)

NEW_BLOCK = (
    '<link rel="icon" href="/favicon.ico" sizes="any"/>'
    '<link rel="icon" type="image/png" sizes="48x48" href="/static/favicon-48.png"/>'
    '<link rel="icon" type="image/png" sizes="96x96" href="/static/favicon-96.png"/>'
    '<link rel="icon" type="image/png" sizes="192x192" href="/static/favicon-192.png"/>'
    '<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png"/>'
)

MARKER = "favicon-192.png"


def main() -> int:
    if not os.path.isdir(STATIC):
        print(f"Run from the project root — no {STATIC}/ here.")
        return 2

    required = ["favicon-48.png", "favicon-96.png", "favicon-192.png",
                "apple-touch-icon.png", "favicon.ico"]
    missing = [f for f in required if not os.path.exists(os.path.join(STATIC, f))]
    if missing:
        print("Missing generated images: " + ", ".join(missing))
        print("Run  python3 make_favicons.py  first.")
        return 2

    updated = skipped = nomatch = 0
    for name in sorted(os.listdir(STATIC)):
        if not name.endswith(".html"):
            continue
        path = os.path.join(STATIC, name)
        with open(path, encoding="utf-8") as f:
            html = f.read()

        if MARKER in html:
            skipped += 1
            continue
        if not OLD_PATTERN.search(html):
            print(f"–  no icon tags found: {name}")
            nomatch += 1
            continue

        with open(path, "w", encoding="utf-8") as f:
            f.write(OLD_PATTERN.sub(NEW_BLOCK, html, count=1))
        print(f"✅ {name}")
        updated += 1

    print(f"\nUpdated {updated} · already current {skipped} · no tags {nomatch}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
