from pathlib import Path
from unittest.mock import Mock

import pytest
import requests
from fastapi import HTTPException

from app.api.routes import scrape
from app.models.scrape import ScrapeRequest
from app.services import scraper


FIXTURES = Path(__file__).parent / "fixtures"


class FakeResponse:
    def __init__(self, status_code=200, headers=None, chunks=(b"<html><title>ok</title></html>",), error=None):
        self.status_code = status_code
        self.headers = headers or {}
        self.chunks = chunks
        self.error = error
        self.closed = False

    def iter_content(self, chunk_size=0):
        return iter(self.chunks)

    def raise_for_status(self):
        if self.error:
            raise self.error

    def close(self):
        self.closed = True


def test_static_extraction_preserves_existing_and_new_fields():
    result = scraper._extract_response((FIXTURES / "rich_page.html").read_text(), "https://example.com/base")

    assert result.title == "Fixture & Test"
    assert result.meta_description == "A local extraction fixture."
    assert result.headings[0].text == "Fixture heading"
    assert result.paragraphs == ["First paragraph."]
    assert result.links[0].url == "https://example.com/next"
    assert result.images[0].url == "https://example.com/image.png"
    assert result.blockquotes[0].text == "A quoted fixture."
    assert result.blockquotes[0].cite == "https://example.com/source"
    assert [item.items for item in result.lists] == [["One", "Two"], ["Step one", "Step two"]]
    assert result.tables[0].headers == ["Name", "Value"]
    assert result.tables[0].rows == [["A", "1"], ["B", "2"]]
    assert result.article_metadata.author == "Ada Lovelace"
    assert result.article_metadata.publication_date == "1843-07-01"


def test_empty_content_uses_empty_structures():
    result = scraper._extract_response((FIXTURES / "empty_page.html").read_text(), "https://example.com")

    assert result.blockquotes == []
    assert result.lists == []
    assert result.tables == []
    assert result.article_metadata.author == ""
    assert result.article_metadata.publication_date == ""


class FakeRoute:
    def __init__(self, url):
        self.request = Mock(url=url, is_navigation_request=lambda: True)
        self.action = None

    def abort(self):
        self.action = "abort"

    def continue_(self):
        self.action = "continue"


class FakePage:
    def __init__(self, html):
        self.html = html
        self.url = "https://example.com/rendered"
        self.handler = None

    def route(self, pattern, handler):
        self.handler = handler

    def goto(self, url, wait_until, timeout):
        initial = FakeRoute(url)
        self.handler(initial)
        assert initial.action == "continue"
        private = FakeRoute("http://127.0.0.1/secret")
        self.handler(private)
        assert private.action == "abort"

    def content(self):
        return self.html


class FakeContext:
    def __init__(self, html):
        self.page = FakePage(html)
        self.closed = False

    def new_page(self):
        return self.page

    def close(self):
        self.closed = True


class FakeBrowser:
    def __init__(self, html):
        self.context = FakeContext(html)
        self.closed = False

    def new_context(self, **kwargs):
        assert kwargs["java_script_enabled"] is True
        assert kwargs["service_workers"] == "block"
        return self.context

    def close(self):
        self.closed = True


class FakePlaywright:
    def __init__(self, browser):
        self.chromium = Mock(launch=Mock(return_value=browser))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_rendered_scraping_uses_browser_and_cleans_up(monkeypatch):
    browser = FakeBrowser((FIXTURES / "rich_page.html").read_text())
    monkeypatch.setattr(scraper, "sync_playwright", lambda: FakePlaywright(browser))
    def mocked_validate(url):
        if "127.0.0.1" in url:
            raise HTTPException(status_code=422, detail="private")
    monkeypatch.setattr(scraper, "validate_url", mocked_validate)

    result = scraper._scrape_rendered_url("https://fixture.test")

    assert result.title == "Fixture & Test"
    assert result.tables[0].rows == [["A", "1"], ["B", "2"]]
    assert browser.context.closed is True
    assert browser.closed is True


@pytest.mark.parametrize(
    "url",
    ["ftp://example.com", "http://localhost/", "http://127.0.0.1/", "http://169.254.169.254/", "https://example.invalid/"],
)
def test_url_validation_blocks_unsafe_destinations(url):
    with pytest.raises(HTTPException) as exc_info:
        scraper.validate_url(url)
    assert exc_info.value.status_code == 422


def test_redirect_destination_is_revalidated(monkeypatch):
    monkeypatch.setattr(scraper.requests, "get", lambda *args, **kwargs: FakeResponse(302, {"Location": "http://127.0.0.1/"}))
    def mocked_validate(url):
        if "127.0.0.1" in url:
            raise HTTPException(status_code=422, detail="private")
    monkeypatch.setattr(scraper, "validate_url", mocked_validate)

    with pytest.raises(HTTPException) as exc_info:
        scraper.scrape_url("https://example.com")
    assert exc_info.value.status_code == 422


@pytest.mark.parametrize(
    "side_effect, expected_status",
    [(requests.Timeout(), 504), (requests.ConnectionError(), 502)],
)
def test_network_errors_are_mapped(monkeypatch, side_effect, expected_status):
    monkeypatch.setattr(scraper.requests, "get", Mock(side_effect=side_effect))
    monkeypatch.setattr(scraper, "validate_url", lambda url: None)

    with pytest.raises(HTTPException) as exc_info:
        scraper.scrape_url("https://example.com")
    assert exc_info.value.status_code == expected_status


def test_http_error_and_oversized_response_are_mapped(monkeypatch):
    http_error = requests.HTTPError(response=Mock(status_code=503))
    monkeypatch.setattr(scraper, "validate_url", lambda url: None)
    monkeypatch.setattr(scraper.requests, "get", lambda *args, **kwargs: FakeResponse(503, error=http_error))
    with pytest.raises(HTTPException) as exc_info:
        scraper.scrape_url("https://example.com")
    assert exc_info.value.status_code == 502

    monkeypatch.setattr(scraper.requests, "get", lambda *args, **kwargs: FakeResponse(headers={"Content-Length": str(scraper.MAX_RESPONSE_BYTES + 1)}))
    with pytest.raises(HTTPException) as exc_info:
        scraper.scrape_url("https://example.com")
    assert exc_info.value.status_code == 413


def test_api_route_returns_structured_response(monkeypatch):
    expected = scraper._extract_response("<html><title>API fixture</title><p>content</p></html>", "https://example.com")
    monkeypatch.setattr("app.api.routes.scrape_url", lambda url, render_javascript=False: expected)
    monkeypatch.setattr("app.api.routes.validate_url", lambda url: None)

    response = scrape(ScrapeRequest(url="https://example.com", render_javascript=False))

    assert response.status == "success"
    assert response.title == "API fixture"
    assert response.blockquotes == []
    assert response.article_metadata.author == ""
