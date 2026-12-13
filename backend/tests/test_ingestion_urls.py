from upb_assistant.ingestion.urls import (
    filter_crawlable_url,
    has_skipped_extension,
    is_allowed_domain,
    normalize_url,
)


def test_normalize_url_resolves_relative_and_strips_fragment():
    result = normalize_url("/en/ccom/public/MFA#setup", base_url="https://wiki.unipb.pt/en/home")
    assert result == "https://wiki.unipb.pt/en/ccom/public/MFA"


def test_normalize_url_lowercases_host_keeps_path_case_and_drops_default_port():
    result = normalize_url("HTTPS://ESTIG.UniPB.PT:443/Cursos/Engenharia/")
    assert result == "https://estig.unipb.pt/Cursos/Engenharia"


def test_normalize_url_keeps_non_default_port_and_root_slash():
    assert normalize_url("http://estig.unipb.pt:8080") == "http://estig.unipb.pt:8080/"


def test_normalize_url_removes_tracking_params_and_sorts_query():
    result = normalize_url("https://estig.unipb.pt/news/?b=2&utm_source=insta&fbclid=abc&a=1")
    assert result == "https://estig.unipb.pt/news?a=1&b=2"


def test_normalize_url_rejects_non_http_and_invalid_inputs():
    assert normalize_url("") is None
    assert normalize_url("mailto:info@unipb.pt") is None
    assert normalize_url("javascript:void(0)") is None
    assert normalize_url("https://estig.unipb.pt:badport/page") is None


def test_is_allowed_domain_matches_exact_and_subdomains_only():
    allowed = ["unipb.pt", "ese.ipb.pt"]

    assert is_allowed_domain("https://unipb.pt/about", allowed) is True
    assert is_allowed_domain("https://estig.unipb.pt/courses", allowed) is True
    assert is_allowed_domain("https://ese.ipb.pt/", allowed) is True

    assert is_allowed_domain("https://evilunipb.pt/about", allowed) is False
    assert is_allowed_domain("https://www.ipb.pt/about", allowed) is False
    assert is_allowed_domain("https://example.com/", allowed) is False


def test_has_skipped_extension_skips_assets_but_keeps_html_and_pdf():
    assert has_skipped_extension("https://estig.unipb.pt/logo.PNG") is True
    assert has_skipped_extension("https://estig.unipb.pt/static/app.js") is True
    assert has_skipped_extension("https://estig.unipb.pt/docs/calendar.PDF") is False
    assert has_skipped_extension("https://estig.unipb.pt/admissions") is False


def test_filter_crawlable_url_combines_all_checks():
    allowed = ["unipb.pt"]
    base = "https://estig.unipb.pt/info"

    assert (
        filter_crawlable_url("/docs/guide.pdf#page=2", allowed, base_url=base)
        == "https://estig.unipb.pt/docs/guide.pdf"
    )
    assert filter_crawlable_url("/img/banner.jpg", allowed, base_url=base) is None
    assert filter_crawlable_url("https://google.com/search", allowed, base_url=base) is None
