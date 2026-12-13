from collections.abc import Iterable
from pathlib import PurePosixPath
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

ALLOWED_SCHEMES = {"http", "https"}

TRACKING_QUERY_PREFIXES = ("utm_",)
TRACKING_QUERY_PARAMS = {"fbclid", "gclid", "mc_cid", "mc_eid"}

SKIPPED_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".svg",
    ".ico",
    ".css",
    ".js",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".mp3",
    ".mp4",
    ".avi",
    ".mov",
    ".zip",
    ".rar",
    ".tar",
    ".gz",
    ".exe",
}


def normalize_url(raw_url: str, base_url: str | None = None) -> str | None:
    """Resolve and normalize a URL into canonical form, or return None if invalid."""
    candidate = raw_url.strip()
    if not candidate:
        return None

    if base_url is not None:
        candidate = urljoin(base_url, candidate)

    parts = urlsplit(candidate)
    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_SCHEMES or not parts.hostname:
        return None

    hostname = parts.hostname.lower()
    try:
        port = parts.port
    except ValueError:
        return None

    is_default_port = (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    netloc = hostname if (port is None or is_default_port) else f"{hostname}:{port}"

    path = parts.path or "/"
    if path != "/":
        path = path.rstrip("/") or "/"

    filtered_query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=False)
        if key.lower() not in TRACKING_QUERY_PARAMS
        and not key.lower().startswith(TRACKING_QUERY_PREFIXES)
    ]
    filtered_query.sort()
    query = urlencode(filtered_query)

    return urlunsplit((scheme, netloc, path, query, ""))


def is_allowed_domain(url: str, allowed_domains: Iterable[str]) -> bool:
    """Return True if the URL's host matches an allowed domain or one of its subdomains."""
    hostname = urlsplit(url).hostname
    if not hostname:
        return False

    host = hostname.lower()
    for domain in allowed_domains:
        cleaned = domain.strip().lower().lstrip(".")
        if not cleaned:
            continue
        if host == cleaned or host.endswith(f".{cleaned}"):
            return True
    return False


def has_skipped_extension(url: str) -> bool:
    """Return True if the URL path points to a static asset we do not want to crawl."""
    path = urlsplit(url).path
    suffix = PurePosixPath(path).suffix.lower()
    return suffix in SKIPPED_EXTENSIONS


def filter_crawlable_url(
    raw_url: str,
    allowed_domains: Iterable[str],
    base_url: str | None = None,
) -> str | None:
    """Normalize a URL and return it only if it is inside scope and crawlable."""
    normalized = normalize_url(raw_url, base_url=base_url)
    if normalized is None:
        return None
    if not is_allowed_domain(normalized, allowed_domains):
        return None
    if has_skipped_extension(normalized):
        return None
    return normalized
