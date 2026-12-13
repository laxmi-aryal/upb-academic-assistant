import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Self
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

DEFAULT_USER_AGENT = "UPB-Academic-Assistant/0.1 (student-project)"


@dataclass
class FetchResult:
    url: str
    status_code: int | None = None
    content_type: str = ""
    content: bytes = b""
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.status_code == 200


class PoliteFetcher:
    """Fetches web pages politely: checks robots.txt, enforces delays, and handles errors."""

    def __init__(
        self,
        delay_seconds: float = 1.0,
        timeout_seconds: float = 10.0,
        user_agent: str = DEFAULT_USER_AGENT,
        client: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        clock_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.delay_seconds = delay_seconds
        self.user_agent = user_agent
        self._sleep = sleep_fn
        self._clock = clock_fn
        self._owns_client = client is None
        self._client = client or httpx.Client(
            timeout=timeout_seconds,
            follow_redirects=True,
            headers={"User-Agent": user_agent},
        )
        self._robots_cache: dict[str, RobotFileParser | None] = {}
        self._last_request_at: dict[str, float] = {}

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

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

    def _get_robots_parser(self, origin: str) -> RobotFileParser | None:
        if origin in self._robots_cache:
            return self._robots_cache[origin]

        robots_url = f"{origin}/robots.txt"
        parser: RobotFileParser | None = None
        try:
            self._wait_if_needed(origin)
            response = self._client.get(robots_url)
            content_type = response.headers.get("content-type", "").lower()
            # Ignore SPA HTML fallbacks (e.g. unipb.pt returning index.html for /robots.txt).
            if response.status_code == 200 and "text/plain" in content_type:
                parser = RobotFileParser()
                parser.parse(response.text.splitlines())
        except httpx.HTTPError:
            parser = None

        self._robots_cache[origin] = parser
        return parser

    def is_allowed_by_robots(self, url: str) -> bool:
        parser = self._get_robots_parser(self._origin(url))
        if parser is None:
            return True
        return parser.can_fetch(self.user_agent, url)

    def fetch(self, url: str) -> FetchResult:
        if not self.is_allowed_by_robots(url):
            return FetchResult(url=url, error="Blocked by robots.txt")

        origin = self._origin(url)
        try:
            self._wait_if_needed(origin)
            response = self._client.get(url)
        except httpx.HTTPError as exc:
            return FetchResult(url=url, error=str(exc))

        content_type = response.headers.get("content-type", "")
        if response.status_code >= 400:
            return FetchResult(
                url=str(response.url),
                status_code=response.status_code,
                content_type=content_type,
                error=f"HTTP {response.status_code}",
            )

        return FetchResult(
            url=str(response.url),
            status_code=response.status_code,
            content_type=content_type,
            content=response.content,
        )
