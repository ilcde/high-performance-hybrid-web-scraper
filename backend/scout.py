from __future__ import annotations

import asyncio
import importlib.util
import json
import random
import sys
import time
from typing import Any
from urllib.parse import unquote, urlparse

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None


SCOUT_CACHE: dict[str, dict[str, Any]] = {}
ASYNC_SUBPROCESS_STATUS: tuple[bool, str] | None = None
SCOUT_CACHE_TTL_SECONDS = 1800
PLAYWRIGHT_SCOUT_WAIT_MS = 4000
DEEP_SCRAPE_CONCURRENCY = 4
DEEP_SCRAPE_TIMEOUT_MS = 45_000

FALLBACK_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0 Safari/537.36"
)
BROWSER_VIEWPORT = {"width": 1920, "height": 1080}
BROWSER_LOCALE = "en-US"
BROWSER_TIMEZONE_ID = "America/New_York"
BROWSER_COLOR_SCHEME = "light"
BROWSER_EXTRA_HTTP_HEADERS = {
    "Accept-Language": "en-US,en;q=0.9",
    "Upgrade-Insecure-Requests": "1",
}


class ScoutError(RuntimeError):
    """Kept for compatibility; Scout now degrades to fallback headers."""


def is_playwright_available() -> bool:
    return importlib.util.find_spec("playwright") is not None


def get_domain_from_url(url: str) -> str:
    parsed = urlparse(url)
    return (parsed.hostname or parsed.netloc or "").lower()


def get_cached_headers(domain: str) -> dict[str, str] | None:
    if not domain:
        return None

    entry = SCOUT_CACHE.get(domain)
    if not entry:
        return None

    if float(entry.get("expires_at", 0)) <= time.time():
        SCOUT_CACHE.pop(domain, None)
        return None

    return {
        "cookie": str(entry.get("cookie", "")),
        "user_agent": str(entry.get("user_agent", FALLBACK_USER_AGENT)),
        "source": "cache",
    }


def set_cached_headers(domain: str, cookie: str, user_agent: str) -> None:
    if not domain:
        return

    now = time.time()
    SCOUT_CACHE[domain] = {
        "cookie": cookie,
        "user_agent": user_agent or FALLBACK_USER_AGENT,
        "created_at": now,
        "expires_at": now + SCOUT_CACHE_TTL_SECONDS,
    }


def get_scout_cache_stats() -> dict[str, int]:
    now = time.time()
    expired = [domain for domain, entry in SCOUT_CACHE.items() if float(entry.get("expires_at", 0)) <= now]
    for domain in expired:
        SCOUT_CACHE.pop(domain, None)
    return {
        "entries": len(SCOUT_CACHE),
        "ttl_seconds": SCOUT_CACHE_TTL_SECONDS,
    }


def compute_jitter_delay_seconds(delay_ms: int) -> float:
    if delay_ms <= 0:
        return 0.0
    low_ms = delay_ms * 0.8
    high_ms = delay_ms * 1.2
    return random.uniform(low_ms, high_ms) / 1000.0


def _cookies_to_header(cookies: list[dict[str, Any]]) -> str:
    pairs: list[str] = []
    for cookie in cookies:
        name = str(cookie.get("name", "")).strip()
        value = str(cookie.get("value", ""))
        if name:
            pairs.append(f"{name}={value}")
    return "; ".join(pairs)


def _fallback_headers(error: str | None = None) -> dict[str, str]:
    headers = {
        "cookie": "",
        "user_agent": FALLBACK_USER_AGENT,
        "source": "fallback",
    }
    if error:
        headers["error"] = error
    return headers


def _browser_launch_args() -> list[str]:
    return [
        "--disable-blink-features=AutomationControlled",
        "--disable-dev-shm-usage",
        "--no-sandbox",
    ]


def _context_options() -> dict[str, Any]:
    return {
        "user_agent": FALLBACK_USER_AGENT,
        "viewport": BROWSER_VIEWPORT,
        "locale": BROWSER_LOCALE,
        "timezone_id": BROWSER_TIMEZONE_ID,
        "color_scheme": BROWSER_COLOR_SCHEME,
        "device_scale_factor": 1,
        "has_touch": False,
        "is_mobile": False,
        "java_script_enabled": True,
    }


