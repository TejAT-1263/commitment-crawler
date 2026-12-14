#!/usr/bin/env python3
"""
Build the read-only marketing website for GitHub Pages.

The FastAPI app serves the marketing pages from static/. This script turns
those same pages into a plain static site in _site/ that needs no server:

  * every public route from routers/pages.py becomes an .html file
    (/privacy -> privacy.html)
  * sign-in, sign-up and "Get started" links are removed, as are the
    pricing section and the live-stats bar on the homepage
  * scripts that need the backend (auth, waitlist, stats, Paddle) are dropped,
    and the analytics beacons are turned into no-ops
  * sitemap.xml, robots.txt, favicons, CNAME and a 404 page are written

Run:  python scripts/build_static_site.py [--out DIR]   (default: _site/)
Deps: beautifulsoup4
"""
from __future__ import annotations

import ast
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
OUT = ROOT / "_site"
DOMAIN = "www.commitmentcrawler.com"
BASE_URL = os.environ.get("PAGES_BASE_URL", f"https://{DOMAIN}").rstrip("/")
BASE_PATH = urlparse(BASE_URL).path

# Links to anything under these paths are removed from every page.
BLOCKED_PREFIXES = (
    "/auth", "/app", "/waitlist", "/dashboard", "/admin", "/login",
    "/signup", "/reset-password", "/api/", "/oauth", "/connect-",
)
# Pages that only work with the backend.
EXCLUDED_PAGES = {"app.html", "auth.html", "waitlist.html", "reset-password.html"}
# Scripts that only work with the backend.
DROPPED_SCRIPTS = ("index-stats.js", "waitlist.js", "auth.js", "app.js",
                   "paddle.js", "reset-password.js", "admin-")
EXCLUDED_JS = {"app.js", "auth.js", "waitlist.js", "index-stats.js",
               "reset-password.js", "admin-orgs.js", "admin-promo.js"}
# Analytics scripts whose sendEvent() posts to the backend.
BEACON_JS = {"landing-analytics.js", "index-main.js"}


def load_routes() -> tuple[dict[str, str], dict[str, str]]:
    """Include only public handlers that directly return _page("file.html")."""
    tree = ast.parse((ROOT / "routers" / "pages.py").read_text(encoding="utf-8"))
    routes = {"/": "index.html"}
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if len(node.body) != 1 or not isinstance(node.body[0], ast.Return):
            continue
        call = node.body[0].value
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                and call.func.id == "_page"):
            continue
        filename = ast.literal_eval(call.args[0])
        for decorator in node.decorator_list:
            if not (isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Attribute)
                    and decorator.func.attr == "get"):
                continue
            route = ast.literal_eval(decorator.args[0])
            if filename not in EXCLUDED_PAGES and not is_blocked(route):
                routes[route] = filename
    if len(routes) == 1:
        raise ValueError("No public _page routes found in routers/pages.py")
    indexed = {r: f for r, f in routes.items()
               if not BeautifulSoup((STATIC / f).read_text(encoding="utf-8"), "html.parser")
               .select_one('meta[name="robots"][content*="noindex" i]')}
    return routes, indexed


def out_path_for(route: str) -> Path:
    if route == "/":
        return OUT / "index.html"
    return OUT / (route.strip("/") + ".html")


def is_blocked(href: str) -> bool:
    href = href.strip()
    if href in {"#pricing", "/#pricing"}:
        return True
    parsed = urlparse(href)
    if parsed.netloc and parsed.netloc not in {DOMAIN, "commitmentcrawler.com"}:
        return False
    path = parsed.path or ""
    return any(path == p.rstrip("/") or path.startswith(p) for p in BLOCKED_PREFIXES)


def clean_page(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")

    for a in soup.find_all("a", href=True):
        if not is_blocked(a["href"]):
            continue
        classes = " ".join(a.get("class", []))
        if a.find_parent(["p", "li", "td"]) and "btn" not in classes and "cta" not in classes:
            a.unwrap()      # link inside a sentence: keep the words, drop the link
        else:
            a.decompose()   # button / nav item: remove it entirely

    for sel in ["section#pricing", "div.sc-stats-bar"]:
        for el in soup.select(sel):
            el.decompose()

    for s in soup.find_all("script", src=True):
        if any(name in s["src"] for name in DROPPED_SCRIPTS):
            s.decompose()

    # Button rows left with nothing in them.
    for el in soup.select(".cta-actions, .sc-hero-ctas, .sc-cta-actions, .sc-cta-buttons"):
        if not el.find(["a", "button"]):
            el.decompose()

    return str(soup)


def patch_js(name: str, text: str) -> str:
    if name in BEACON_JS:
        text, n = re.subn(r"(function sendEvent\s*\([^)]*\)\s*\{)",
                          r"\1 return; /* static site: no analytics backend */", text)
        if n == 0:
            print(f"warning: no sendEvent() found in {name}", file=sys.stderr)
    if name == "landing-analytics.js":
        text = "\n".join(line for line in text.splitlines()
                         if "/auth" not in line and "#pricing" not in line) + "\n"
    return text


def sitemap(routes: dict[str, str]) -> str:
    rows = []
    for route, filename in routes.items():
        src = STATIC / filename
        lastmod = datetime.fromtimestamp(src.stat().st_mtime, timezone.utc).date().isoformat()
        rows.append(f"  <url>\n    <loc>{BASE_URL}{'' if route == '/' else route}</loc>\n"
                    f"    <lastmod>{lastmod}</lastmod>\n  </url>")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            + "\n".join(rows) + "\n</urlset>\n")


