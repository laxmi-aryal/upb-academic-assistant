import httpx

from upb_assistant.ingestion.fetcher import PoliteFetcher


def test_fetch_respects_robots_txt():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                text="User-agent: *\nDisallow: /private\n",
                headers={"content-type": "text/plain"},
            )
        if request.url.path == "/public":
            return httpx.Response(
                200, text="<h1>Hello UPB</h1>", headers={"content-type": "text/html"}
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    fetcher = PoliteFetcher(delay_seconds=0, client=client)

    ok_res = fetcher.fetch("https://estig.unipb.pt/public")
    assert ok_res.ok is True
    assert b"Hello UPB" in ok_res.content

    blocked_res = fetcher.fetch("https://estig.unipb.pt/private/secret")
    assert blocked_res.ok is False
    assert blocked_res.error == "Blocked by robots.txt"


def test_fetch_ignores_html_robots_fallback():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                text='<html><body><div id="root"></div></body></html>',
                headers={"content-type": "text/html"},
            )
        return httpx.Response(200, text="Page content", headers={"content-type": "text/html"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    fetcher = PoliteFetcher(delay_seconds=0, client=client)

    res = fetcher.fetch("https://unipb.pt/about")
    assert res.ok is True
    assert res.content == b"Page content"


def test_fetch_handles_http_and_network_errors():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        if request.url.path == "/missing":
            return httpx.Response(404)
        raise httpx.ConnectError("TLS handshake failed")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    fetcher = PoliteFetcher(delay_seconds=0, client=client)

    not_found = fetcher.fetch("https://estig.unipb.pt/missing")
    assert not_found.ok is False
    assert not_found.status_code == 404
    assert not_found.error == "HTTP 404"

    broken = fetcher.fetch("https://sas.unipb.pt/")
    assert broken.ok is False
    assert broken.status_code is None
    assert broken.error is not None
    assert "TLS handshake failed" in broken.error


def test_fetch_waits_between_requests_to_same_domain():
    slept: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, text="ok", headers={"content-type": "text/html"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    fetcher = PoliteFetcher(
        delay_seconds=1.5,
        client=client,
        sleep_fn=slept.append,
        clock_fn=lambda: 100.0,
    )

    res = fetcher.fetch("https://estig.unipb.pt/courses")
    assert res.ok is True
    # First request was /robots.txt, second was /courses -> slept once for 1.5s.
    assert slept == [1.5]