def _playwright_proxy(proxy: str) -> dict[str, str]:
    parsed = urlparse(proxy)
    if not parsed.scheme or not parsed.hostname:
        return {"server": proxy}

    server = f"{parsed.scheme}://{parsed.hostname}"
    if parsed.port:
        server += f":{parsed.port}"

    proxy_config = {"server": server}
    if parsed.username:
        proxy_config["username"] = unquote(parsed.username)
    if parsed.password:
        proxy_config["password"] = unquote(parsed.password)
    return proxy_config


async def _new_browser_context(browser: Any, proxy: str = "") -> Any:
    context_options = _context_options()
    if proxy:
        context_options["proxy"] = _playwright_proxy(proxy)

    context = await browser.new_context(**context_options)
    await context.set_extra_http_headers(BROWSER_EXTRA_HTTP_HEADERS)
    return context


async def _close_safely(resource: Any) -> None:
    if resource is None:
        return
    try:
        await resource.close()
    except Exception:
        pass


async def _async_subprocess_available() -> tuple[bool, str]:
    global ASYNC_SUBPROCESS_STATUS

    if ASYNC_SUBPROCESS_STATUS is not None:
        return ASYNC_SUBPROCESS_STATUS

    try:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            "pass",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await process.communicate()
        ASYNC_SUBPROCESS_STATUS = (True, "")
    except Exception as exc:
        ASYNC_SUBPROCESS_STATUS = (False, str(exc))

    return ASYNC_SUBPROCESS_STATUS


async def get_browser_session_headers(scout_url: str) -> dict[str, str]:
    if not scout_url.startswith(("http://", "https://")):
        return _fallback_headers("Scout URL must start with http:// or https://.")

    domain = get_domain_from_url(scout_url)
    cached_headers = get_cached_headers(domain)
    if cached_headers:
        return cached_headers

    subprocess_ok, subprocess_error = await _async_subprocess_available()
    if not subprocess_ok:
        message = f"Playwright Scout cannot launch browser driver in this environment: {subprocess_error}"
        print(f"Scout fallback for {scout_url}: {message}")
        return _fallback_headers(message)

    try:
        from playwright.async_api import TimeoutError as PlaywrightTimeoutError
        from playwright.async_api import async_playwright
    except ImportError as exc:
        message = (
            "Playwright is not installed. Run the build script so requirements and Chromium are installed."
        )
        print(f"Scout fallback for {scout_url}: {message}")
        return _fallback_headers(f"{message} ({exc})")

    playwright = None
    page = None
    context = None
    browser = None

    try:
        playwright = await async_playwright().start()
        browser = await playwright.chromium.launch(headless=True, args=_browser_launch_args())
        context = await _new_browser_context(browser)
        page = await context.new_page()

        await page.goto(scout_url, wait_until="domcontentloaded", timeout=45_000)
        await page.wait_for_timeout(PLAYWRIGHT_SCOUT_WAIT_MS)

        try:
            await page.wait_for_load_state("networkidle", timeout=5_000)
        except PlaywrightTimeoutError:
            pass

        user_agent = await page.evaluate("() => navigator.userAgent")
        cookies = await context.cookies()
        cookie_header = _cookies_to_header(cookies)
        effective_user_agent = user_agent or FALLBACK_USER_AGENT

        set_cached_headers(domain, cookie_header, effective_user_agent)
        return {
            "cookie": cookie_header,
            "user_agent": effective_user_agent,
            "source": "playwright",
        }
    except Exception as exc:
        message = f"Browser Scout failed for {scout_url}: {exc}"
        print(f"Scout fallback for {scout_url}: {exc}")
        return _fallback_headers(message)
    finally:
        await _close_safely(page)
        await _close_safely(context)
        await _close_safely(browser)
        if playwright is not None:
            try:
                await playwright.stop()
            except Exception:
                pass


