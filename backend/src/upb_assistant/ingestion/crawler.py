import json
from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

from upb_assistant.ingestion.fetcher import FetchResult
from upb_assistant.ingestion.html_parser import parse_html
from upb_assistant.ingestion.pdf_parser import PdfPage, parse_pdf
from upb_assistant.ingestion.urls import filter_crawlable_url

DEFAULT_ALLOWED_DOMAINS = (
    "unipb.pt",
    "ese.ipb.pt",
)

DEFAULT_SPA_DOMAINS = (
    "unipb.pt",
    "esact.unipb.pt",
)

DEFAULT_EXCLUDED_PATH_PREFIXES = ("/cgi-bin/koha/",)


class Fetcher(Protocol):
    def fetch(self, url: str) -> FetchResult: ...


@dataclass
class CrawledDocument:
    url: str
    title: str
    source_type: str
    language: str
    content_hash: str
    text: str
    pages: list[PdfPage] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _is_excluded_path(url: str, excluded_prefixes: Iterable[str]) -> bool:
    path = urlsplit(url).path.lower()
    return any(path.startswith(prefix.lower()) for prefix in excluded_prefixes)


def _is_pdf_url(url: str) -> bool:
    return urlsplit(url).path.lower().endswith(".pdf")


def _is_pdf_response(url: str, content_type: str) -> bool:
    return "application/pdf" in content_type.lower() or _is_pdf_url(url)


def _is_html_response(content_type: str) -> bool:
    lowered = content_type.lower()
    return "text/html" in lowered or "application/xhtml+xml" in lowered


def _should_use_spa_fetcher(url: str, spa_domains: set[str]) -> bool:
    if _is_pdf_url(url):
        return False
    hostname = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    return hostname in spa_domains


def crawl(
    seed_urls: Sequence[str],
    fetcher: Fetcher,
    *,
    allowed_domains: Iterable[str] = DEFAULT_ALLOWED_DOMAINS,
    max_pages: int = 50,
    spa_fetcher: Fetcher | None = None,
    spa_domains: Iterable[str] = DEFAULT_SPA_DOMAINS,
    excluded_path_prefixes: Iterable[str] = DEFAULT_EXCLUDED_PATH_PREFIXES,
) -> list[CrawledDocument]:
    """Crawl HTML pages and linked PDFs in BFS order up to max_pages fetches."""
    if max_pages <= 0:
        return []

    allowed_list = list(allowed_domains)
    excluded_list = list(excluded_path_prefixes)
    spa_domain_set = {
        domain.strip().lower().removeprefix("www.") for domain in spa_domains if domain.strip()
    }

    host_order: deque[str] = deque()
    host_queues: dict[str, deque[str]] = {}
    seen: set[str] = set()

    def enqueue(raw_url: str) -> None:
        candidate = filter_crawlable_url(raw_url, allowed_list)
        if candidate is None or candidate in seen:
            return
        if _is_excluded_path(candidate, excluded_list):
            return
        if spa_fetcher is None and _should_use_spa_fetcher(candidate, spa_domain_set):
            return
        seen.add(candidate)
        host = (urlsplit(candidate).hostname or "").lower()
        bucket = host_queues.setdefault(host, deque())
        if not bucket:
            host_order.append(host)
        bucket.append(candidate)

    for raw_seed in seed_urls:
        enqueue(raw_seed)

    documents: list[CrawledDocument] = []
    saved_urls: set[str] = set()
    fetched_count = 0

    while host_order and fetched_count < max_pages:
        host = host_order.popleft()
        bucket = host_queues[host]
        url = bucket.popleft()
        if bucket:
            host_order.append(host)
        fetched_count += 1

        active_fetcher = (
            spa_fetcher
            if spa_fetcher is not None and _should_use_spa_fetcher(url, spa_domain_set)
            else fetcher
        )
        result = active_fetcher.fetch(url)
        if not result.ok:
            continue

        if _is_pdf_response(result.url, result.content_type):
            parsed_pdf = parse_pdf(result.content, result.url)
            if parsed_pdf is not None and parsed_pdf.text and parsed_pdf.url not in saved_urls:
                saved_urls.add(parsed_pdf.url)
                seen.add(parsed_pdf.url)
                documents.append(
                    CrawledDocument(
                        url=parsed_pdf.url,
                        title=parsed_pdf.title,
                        source_type="pdf",
                        language=parsed_pdf.language,
                        content_hash=parsed_pdf.content_hash,
                        text=parsed_pdf.text,
                        pages=parsed_pdf.pages,
                    )
                )
            continue

        if not _is_html_response(result.content_type):
            continue

        if spa_fetcher is None and _should_use_spa_fetcher(result.url, spa_domain_set):
            continue

        parsed_page = parse_html(result.content, result.url)
        if parsed_page.url in saved_urls:
            continue

        seen.add(parsed_page.url)
        if parsed_page.text:
            saved_urls.add(parsed_page.url)
            documents.append(
                CrawledDocument(
                    url=parsed_page.url,
                    title=parsed_page.title,
                    source_type="html",
                    language=parsed_page.language,
                    content_hash=parsed_page.content_hash,
                    text=parsed_page.text,
                )
            )

        for link in parsed_page.links:
            enqueue(link)

    return documents


def save_documents_jsonl(documents: Iterable[CrawledDocument], output_path: Path) -> int:
    """Write crawled documents to a JSONL file and return the number of records saved."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with output_path.open("w", encoding="utf-8") as handle:
        for doc in documents:
            handle.write(json.dumps(doc.to_dict(), ensure_ascii=False) + "\n")
            count += 1
    return count


def load_documents_jsonl(input_path: Path) -> list[CrawledDocument]:
    """Load crawled documents from a UTF-8 JSONL file."""
    documents: list[CrawledDocument] = []
    with input_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            stripped = line.strip()
            if not stripped:
                continue
            raw = json.loads(stripped)
            raw_pages = raw.get("pages")
            pages = (
                [
                    PdfPage(page_number=int(page["page_number"]), text=str(page["text"]))
                    for page in raw_pages
                ]
                if raw_pages is not None
                else None
            )
            documents.append(
                CrawledDocument(
                    url=str(raw["url"]),
                    title=str(raw.get("title", "")),
                    source_type=str(raw.get("source_type", "html")),
                    language=str(raw.get("language", "pt")),
                    content_hash=str(raw["content_hash"]),
                    text=str(raw.get("text", "")),
                    pages=pages,
                )
            )
    return documents
