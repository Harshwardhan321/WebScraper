import ipaddress
import socket
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from fastapi import HTTPException, status
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from app.models.scrape import ArticleMetadata, Blockquote, Heading, Image, Link, ListContent, ScrapeResponse, TableContent

REQUEST_TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 5
JAVASCRIPT_PAGE_TIMEOUT_MS = 15_000


def _blocked_ip(address: str) -> bool:
    parsed = ipaddress.ip_address(address)
    return any((parsed.is_private, parsed.is_loopback, parsed.is_link_local, parsed.is_multicast, parsed.is_reserved, parsed.is_unspecified))


def _resolve_public_host(hostname: str) -> None:
    lowered = hostname.rstrip(".").lower()
    if lowered == "localhost" or lowered.endswith(".localhost"):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Localhost URLs are not allowed.")
    try:
        addresses = {result[4][0] for result in socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)}
    except socket.gaierror:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The URL hostname could not be resolved.")
    if not addresses or any(_blocked_ip(address) for address in addresses):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Private or local network addresses are not allowed.")


def validate_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="URL must include a valid http or https scheme and hostname.",
        )
    if parsed.username or parsed.password or not parsed.hostname:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="URL credentials are not allowed.")
    try:
        if _blocked_ip(parsed.hostname):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Private or local network addresses are not allowed.")
    except ValueError:
        _resolve_public_host(parsed.hostname)
    else:
        return


def _read_response(response: requests.Response) -> bytes:
    content_length = response.headers.get("Content-Length")
    if content_length:
        try:
            if int(content_length) > MAX_RESPONSE_BYTES:
                raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="The response is larger than the 5 MB limit.")
        except ValueError:
            pass
    body = bytearray()
    for chunk in response.iter_content(chunk_size=64 * 1024):
        body.extend(chunk)
        if len(body) > MAX_RESPONSE_BYTES:
            raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="The response is larger than the 5 MB limit.")
    return bytes(body)


def _extract_response(html: str, url: str) -> ScrapeResponse:
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    description_tag = soup.find("meta", attrs={"name": lambda value: value and value.lower() == "description"})
    meta_description = description_tag.get("content", "").strip() if description_tag else ""
    headings = [Heading(level=int(tag.name[1]), text=tag.get_text(" ", strip=True)) for tag in soup.find_all([f"h{i}" for i in range(1, 7)]) if tag.get_text(" ", strip=True)]
    paragraphs = [tag.get_text(" ", strip=True) for tag in soup.find_all("p") if tag.get_text(" ", strip=True)]
    links = [Link(text=tag.get_text(" ", strip=True), url=urljoin(url, tag["href"])) for tag in soup.find_all("a", href=True)]
    images = [Image(url=urljoin(url, tag["src"]), alt=tag.get("alt", "").strip()) for tag in soup.find_all("img", src=True)]
    blockquotes = []
    for tag in soup.find_all("blockquote"):
        if tag.find_parent("blockquote") is not None:
            continue
        text = tag.get_text(" ", strip=True)
        if text:
            blockquotes.append(Blockquote(text=text, cite=urljoin(url, tag.get("cite")) if tag.get("cite") else ""))

    lists = []
    for tag in soup.find_all(["ol", "ul"]):
        if tag.find_parent(["ol", "ul"]) is not None:
            continue
        items = []
        for item in tag.find_all("li", recursive=False):
            nested_list = item.find(["ol", "ul"], recursive=False)
            if nested_list:
                nested_list.decompose()
            text = item.get_text(" ", strip=True)
            if text:
                items.append(text)
        if items:
            lists.append(ListContent(ordered=tag.name == "ol", items=items))

    tables = []
    for tag in soup.find_all("table"):
        if tag.find_parent("table") is not None:
            continue
        headers = []
        rows = []
        for row in tag.find_all("tr"):
            if row.find_parent("table") is not tag:
                continue
            cells = [cell.get_text(" ", strip=True) for cell in row.find_all(["th", "td"], recursive=False)]
            if not cells:
                continue
            if all(cell.name == "th" for cell in row.find_all(["th", "td"], recursive=False)):
                if not headers:
                    headers = cells
            else:
                rows.append(cells)
        if headers or rows:
            tables.append(TableContent(headers=headers, rows=rows))

    def first_meta(*selectors: tuple[str, str]) -> str:
        for attribute, value in selectors:
            tag = soup.find("meta", attrs={attribute: value})
            if tag and tag.get("content", "").strip():
                return tag["content"].strip()
        return ""

    author = first_meta(("name", "author"), ("name", "byl"), ("property", "article:author"), ("name", "dc.creator"))
    publication_date = first_meta(
        ("property", "article:published_time"),
        ("name", "date"),
        ("name", "pubdate"),
        ("itemprop", "datePublished"),
    )
    if not publication_date:
        time_tag = soup.find("time", datetime=True)
        publication_date = time_tag.get("datetime", "").strip() if time_tag else ""
    return ScrapeResponse(
        status="success",
        url=url,
        title=title,
        meta_description=meta_description,
        headings=headings,
        paragraphs=paragraphs,
        links=links,
        images=images,
        blockquotes=blockquotes,
        lists=lists,
        tables=tables,
        article_metadata=ArticleMetadata(author=author, publication_date=publication_date),
        message="Website scraped successfully.",
    )


def _scrape_rendered_url(url: str) -> ScrapeResponse:
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                context = browser.new_context(
                    java_script_enabled=True,
                    service_workers="block",
                    user_agent="WebScraper/1.0",
                )
                page = context.new_page()

                def handle_request(route) -> None:
                    request_url = route.request.url
                    if urlparse(request_url).scheme.lower() not in {"http", "https"}:
                        route.abort()
                        return
                    try:
                        validate_url(request_url)
                    except HTTPException:
                        route.abort()
                        return
                    route.continue_()

                page.route("**/*", handle_request)
                page.goto(url, wait_until="networkidle", timeout=JAVASCRIPT_PAGE_TIMEOUT_MS)
                final_url = page.url
                validate_url(final_url)
                html = page.content()
                context.close()
            finally:
                browser.close()
    except PlaywrightTimeoutError:
        raise HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail="The page timed out while rendering JavaScript.")
    except HTTPException:
        raise
    except PlaywrightError:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="The website could not be rendered in the browser.")
    return _extract_response(html, final_url)


def scrape_url(url: str, redirect_count: int = 0, render_javascript: bool = False) -> ScrapeResponse:
    validate_url(url)
    if render_javascript:
        return _scrape_rendered_url(url)
    response = None
    try:
        response = requests.get(
            url,
            headers={"User-Agent": "WebScraper/1.0"},
            timeout=REQUEST_TIMEOUT_SECONDS,
            stream=True,
            allow_redirects=False,
        )
        if 300 <= response.status_code < 400:
            if redirect_count >= MAX_REDIRECTS:
                raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="The website returned too many redirects.")
            location = response.headers.get("Location")
            if not location:
                raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="The website returned a redirect without a destination.")
            redirected_url = urljoin(url, location)
            validate_url(redirected_url)
            response.close()
            return scrape_url(redirected_url, redirect_count + 1, render_javascript=False)
        response.raise_for_status()
        body = _read_response(response)
    except HTTPException:
        raise
    except requests.Timeout:
        raise HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail="The request timed out while fetching the website.")
    except requests.HTTPError as exc:
        code = exc.response.status_code if exc.response is not None else status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"The website returned HTTP {code}.")
    except requests.RequestException:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="The website could not be fetched.")
    finally:
        if response is not None:
            response.close()

    return _extract_response(body.decode("utf-8", errors="replace"), url)