def _deep_error_result(url: str, worker_id: int, elapsed_ms: int, error: str) -> dict[str, Any]:
    return {
        "url": url,
        "status_code": 0,
        "html_snippet": "",
        "elapsed_ms": max(0, elapsed_ms),
        "thread_id": f"playwright-{worker_id}",
        "worker_id": worker_id,
        "success": False,
        "error": error,
    }


def _standard_playwright_result(
    url: str,
    status_code: int,
    html_snippet: str,
    elapsed_ms: int,
    worker_id: int,
    success: bool,
    error: str = "",
    thread_prefix: str = "playwright",
) -> dict[str, Any]:
    return {
        "url": url,
        "status_code": max(0, int(status_code)),
        "html_snippet": html_snippet,
        "elapsed_ms": max(0, elapsed_ms),
        "thread_id": f"{thread_prefix}-{worker_id}",
        "worker_id": worker_id,
        "success": success,
        "error": error,
    }


async def parse_html_from_page(url: str, css_selector: str, delay_ms: int) -> dict[str, Any]:
    started = time.perf_counter()
    page = None
    context = None
    browser = None
    playwright = None

    if BeautifulSoup is None:
        return _standard_playwright_result(
            url=url,
            status_code=0,
            html_snippet="",
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            worker_id=0,
            success=False,
            error="BeautifulSoup4 is not installed. Run the build script to install beautifulsoup4 and lxml.",
            thread_prefix="playwright-ssr-parser",
        )

    if not url.startswith(("http://", "https://")):
        return _standard_playwright_result(
            url=url,
            status_code=0,
            html_snippet="",
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            worker_id=0,
            success=False,
            error="URL must start with http:// or https://.",
            thread_prefix="playwright-ssr-parser",
        )

    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        return _standard_playwright_result(
            url=url,
            status_code=0,
            html_snippet="",
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            worker_id=0,
            success=False,
            error=f"Playwright is not installed. Run the build script first. ({exc})",
            thread_prefix="playwright-ssr-parser",
        )

    subprocess_ok, subprocess_error = await _async_subprocess_available()
    if not subprocess_ok:
        return _standard_playwright_result(
            url=url,
            status_code=0,
            html_snippet="",
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            worker_id=0,
            success=False,
            error=f"Playwright SSR parser cannot launch browser driver in this environment: {subprocess_error}",
            thread_prefix="playwright-ssr-parser",
        )

    try:
        jitter_seconds = compute_jitter_delay_seconds(delay_ms)
        if jitter_seconds > 0:
            await asyncio.sleep(jitter_seconds)

        playwright = await async_playwright().start()
        browser = await playwright.chromium.launch(headless=True, args=_browser_launch_args())
        context = await _new_browser_context(browser)
        page = await context.new_page()

        response = await page.goto(url, wait_until="domcontentloaded", timeout=DEEP_SCRAPE_TIMEOUT_MS)
        html_content = await page.content()
        status_code = response.status if response else 0
        selector = css_selector.strip()

        if selector:
            soup = BeautifulSoup(html_content, "lxml")
            elements = soup.select(selector)
            extracted_items: list[dict[str, Any]] = []

            for index, element in enumerate(elements):
                item: dict[str, Any] = {
                    "index": index,
                    "text": element.get_text(" ", strip=True),
                }
                try:
                    href = element.get("href")
                except Exception:
                    href = None

                if href:
                    item["href"] = href

                extracted_items.append(item)

            html_snippet = json.dumps(extracted_items, ensure_ascii=False, indent=2)
        else:
            html_snippet = html_content

        elapsed_ms = int((time.perf_counter() - started) * 1000)
        success = 200 <= int(status_code) < 400 and bool(html_content)
        error = "" if success else f"HTTP status {status_code}" if status_code else "No HTTP response received."

        return _standard_playwright_result(
            url=url,
            status_code=int(status_code),
            html_snippet=html_snippet,
            elapsed_ms=elapsed_ms,
            worker_id=0,
            success=success,
            error=error,
            thread_prefix="playwright-ssr-parser",
        )
    except Exception as exc:
        return _standard_playwright_result(
            url=url,
            status_code=0,
            html_snippet="",
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            worker_id=0,
            success=False,
            error=f"Playwright SSR parser failed: {exc}",
            thread_prefix="playwright-ssr-parser",
        )
    finally:
        await _close_safely(page)
        await _close_safely(context)
        await _close_safely(browser)
        if playwright is not None:
            try:
                await playwright.stop()
            except Exception:
                pass


