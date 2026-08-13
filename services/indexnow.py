"""
services/indexnow.py — lightweight IndexNow submission helper.

Uses Bing's IndexNow endpoint. Per IndexNow protocol, participating search
engines share submitted URLs, so one successful submission fans out beyond
Bing when the host is verified by the key file.
"""
from __future__ import annotations

import httpx

from config import settings

INDEXNOW_ENDPOINT = "https://www.bing.com/indexnow"


def is_enabled() -> bool:
    return bool(settings.indexnow_key)


def key_location() -> str:
    key = settings.indexnow_key.strip()
    if not key:
        return ""
    return f"https://www.commitmentcrawler.com/{key}.txt"


async def submit_urls(urls: list[str]) -> bool:
    """
    Submit a batch of canonical URLs via IndexNow.

    Returns True only when Bing accepts the request with a 2xx response.
    """
    if not is_enabled() or not urls:
        return False

    canonical_urls = sorted({u.strip() for u in urls if u and u.startswith("https://www.commitmentcrawler.com/")})
    if not canonical_urls:
        return False

    payload = {
        "host": "www.commitmentcrawler.com",
        "key": settings.indexnow_key.strip(),
        "keyLocation": key_location(),
        "urlList": canonical_urls,
    }

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(INDEXNOW_ENDPOINT, json=payload)
        if 200 <= resp.status_code < 300:
            print(f"[indexnow] submitted {len(canonical_urls)} urls")
            return True
        print(f"[indexnow] submit failed status={resp.status_code} body={resp.text[:300]}")
    except Exception as exc:
        print(f"[indexnow] submit exception: {exc}")
    return False
