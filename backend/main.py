from __future__ import annotations

import asyncio
import json
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from backend.models import HealthResponse, ScrapeRequest, ScrapeResponse
from backend.scout import (
    SCOUT_CACHE_TTL_SECONDS,
    deep_scrape_urls,
    get_browser_session_headers,
    get_scout_cache_stats,
    intercept_api_urls,
    is_playwright_available,
    parse_html_from_page,
)
from backend.scraper_service import (
    NATIVE_DIR,
    NativeModuleError,
    is_native_module_available,
    run_cpp_scraper,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_INDEX = PROJECT_ROOT / "frontend" / "index.html"


class SSRHtmlSummaryParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.meta: list[dict[str, str]] = []
        self.headings: list[dict[str, str]] = []
        self.links: list[dict[str, str]] = []
        self._in_title = False
        self._active_heading: str | None = None
        self._active_heading_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {name.lower(): value or "" for name, value in attrs}
        normalized_tag = tag.lower()

        if normalized_tag == "title":
            self._in_title = True
        elif normalized_tag in {"h1", "h2", "h3"}:
            self._active_heading = normalized_tag
            self._active_heading_parts = []
        elif normalized_tag == "meta":
            key = attributes.get("name") or attributes.get("property")
            content = attributes.get("content")
            if key and content:
                self.meta.append({"key": key, "content": content})
        elif normalized_tag == "a":
            href = attributes.get("href")
            if href:
                self.links.append({"href": href, "text": ""})

    def handle_endtag(self, tag: str) -> None:
        normalized_tag = tag.lower()
        if normalized_tag == "title":
            self._in_title = False
        elif self._active_heading == normalized_tag:
            text = " ".join("".join(self._active_heading_parts).split())
            if text:
                self.headings.append({"level": normalized_tag, "text": text})
            self._active_heading = None
            self._active_heading_parts = []

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
        if self._active_heading:
            self._active_heading_parts.append(data)

    def summary(self, html: str) -> dict[str, Any]:
        return {
            "title": " ".join("".join(self.title_parts).split()),
            "meta": self.meta,
            "headings": self.headings,
            "links": self.links[:100],
            "link_count": len(self.links),
            "source_length": len(html),
        }


def parse_ssr_results(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    parsed_results: list[dict[str, Any]] = []

    for result in results:
        next_result = dict(result)
        html = str(result.get("html_snippet", ""))
        if result.get("success") and html:
            parser = SSRHtmlSummaryParser()
            try:
                parser.feed(html)
                next_result["html_snippet"] = json.dumps(
                    parser.summary(html),
                    ensure_ascii=False,
                    indent=2,
                )
            except Exception as exc:
                next_result["success"] = False
                next_result["error"] = f"SSR parser failed: {exc}"
                next_result["html_snippet"] = json.dumps(
                    {"source_length": len(html), "parse_error": str(exc)},
                    ensure_ascii=False,
                    indent=2,
                )
        parsed_results.append(next_result)

    return parsed_results


async def parse_html_pages(
    urls: list[str],
    css_selector: str,
    delay_ms: int,
) -> list[dict[str, Any]]:
    semaphore = asyncio.Semaphore(4)

    async def parse_one(worker_id: int, url: str) -> dict[str, Any]:
        async with semaphore:
            result = await parse_html_from_page(url, css_selector, delay_ms)
            result["worker_id"] = worker_id
            result["thread_id"] = f"playwright-ssr-parser-{worker_id}"
            return result

    tasks = [parse_one(worker_id, url) for worker_id, url in enumerate(urls)]
    return list(await asyncio.gather(*tasks))

app = FastAPI(
    title="High-Performance Hybrid Web Scraper",
    version="0.3.0",
    description="FastAPI Scout layer with C++ HTTP Swarm and Playwright Deep Scrape mode.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    if not FRONTEND_INDEX.exists():
        raise HTTPException(status_code=404, detail="Frontend index.html was not found.")
    return FileResponse(FRONTEND_INDEX)


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    cache_stats = get_scout_cache_stats()
    return HealthResponse(
        status="ok",
        native_module_loaded=is_native_module_available(),
        native_module_path=str(NATIVE_DIR),
        scout_available=is_playwright_available(),
        scout_cache_entries=cache_stats["entries"],
        scout_cache_ttl_seconds=SCOUT_CACHE_TTL_SECONDS,
    )


@app.post("/scrape", response_model=ScrapeResponse)
async def scrape(request: ScrapeRequest) -> ScrapeResponse:
    if request.intercept_mode:
        results = await intercept_api_urls(
            request.urls,
            request.proxies,
            request.delay_ms,
            request.intercept_keyword,
        )
        return ScrapeResponse(
            mode="interceptor",
            results=results,
            meta={
                "count": len(results),
                "engine": "python-playwright-api-interceptor",
                "intercept_keyword": request.intercept_keyword,
                "proxy_count": len(request.proxies),
                "delay_ms": request.delay_ms,
            },
        )

    if request.ssr_parse_mode:
        results = await parse_html_pages(
            request.urls,
            request.css_selector,
            request.delay_ms,
        )
        return ScrapeResponse(
            mode="ssr_parse",
            results=results,
            meta={
                "count": len(results),
                "engine": "python-playwright-beautifulsoup-lxml",
                "css_selector": request.css_selector,
                "delay_ms": request.delay_ms,
            },
        )

    if request.deep_scrape:
        results = await deep_scrape_urls(
            request.urls,
            request.proxies,
            request.delay_ms,
        )
        return ScrapeResponse(
            mode="deep_scrape",
            results=results,
            meta={
                "count": len(results),
                "engine": "python-playwright-deep-swarm",
                "proxy_count": len(request.proxies),
                "delay_ms": request.delay_ms,
            },
        )

    scout_url = request.urls[0]
    scout_headers = await get_browser_session_headers(scout_url)

    try:
        payload = await run_in_threadpool(
            run_cpp_scraper,
            request.urls,
            scout_headers["cookie"],
            scout_headers["user_agent"],
            request.proxies,
            request.delay_ms,
        )
    except NativeModuleError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    if request.parser_mode:
        payload["results"] = parse_ssr_results(payload["results"])

    meta = payload.get("meta", {})
    meta["scout_url"] = scout_url
    meta["scout_source"] = scout_headers.get("source", "unknown")
    meta["scout_error"] = scout_headers.get("error", "")
    meta["scout_cookie_count"] = len(
        [part for part in scout_headers["cookie"].split(";") if part.strip()]
    )
    meta["scout_user_agent"] = scout_headers["user_agent"]
    meta["proxy_count"] = len(request.proxies)
    meta["delay_ms"] = request.delay_ms
    if request.parser_mode:
        meta["parser_mode"] = True
        meta["engine"] = "cpp17-cpr-http-swarm-ssr-parser"

    return ScrapeResponse(
        mode="parser" if request.parser_mode else "cpp_swarm",
        scout_source=scout_headers.get("source"),
        scout_error=scout_headers.get("error"),
        results=payload["results"],
        meta=meta,
    )
