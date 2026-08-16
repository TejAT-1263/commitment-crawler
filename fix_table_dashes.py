#!/usr/bin/env python3
"""
fix_table_dashes.py

In every <td> inside a .comp-table, replace
  " — Some explanation"
with
  <br/><span class="td-note">Some explanation</span>

so the main value (Yes / No / Low / etc.) stays on line 1
and the qualifier drops to a smaller second line.

Also adds .td-note styling to static/css/seo.css if not already present.
"""

import re
from pathlib import Path

STATIC = Path(__file__).parent / "static"
SEO_CSS = STATIC / "css" / "seo.css"

# Pattern: an em-dash (—) with surrounding spaces inside a <td> cell
# We replace the FIRST occurrence of  " — " in each cell content
EM_DASH_RE = re.compile(r' — ')

# CSS to add (only once)
TD_NOTE_CSS = """
/* Table cell qualifier — drops below the main value */
.comp-table td .td-note{
  display:block;
  font-size:.8rem;
  color:var(--text-3);
  line-height:1.5;
  margin-top:3px;
}
"""

def fix_html(path: Path) -> bool:
    original = path.read_text(encoding="utf-8")

    # Find all <td ...>...</td> blocks and fix em-dashes inside them
    def replace_dash_in_td(m):
        td_open = m.group(1)   # e.g. <td class="no">
        content = m.group(2)   # inner text
        td_close = m.group(3)  # </td>

        # Only replace the FIRST em-dash in the cell, and only if it looks like
        # "short value — longer explanation" (not just prose sentences with —)
        # Heuristic: replace if there's content before AND after the dash
        if ' — ' in content:
            parts = content.split(' — ', 1)
            before = parts[0].strip()
            after = parts[1].strip()
            # Only replace if the "before" part is short (the main value)
            if len(before) < 60:
                content = f'{before}<br/><span class="td-note">{after}</span>'

        return f'{td_open}{content}{td_close}'

    # Match <td ...> ... </td> — single-line only (all our tables are single-line cells)
    TD_RE = re.compile(r'(<td[^>]*>)([^<].*?)(</td>)', re.DOTALL)

    # Only process cells that contain —
    def replace_if_dash(m):
        if ' — ' in m.group(2):
            return replace_dash_in_td(m)
        return m.group(0)

    fixed = TD_RE.sub(replace_if_dash, original)

    if fixed != original:
        path.write_text(fixed, encoding="utf-8")
        return True
    return False


def add_css():
    css = SEO_CSS.read_text(encoding="utf-8")
    if ".td-note" not in css:
        SEO_CSS.write_text(css + TD_NOTE_CSS, encoding="utf-8")
        print("  ✓ Added .td-note to seo.css")
    else:
        print("  · .td-note already in seo.css")


def main():
    print("\nFixing em-dashes in comp-table cells...")
    add_css()

    changed = []
    for html in sorted(STATIC.glob("*.html")):
        if fix_html(html):
            changed.append(html.name)

    print(f"\n  Fixed {len(changed)} files:")
    for f in changed:
        print(f"    · {f}")
    print()


if __name__ == "__main__":
    main()
