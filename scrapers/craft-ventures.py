"""Craft Ventures portfolio scraper (Webflow sitemap + per-company pages).

The /portfolio page only shows about 30 highlighted companies. Every company
still has its own server-rendered /portfolio/<slug> page, and all of them are
listed in sitemap.xml, so the scraper reads the slugs there and takes name,
website and description from each page.
"""
import re
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
from bs4 import BeautifulSoup

SITEMAP_URL = "https://www.craftventures.com/sitemap.xml"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
}
COMPANY_URL_RE = re.compile(r"<loc>\s*(https://www\.craftventures\.com/portfolio/[^<\s]+)\s*</loc>")
CONCURRENCY = 8
ATTEMPTS = 3


def _get(client: httpx.Client, url: str) -> httpx.Response:
    for attempt in range(1, ATTEMPTS + 1):
        try:
            resp = client.get(url)
            if resp.status_code != 429 and resp.status_code < 500:
                return resp
            resp.raise_for_status()
        except (httpx.TransportError, httpx.HTTPStatusError):
            if attempt == ATTEMPTS:
                raise
        time.sleep(attempt)


def _company(client: httpx.Client, page_url: str) -> dict | None:
    resp = _get(client, page_url)
    if resp.status_code in (404, 410):  # unpublished, but still in the sitemap
        return None
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    name_el = soup.select_one(".lockup-internal h1")
    name = name_el.get_text(strip=True) if name_el else ""
    if not name:
        return None
    website = next(
        (a["href"].strip() for a in soup.select(".lockup-internal a.button[href]")
         if a.get_text(strip=True) == "Visit Website"), "")
    desc_el = soup.select_one(".lockup-internal > p")
    return {
        "name": name,
        "url": website if website.startswith("http") else page_url,
        "description": (desc_el.get_text(strip=True) or None) if desc_el else None,
        "extra": None,
    }


def scrape() -> list[dict]:
    with httpx.Client(timeout=30, headers=HEADERS, follow_redirects=True) as client:
        resp = _get(client, SITEMAP_URL)
        resp.raise_for_status()
        page_urls = list(dict.fromkeys(COMPANY_URL_RE.findall(resp.text)))
        if not page_urls:
            raise RuntimeError("no /portfolio/<slug> pages found in sitemap.xml")
        with ThreadPoolExecutor(CONCURRENCY) as pool:
            companies = list(pool.map(lambda url: _company(client, url), page_urls))
    return [c for c in companies if c]
