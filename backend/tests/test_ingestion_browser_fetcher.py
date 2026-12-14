import sys

import pytest

from upb_assistant.ingestion.browser_fetcher import BrowserFetcher


class _FakeResponse:
    def __init__(self, status: int = 200, headers: dict[str, str] | None = None) -> None:
        self.status = status
        self.headers = headers or {"content-type": "text/html; charset=utf-8"}


class _FakePage:
    def __init__(
        self,
        html: str = "<html><body><h1>UPB</h1></body></html>",
        status: int = 200,
        error: Exception | None = None,
    ) -> None:
        self._html = html
        self._status = status
        self._error = error
        self.url = ""
        self.closed = False

    def goto(self, url: str, wait_until: str, timeout: int) -> _FakeResponse:
        if self._error is not None:
            raise self._error
        self.url = url
        return _FakeResponse(status=self._status)

    def content(self) -> str:
        return self._html

    def close(self) -> None:
        self.closed = True


class _FakeBrowser:
    def __init__(self, pages: list[_FakePage]) -> None:
        self._pages = list(pages)
        self.created_pages: list[_FakePage] = []
        self.closed = False

    def new_page(self, user_agent: str) -> _FakePage:
        page = self._pages.pop(0)
        self.created_pages.append(page)
        return page

    def close(self) -> None:
        self.closed = True


class _FakePlaywright:
    def __init__(self, browser: _FakeBrowser) -> None:
        self._browser = browser
        self.launch_count = 0
        self.stopped = False
        self.chromium = self

    def start(self) -> "_FakePlaywright":
        return self

    def launch(self, headless: bool) -> _FakeBrowser:
        assert headless is True
        self.launch_count += 1
        return self._browser

    def stop(self) -> None:
        self.stopped = True


def test_browser_fetcher_renders_html_reuses_browser_and_closes_tabs():
    page_one = _FakePage(html="<html><body><h1>UPB Home</h1></body></html>")
    page_two = _FakePage(html="<html><body><h1>Courses</h1></body></html>")
    browser = _FakeBrowser([page_one, page_two])
    playwright = _FakePlaywright(browser)

    with BrowserFetcher(delay_seconds=0, playwright_factory=lambda: playwright) as fetcher:
        res_one = fetcher.fetch("https://unipb.pt/")
        res_two = fetcher.fetch("https://unipb.pt/courses")

    assert res_one.ok is True
    assert b"UPB Home" in res_one.content
    assert res_two.ok is True
    assert b"Courses" in res_two.content
    assert playwright.launch_count == 1
    assert page_one.closed is True
    assert page_two.closed is True
    assert browser.closed is True
    assert playwright.stopped is True


def test_browser_fetcher_handles_http_and_navigation_errors():
    not_found_page = _FakePage(status=404)
    timeout_page = _FakePage(error=TimeoutError("Navigation timeout"))
    browser = _FakeBrowser([not_found_page, timeout_page])
    playwright = _FakePlaywright(browser)

    with BrowserFetcher(delay_seconds=0, playwright_factory=lambda: playwright) as fetcher:
        not_found = fetcher.fetch("https://unipb.pt/missing")
        timed_out = fetcher.fetch("https://esact.unipb.pt/slow")

    assert not_found.ok is False
    assert not_found.status_code == 404
    assert not_found.error == "HTTP 404"
    assert not_found_page.closed is True

    assert timed_out.ok is False
    assert timed_out.status_code is None
    assert timed_out.error == "Navigation timeout"
    assert timeout_page.closed is True


def test_browser_fetcher_waits_between_requests_to_same_domain():
    slept: list[float] = []
    browser = _FakeBrowser([_FakePage(), _FakePage()])
    playwright = _FakePlaywright(browser)

    with BrowserFetcher(
        delay_seconds=1.5,
        playwright_factory=lambda: playwright,
        sleep_fn=slept.append,
        clock_fn=lambda: 50.0,
    ) as fetcher:
        fetcher.fetch("https://unipb.pt/")
        fetcher.fetch("https://unipb.pt/about")

    assert slept == [1.5]


def test_browser_fetcher_raises_clear_error_when_playwright_missing(monkeypatch):
    monkeypatch.setitem(sys.modules, "playwright", None)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", None)

    fetcher = BrowserFetcher(delay_seconds=0)
    with pytest.raises(RuntimeError, match="Playwright is not installed"):
        fetcher.fetch("https://unipb.pt/")
