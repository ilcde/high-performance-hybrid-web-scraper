from __future__ import annotations

import importlib
import json
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
NATIVE_DIR = Path(__file__).resolve().parent / "native"


class NativeModuleError(RuntimeError):
    """Raised when the compiled C++ scraper module cannot be imported or used."""


@lru_cache(maxsize=1)
def _load_native_module() -> Any:
    if str(NATIVE_DIR) not in sys.path:
        sys.path.insert(0, str(NATIVE_DIR))

    try:
        return importlib.import_module("cpp_scraper")
    except ImportError as exc:
        message = (
            "Unable to import native module 'cpp_scraper'. "
            f"Expected a compiled extension in: {NATIVE_DIR}. "
            "Run the build script from the project root before calling /scrape. "
            "After the v3 signature change, rebuild the native module before running the API."
        )
        raise NativeModuleError(message) from exc


def is_native_module_available() -> bool:
    try:
        _load_native_module()
        return True
    except NativeModuleError:
        return False


def run_cpp_scraper(
    urls: list[str],
    cookie: str,
    user_agent: str,
    proxies: list[str],
    delay_ms: int,
) -> dict[str, Any]:
    cpp_scraper = _load_native_module()

    try:
        raw_payload = cpp_scraper.scrape_urls(urls, cookie, user_agent, proxies, delay_ms)
    except Exception as exc:
        raise NativeModuleError(f"C++ scraper execution failed: {exc}") from exc

    if not isinstance(raw_payload, str):
        raise NativeModuleError(
            f"C++ scraper returned {type(raw_payload).__name__}; expected JSON string."
        )

    try:
        payload = json.loads(raw_payload)
    except json.JSONDecodeError as exc:
        raise NativeModuleError(f"C++ scraper returned invalid JSON: {exc}") from exc

    results = payload.get("results")
    if not isinstance(results, list):
        raise NativeModuleError("C++ scraper JSON must contain a 'results' list.")

    return payload
