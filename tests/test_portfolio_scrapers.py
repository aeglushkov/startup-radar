import functools
import importlib.util
import json
import pathlib
from unittest.mock import patch

import httpx
import pytest

SCRAPERS = pathlib.Path(__file__).parents[1] / "scrapers"


def run(slug: str, handler) -> list[dict]:
    """Run a scraper with every HTTP request answered by `handler`."""
    spec = importlib.util.spec_from_file_location(slug, SCRAPERS / f"{slug}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    transport = httpx.MockTransport(handler)
    with (patch.object(httpx, "Client", functools.partial(httpx.Client, transport=transport)),
          patch.object(httpx, "AsyncClient", functools.partial(httpx.AsyncClient, transport=transport))):
        return mod.scrape()


def rsc_page(payload: str) -> str:
    """A Next.js page whose RSC payload is split across two push chunks."""
    middle = len(payload) // 2
    return "".join(f"<script>self.__next_f.push([1,{json.dumps(part)}])</script>"
                   for part in (payload[:middle], payload[middle:]))


def test_initialized_reads_companies_from_rsc_payload():
    records = [
        {"name": "Acme", "description": 'Says "hi"', "websiteUrl": "https://acme.com",
         "isUnicorn": True, "tags": ["AI"]},
        {"name": "No Site", "description": "", "websiteUrl": "", "isUnicorn": False, "tags": []},
    ]
    html = rsc_page('1a:["$","$L1",null,{"companies":' + json.dumps(records) + "}]")
    assert run("initialized", lambda req: httpx.Response(200, text=html)) == [
        {"name": "Acme", "url": "https://acme.com", "description": 'Says "hi"',
         "extra": {"tags": ["AI"], "is_unicorn": True}},
    ]


def test_initialized_fails_loudly_without_companies():
    with pytest.raises(RuntimeError, match="companies array"):
        run("initialized", lambda req: httpx.Response(200, text="<html></html>"))


def craft_page(name: str, website: str) -> str:
    return (f'<div class="lockup-internal"><h1>{name}</h1><p>About {name}</p>'
            f'<a class="button" href="{website}"><div>Visit Website</div></a>'
            '<a class="button" href="https://news.com"><div>Read More</div></a></div>')


def test_craft_reads_every_company_page_from_sitemap():
    base = "https://www.craftventures.com"
    pages = {
        "/sitemap.xml": "".join(f"<url><loc>{base}{path}</loc></url>" for path in (
            "/portfolio", "/portfolio/acme", "/portfolio/beta", "/portfolio/gone", "/team/ann")),
        "/portfolio/acme": craft_page("Acme", "https://acme.com"),
        "/portfolio/beta": craft_page("Beta", "#"),
    }

    def handler(req):
        page = pages.get(req.url.path)
        return httpx.Response(200, text=page) if page else httpx.Response(404)

    assert run("craft-ventures", handler) == [
        {"name": "Acme", "url": "https://acme.com", "description": "About Acme", "extra": None},
        # no website: falls back to the Craft profile page
        {"name": "Beta", "url": f"{base}/portfolio/beta", "description": "About Beta", "extra": None},
    ]


def p9_page(page: int, *companies: tuple[str, str]) -> str:
    cards = "".join(
        f'<div class="cms_ci is-companies"><a class="company_card-inline" href="{url}">'
        f'<div sort="name">{name}</div></a><p tooltip="paragraph">About {name}</p></div>'
        for name, url in companies)
    return (f'{cards}<div class="w-page-count">{page} / 2</div>'
            '<a class="w-pagination-next" href="?abc123_page=2">Load More</a>')


def test_point_nine_paginates_all_companies_and_skips_stealth():
    def handler(req):
        assert req.url.path == "/all-companies"
        if req.url.params.get("abc123_page") == "2":
            return httpx.Response(200, text=p9_page(2, ("Beta", "https://beta.com")))
        return httpx.Response(200, text=p9_page(1, ("Acme", "https://acme.com"), ("Stealth", "#")))

    assert [(c["name"], c["url"]) for c in run("point-nine", handler)] == [
        ("Acme", "https://acme.com"), ("Beta", "https://beta.com")]


@pytest.mark.parametrize("graphql, expected_url", [
    (httpx.Response(200, json={"data": {"entries": {"last_page": 1, "data": [
        {"slug": "acme", "external_url": "https://acme.com"}]}}}), "https://acme.com"),
    (httpx.Response(403, text="Just a moment..."), "https://www.nea.com/portfolio/acme"),
    (httpx.Response(200, text="Just a moment..."), "https://www.nea.com/portfolio/acme"),
    (httpx.Response(200, json={"errors": [{"message": "unknown field"}]}),
     "https://www.nea.com/portfolio/acme"),
], ids=["ok", "blocked", "not-json", "schema-error"])
def test_nea_websites_are_best_effort(graphql, expected_url):
    html = rsc_page('5:{"allCompanies":' + json.dumps(
        [{"title": "Acme", "url": "/portfolio/acme", "short_description": "About Acme"}]) + "}")

    def handler(req):
        return graphql if req.url.host == "statamic.nea.com" else httpx.Response(200, text=html)

    [company] = run("nea", handler)
    assert (company["name"], company["url"]) == ("Acme", expected_url)