async def _deep_scrape_one(
    playwright: Any,
    url: str,
    proxies: list[str],
    delay_ms: int,
    worker_id: int,
    semaphore: asyncio.Semaphore,
) -> dict[str, Any]:
    async with semaphore:
        started = time.perf_counter()
        page = None
        context = None
        browser = None
        proxy = proxies[worker_id % len(proxies)] if proxies else ""

        try:
            jitter_seconds = compute_jitter_delay_seconds(delay_ms)
            if jitter_seconds > 0:
                await asyncio.sleep(jitter_seconds)

            browser = await playwright.chromium.launch(headless=True, args=_browser_launch_args())
            context = await _new_browser_context(browser, proxy)
            page = await context.new_page()

            response = await page.goto(url, wait_until="domcontentloaded", timeout=DEEP_SCRAPE_TIMEOUT_MS)
            try:
                await page.wait_for_load_state("networkidle", timeout=7_500)
            except Exception:
                pass

            await page.wait_for_timeout(750)
            html = await page.content()
            status_code = response.status if response else 0
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            success = 200 <= status_code < 400 and bool(html)

            error = ""
            if not success:
                error = f"HTTP status {status_code}" if status_code else "No HTTP response received."
                if proxy:
                    error += f" Proxy used: {proxy}"

            return {
                "url": url,
                "status_code": int(status_code),
                "html_snippet": html,
                "elapsed_ms": elapsed_ms,
                "thread_id": f"playwright-{worker_id}",
                "worker_id": worker_id,
                "success": success,
                "error": error,
            }
        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            message = str(exc)
            if proxy:
                message = f"{message} Proxy used: {proxy}"
            return _deep_error_result(url, worker_id, elapsed_ms, message)
        finally:
            await _close_safely(page)
            await _close_safely(context)
            await _close_safely(browser)


async def deep_scrape_urls(urls: list[str], proxies: list[str], delay_ms: int) -> list[dict[str, Any]]:
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        message = (
            "Playwright is not installed. Run the build script so requirements and Chromium are installed."
        )
        return [
            _deep_error_result(url, worker_id, 0, f"{message} ({exc})")
            for worker_id, url in enumerate(urls)
        ]

    cleaned_proxies = [proxy.strip() for proxy in proxies if proxy and proxy.strip()]
    semaphore = asyncio.Semaphore(DEEP_SCRAPE_CONCURRENCY)

    subprocess_ok, subprocess_error = await _async_subprocess_available()
    if not subprocess_ok:
        message = f"Playwright Deep Scrape cannot launch browser driver in this environment: {subprocess_error}"
        return [
            _deep_error_result(url, worker_id, 0, message)
            for worker_id, url in enumerate(urls)
        ]

    playwright = None
    try:
        playwright = await async_playwright().start()
        tasks = [
            _deep_scrape_one(playwright, url, cleaned_proxies, delay_ms, worker_id, semaphore)
            for worker_id, url in enumerate(urls)
        ]
        return list(await asyncio.gather(*tasks))
    except Exception as exc:
        message = f"Deep scrape failed before workers completed: {exc}"
        return [
            _deep_error_result(url, worker_id, 0, message)
            for worker_id, url in enumerate(urls)
        ]
    finally:
        if playwright is not None:
            try:
                await playwright.stop()
            except Exception:
                pass


