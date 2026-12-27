import time
from collections.abc import Callable
from typing import Any, Self
from urllib.parse import urlsplit

from upb_assistant.ingestion.fetcher import DEFAULT_USER_AGENT, FetchResult


def _load_sync_playwright() -> Callable[[], Any]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Playwright is not installed. Run `pip install -e '.[browser]'` "
            "and `playwright install chromium` to enable SPA crawling."
        ) from exc
    return sync_playwright


class BrowserFetcher:
    """Optional headless-browser fetcher for JavaScript SPA pages."""

    def __init__(
        self,
        delay_seconds: float = 1.0,
        timeout_seconds: float = 30.0,
        user_agent: str = DEFAULT_USER_AGENT,
        wait_until: str = "networkidle",
        playwright_factory: Callable[[], Any] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        clock_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.delay_seconds = delay_seconds
        self.timeout_seconds = timeout_seconds
        self.user_agent = user_agent
        self.wait_until = wait_until
        self._playwright_factory = playwright_factory
        self._sleep = sleep_fn
        self._clock = clock_fn
        self._playwright: Any = None
        self._browser: Any = None
        self._last_request_at: dict[str, float] = {}

    def _ensure_browser(self) -> Any:
        if self._browser is not None:
            return self._browser

        factory = self._playwright_factory or _load_sync_playwright()
        playwright = factory().start()
        try:
            browser = playwright.chromium.launch(headless=True)
        except Exception:
            playwright.stop()
            raise

        self._playwright = playwright
        self._browser = browser
        return browser

    def close(self) -> None:
        if self._browser is not None:
            self._browser.close()
            self._browser = None
        if self._playwright is not None:
            self._playwright.stop()
            self._playwright = None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _origin(self, url: str) -> str:
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc}"

    def _wait_if_needed(self, origin: str) -> None:
        last_time = self._last_request_at.get(origin)
        if last_time is not None:
            elapsed = self._clock() - last_time
            remaining = self.delay_seconds - elapsed
            if remaining > 0:
                self._sleep(remaining)
        self._last_request_at[origin] = self._clock()

    def fetch(self, url: str) -> FetchResult:
        browser = self._ensure_browser()
        self._wait_if_needed(self._origin(url))

        page = browser.new_page(user_agent=self.user_agent)
        try:
            response = page.goto(
                url,
                wait_until=self.wait_until,
                timeout=int(self.timeout_seconds * 1000),
            )
            if response is None:
                return FetchResult(url=url, error="No HTTP response received")

            status_code = response.status
            content_type = response.headers.get("content-type", "")
            final_url = page.url or url

            if status_code >= 400:
                return FetchResult(
                    url=final_url,
                    status_code=status_code,
                    content_type=content_type,
                    error=f"HTTP {status_code}",
                )

            html_bytes = page.content().encode("utf-8")
            return FetchResult(
                url=final_url,
                status_code=status_code,
                content_type=content_type or "text/html; charset=utf-8",
                content=html_bytes,
            )
        except Exception as exc:
            return FetchResult(url=url, error=str(exc))
        finally:
            page.close()