NOT_FOUND = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<meta name="robots" content="noindex"/>
<title>Page not found | Commitment Crawler</title>
<link rel="icon" href="/favicon.ico"/>
<link rel="stylesheet" href="/static/css/sc.css?v=3"/>
</head><body style="display:flex;min-height:100vh;align-items:center;justify-content:center;text-align:center;padding:24px">
<main><img src="/static/logo.png" alt="Commitment Crawler" style="height:48px"/>
<h1 style="margin-top:24px">Page not found</h1>
<p>That page doesn't exist. <a href="/">Go to the homepage</a>.</p></main>
</body></html>
"""


def check_links(out: Path) -> list[str]:
    """Return internal links/assets in the built site that point nowhere."""
    problems = []
    for page in out.rglob("*.html"):
        soup = BeautifulSoup(page.read_text(encoding="utf-8"), "html.parser")
        for tag, attr in (("a", "href"), ("link", "href"), ("img", "src"), ("script", "src")):
            for el in soup.find_all(tag, **{attr: True}):
                url = urlparse(el[attr])
                if url.scheme or url.netloc or not url.path.startswith("/"):
                    continue
                if BASE_PATH and not url.path.startswith(BASE_PATH + "/"):
                    problems.append(f"{page.relative_to(out)}: outside site: {el[attr]}")
                    continue
                p = url.path[len(BASE_PATH):].rstrip("/")
                candidates = [out / "index.html"] if p == "" else [
                    out / p.lstrip("/"), out / (p.lstrip("/") + ".html"),
                    out / p.lstrip("/") / "index.html"]
                if not any(c.is_file() for c in candidates):
                    problems.append(f"{page.relative_to(out)}: {el[attr]}")
        text = str(soup)
        if re.search(r'href="/auth|mode=signup', text):
            problems.append(f"{page.relative_to(out)}: still contains a sign-in link")
    return problems


def main() -> int:
    global OUT
    if len(sys.argv) > 2 and sys.argv[1] == "--out":
        OUT = Path(sys.argv[2]).resolve()
    routes, indexed = load_routes()
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()

    # Assets under /static (pages themselves live at the site root).
    shutil.copytree(STATIC, OUT / "static", ignore=shutil.ignore_patterns(
        "*.html", ".DS_Store", "indexnow-key.txt", "well-known-security.txt", *EXCLUDED_JS))
    for js in (OUT / "static" / "js").glob("*.js"):
        js.write_text(patch_js(js.name, js.read_text(encoding="utf-8")), encoding="utf-8")

    for route, filename in routes.items():
        src = STATIC / filename
        if not src.is_file():
            print(f"warning: {route} -> {filename} is missing, skipped", file=sys.stderr)
            continue
        dest = out_path_for(route)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(clean_page(src.read_text(encoding="utf-8")), encoding="utf-8")

    # Root-level files the app used to serve from routes.
    for name in ("favicon.ico", "apple-touch-icon.png", "llms.txt", "ads.txt", "robots.txt"):
        if (STATIC / name).is_file():
            shutil.copy2(STATIC / name, OUT / name)
    if (STATIC / "apple-touch-icon.png").is_file():
        shutil.copy2(STATIC / "apple-touch-icon.png", OUT / "apple-touch-icon-precomposed.png")
    if (STATIC / "well-known-security.txt").is_file():
        (OUT / ".well-known").mkdir()
        shutil.copy2(STATIC / "well-known-security.txt", OUT / ".well-known" / "security.txt")

    (OUT / "sitemap.xml").write_text(sitemap(indexed), encoding="utf-8")
    (OUT / "404.html").write_text(NOT_FOUND, encoding="utf-8")
    if urlparse(BASE_URL).hostname == DOMAIN:
        (OUT / "CNAME").write_text(DOMAIN + "\n", encoding="utf-8")
    if BASE_PATH:
        for page in OUT.rglob("*.html"):
            soup = BeautifulSoup(page.read_text(encoding="utf-8"), "html.parser")
            for attr in ("href", "src"):
                for tag in soup.find_all(attrs={attr: True}):
                    value = tag[attr]
                    if value.startswith("/") and not value.startswith("//"):
                        tag[attr] = BASE_PATH + value
            page.write_text(str(soup), encoding="utf-8")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")

    problems = check_links(OUT)
    pages = len(list(OUT.rglob("*.html")))
    print(f"Built {pages} pages into {OUT}")
    for p in problems:
        print("  broken:", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
