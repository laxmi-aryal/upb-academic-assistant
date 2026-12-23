import io
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from upb_assistant.ingestion.html_parser import compute_content_hash, detect_text_language
from upb_assistant.ingestion.urls import normalize_url


@dataclass
class PdfPage:
    page_number: int
    text: str


@dataclass
class ParsedPdf:
    url: str
    title: str
    text: str
    language: str
    content_hash: str
    pages: list[PdfPage] = field(default_factory=list)


def _clean_page_text(raw_text: str) -> str:
    lines = [" ".join(line.split()) for line in raw_text.splitlines()]
    return "\n".join(line for line in lines if line)


def _title_from_url(url: str) -> str:
    path = unquote(urlsplit(url).path)
    stem = PurePosixPath(path).stem
    return " ".join(stem.replace("_", " ").replace("-", " ").split())


def _extract_title(reader: PdfReader, url: str) -> str:
    raw_title = reader.metadata.title if reader.metadata is not None else None
    if isinstance(raw_title, str):
        cleaned = " ".join(raw_title.split())
        if cleaned:
            return cleaned
    return _title_from_url(url)


def parse_pdf(pdf_bytes: bytes, url: str) -> ParsedPdf | None:
    """Extract per-page text, metadata, and content hash from raw PDF bytes."""
    if not pdf_bytes:
        return None

    canonical_url = normalize_url(url) or url

    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        if reader.is_encrypted and not reader.decrypt(""):
            return None

        pages: list[PdfPage] = []
        for page_number, page in enumerate(reader.pages, start=1):
            raw_text = page.extract_text() or ""
            cleaned = _clean_page_text(raw_text)
            if cleaned:
                pages.append(PdfPage(page_number=page_number, text=cleaned))

        title = _extract_title(reader, canonical_url)
    except (PyPdfError, NotImplementedError, ValueError):
        return None

    full_text = "\n\n".join(page.text for page in pages)
    language = detect_text_language(canonical_url, full_text) or "pt"
    content_hash = compute_content_hash(full_text)

    return ParsedPdf(
        url=canonical_url,
        title=title,
        text=full_text,
        language=language,
        content_hash=content_hash,
        pages=pages,
    )
