"""Initialized Capital portfolio scraper.

The /portfolio page is Next.js (App Router); its React Server Components
payload (`self.__next_f.push` chunks) embeds the full portfolio as one
`companies` array (name, description, websiteUrl, isUnicorn, tags), so a single
request yields every company without pagination.
"""
import json
import re

import httpx

URL = "https://initialized.com/portfolio"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
}
RSC_CHUNK_RE = re.compile(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)')
COMPANIES_RE = re.compile(r'"companies":\s*(?=\[)')


def _companies(html: str) -> list[dict]:
    payload = "".join(json.loads(f'"{chunk}"') for chunk in RSC_CHUNK_RE.findall(html))
    match = COMPANIES_RE.search(payload)
    if not match:
        raise RuntimeError("companies array not found in /portfolio RSC payload")
    records, _ = json.JSONDecoder().raw_decode(payload, match.end())
    return records


def scrape() -> list[dict]:
    with httpx.Client(timeout=30, headers=HEADERS, follow_redirects=True) as client:
        resp = client.get(URL)
        resp.raise_for_status()

    companies = []
    for record in _companies(resp.text):
        name = (record.get("name") or "").strip()
        url = (record.get("websiteUrl") or "").strip()
        if not name or not url:
            continue
        tags = record.get("tags") or []
        companies.append({
            "name": name,
            "url": url,
            "description": (record.get("description") or "").strip() or None,
            "extra": {"tags": tags, "is_unicorn": record.get("isUnicorn")} if tags else None,
        })
    return companies