async def intercept_api(
    playwright: Any,
    url: str,
    proxies: list[str],
    delay_ms: int,
    target_keyword: str | None,
    worker_id: int,
    semaphore: asyncio.Semaphore,
) -> dict[str, Any]:
    async with semaphore:
        started = time.perf_counter()
        page = None
        context = None
        browser = None
        proxy = proxies[worker_id % len(proxies)] if proxies else ""
        captured_jsons: list[dict[str, Any]] = []
        response_tasks: list[asyncio.Task] = []
        keyword = (target_keyword or "").strip()
        ignored_resource_types = {"image", "media", "font", "stylesheet", "script"}

        try:
            jitter_seconds = compute_jitter_delay_seconds(delay_ms)
            if jitter_seconds > 0:
                await asyncio.sleep(jitter_seconds)

            browser = await playwright.chromium.launch(headless=True, args=_browser_launch_args())
            context = await _new_browser_context(browser, proxy)
            page = await context.new_page()

            async def handle_response(response: Any) -> None:
                try:
                    request = response.request
                    resource_type = request.resource_type
                    if resource_type in ignored_resource_types:
                        return

                    if request.method.upper() == "OPTIONS":
                        return

                    if resource_type not in ["xhr", "fetch"]:
                        return

                    if keyword and keyword not in response.url:
                        return

                    json_data = await response.json()
                    captured_jsons.append(
                        {
                            "url": response.url,
                            "method": request.method,
                            "data": json_data,
                        }
                    )
                except Exception:
                    pass

            def schedule_response_handler(response: Any) -> None:
                response_tasks.append(asyncio.create_task(handle_response(response)))

            page.on("response", schedule_response_handler)

            response = await page.goto(url, wait_until="domcontentloaded", timeout=DEEP_SCRAPE_TIMEOUT_MS)
            try:
                await page.mouse.wheel(0, 1000)
            except Exception:
                pass

            await asyncio.sleep(2.5)

            while True:
                pending_tasks = [task for task in response_tasks if not task.done()]
                if not pending_tasks:
                    break
                await asyncio.gather(*pending_tasks, return_exceptions=True)

            status_code = response.status if response else 0
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            success = 200 <= status_code < 400
            error = ""
            if not success:
                error = f"HTTP status {status_code}" if status_code else "No HTTP response received."
                if proxy:
                    error += f" Proxy used: {proxy}"

            return {
                "url": url,
                "status_code": int(status_code),
                "html_snippet": json.dumps(captured_jsons, ensure_ascii=False, indent=2),
                "elapsed_ms": elapsed_ms,
                "thread_id": f"playwright-interceptor-{worker_id}",
                "worker_id": worker_id,
                "success": success,
                "error": error,
            }
        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            message = str(exc)
            if proxy:
                message = f"{message} Proxy used: {proxy}"
            return _deep_error_result(url, worker_id, elapsed_ms, message)
        finally:
            for task in response_tasks:
                if not task.done():
                    task.cancel()
            await _close_safely(page)
            await _close_safely(context)
            await _close_safely(browser)


async def intercept_api_urls(
    urls: list[str],
    proxies: list[str],
    delay_ms: int,
    keyword: str,
) -> list[dict[str, Any]]:
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        message = (
            "Playwright is not installed. Run the build script so requirements and Chromium are installed."
        )
        return [
            _deep_error_result(url, worker_id, 0, f"{message} ({exc})")
            for worker_id, url in enumerate(urls)
        ]

    cleaned_keyword = keyword.strip()
    cleaned_proxies = [proxy.strip() for proxy in proxies if proxy and proxy.strip()]
    semaphore = asyncio.Semaphore(DEEP_SCRAPE_CONCURRENCY)

    subprocess_ok, subprocess_error = await _async_subprocess_available()
    if not subprocess_ok:
        message = f"Playwright Interceptor cannot launch browser driver in this environment: {subprocess_error}"
        return [
            _deep_error_result(url, worker_id, 0, message)
            for worker_id, url in enumerate(urls)
        ]

    playwright = None
    try:
        playwright = await async_playwright().start()
        tasks = [
            intercept_api(
                playwright,
                url,
                cleaned_proxies,
                delay_ms,
                cleaned_keyword,
                worker_id,
                semaphore,
            )
            for worker_id, url in enumerate(urls)
        ]
        return list(await asyncio.gather(*tasks))
    except Exception as exc:
        message = f"API interception failed before workers completed: {exc}"
        return [
            _deep_error_result(url, worker_id, 0, message)
            for worker_id, url in enumerate(urls)
        ]
    finally:
        if playwright is not None:
            try:
                await playwright.stop()
            except Exception:
                pass
