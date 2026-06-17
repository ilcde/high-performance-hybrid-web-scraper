from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator


class ScrapeRequest(BaseModel):
    urls: list[str] = Field(..., description="URLs to scrape, one entry per URL.")
    proxies: list[str] = Field(
        default_factory=list,
        description="Optional proxy URLs, one entry per proxy.",
    )
    deep_scrape: bool = Field(
        default=False,
        description="Use Playwright rendering instead of the fast C++ cpr engine.",
    )
    intercept_mode: bool = Field(
        default=False,
        description="Use Playwright to capture XHR/fetch JSON responses.",
    )
    intercept_keyword: str = Field(
        default="",
        description="Optional API URL keyword filter. Empty captures all JSON XHR/fetch responses.",
    )
    parser_mode: bool = Field(
        default=False,
        description="Parse C++ fetched SSR HTML into a structured JSON summary.",
    )
    ssr_parse_mode: bool = Field(
        default=False,
        description="Load the page with Playwright, then parse the DOM with BeautifulSoup/lxml.",
    )
    css_selector: str = Field(
        default="",
        description="Optional CSS selector for SSR DOM parsing. Empty returns raw HTML.",
    )
    delay_ms: int = Field(
        default=1000,
        ge=0,
        description="Base per-request delay in milliseconds before +/-20% jitter.",
    )

    @field_validator("urls", mode="before")
    @classmethod
    def validate_urls(cls, urls: Any) -> list[str]:
        if not isinstance(urls, list):
            raise ValueError("URLs must be provided as a list.")

        cleaned = [str(url).strip() for url in urls if url and str(url).strip()]
        if not cleaned:
            raise ValueError("At least one non-empty URL is required.")

        invalid = [url for url in cleaned if not url.startswith(("http://", "https://"))]
        if invalid:
            raise ValueError(
                "Every URL must start with http:// or https://. "
                f"Invalid entries: {', '.join(invalid[:3])}"
            )

        return cleaned

    @field_validator("proxies", mode="before")
    @classmethod
    def validate_proxies(cls, proxies: Any) -> list[str]:
        if proxies is None:
            return []
        if not isinstance(proxies, list):
            raise ValueError("Proxies must be provided as a list.")

        cleaned = [str(proxy).strip() for proxy in proxies if proxy and str(proxy).strip()]
        invalid = [
            proxy
            for proxy in cleaned
            if not proxy.startswith(("http://", "https://", "socks5://"))
        ]
        if invalid:
            raise ValueError(
                "Proxy entries must start with http://, https://, or socks5://. "
                f"Invalid entries: {', '.join(invalid[:3])}"
            )
        return cleaned

    @field_validator("intercept_keyword", mode="before")
    @classmethod
    def validate_intercept_keyword(cls, keyword: Any) -> str:
        if keyword is None:
            return ""
        return str(keyword).strip()

    @field_validator("css_selector", mode="before")
    @classmethod
    def validate_css_selector(cls, selector: Any) -> str:
        if selector is None:
            return ""
        return str(selector).strip()


class ScrapeResult(BaseModel):
    url: str
    status_code: int = Field(..., ge=0)
    html_snippet: str
    elapsed_ms: int = Field(..., ge=0)
    thread_id: str
    worker_id: int = Field(..., ge=0)
    success: bool
    error: str = ""


class ScrapeResponse(BaseModel):
    mode: str = "cpp_swarm"
    scout_source: str | None = None
    scout_error: str | None = None
    results: list[ScrapeResult]
    meta: dict[str, Any] = Field(default_factory=dict)


class HealthResponse(BaseModel):
    status: str
    native_module_loaded: bool
    native_module_path: str
    scout_available: bool
    scout_cache_entries: int = 0
    scout_cache_ttl_seconds: int = 1800
