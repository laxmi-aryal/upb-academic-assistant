import re
from collections.abc import Iterable
from dataclasses import dataclass

from upb_assistant.ingestion.crawler import CrawledDocument

DEFAULT_CHUNK_SIZE = 800
DEFAULT_CHUNK_OVERLAP = 120

PARAGRAPH_SPLIT_RE = re.compile(r"\n{2,}")
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
WORD_SPLIT_RE = re.compile(r"\s+")

SPLIT_LEVELS: tuple[tuple[re.Pattern[str], str], ...] = (
    (PARAGRAPH_SPLIT_RE, "\n\n"),
    (re.compile(r"\n"), "\n"),
    (SENTENCE_SPLIT_RE, " "),
    (WORD_SPLIT_RE, " "),
)


@dataclass
class TextChunk:
    document_url: str
    document_title: str
    source_type: str
    language: str
    chunk_index: int
    content: str
    page_number: int | None = None


def _validate_chunk_params(chunk_size: int, chunk_overlap: int) -> None:
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    if chunk_overlap < 0:
        raise ValueError("chunk_overlap must be non-negative")
    if chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be smaller than chunk_size")


def _split_recursive(
    text: str,
    chunk_size: int,
    chunk_overlap: int,
    level: int = 0,
) -> list[tuple[str, str]]:
    """Break text into pieces <= chunk_size, keeping the separator to the next piece."""
    if len(text) <= chunk_size:
        return [(text, "")]

    if level >= len(SPLIT_LEVELS):
        step = chunk_size - chunk_overlap
        pieces: list[tuple[str, str]] = [(text[:chunk_size], "")]
        start = chunk_size
        while start < len(text):
            pieces.append((text[start : start + step], ""))
            start += step
        return pieces

    pattern, joiner = SPLIT_LEVELS[level]
    parts = [part.strip() for part in pattern.split(text) if part.strip()]
    if len(parts) <= 1:
        return _split_recursive(text, chunk_size, chunk_overlap, level + 1)

    result: list[tuple[str, str]] = []
    last_idx = len(parts) - 1
    for idx, part in enumerate(parts):
        sep_after = joiner if idx < last_idx else ""
        if len(part) <= chunk_size:
            result.append((part, sep_after))
            continue

        sub_pieces = _split_recursive(part, chunk_size, chunk_overlap, level + 1)
        if sub_pieces:
            last_text, _ = sub_pieces[-1]
            sub_pieces[-1] = (last_text, sep_after)
            result.extend(sub_pieces)

    return result


def _overlap_tail(text: str, max_chars: int) -> str:
    """Return up to max_chars from the end of text, preferring a clean word boundary."""
    if max_chars <= 0 or not text:
        return ""
    if len(text) <= max_chars:
        return text

    tail = text[-max_chars:]
    if text[-max_chars - 1].isspace():
        return tail.lstrip()

    match = re.search(r"\s+", tail)
    if match and match.end() < len(tail):
        return tail[match.end() :]
    return tail


def split_text(
    text: str,
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[str]:
    """Split text into overlapping chunks respecting paragraph, line, and sentence boundaries."""
    _validate_chunk_params(chunk_size, chunk_overlap)

    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []
    if len(normalized) <= chunk_size:
        return [normalized]

    pieces = _split_recursive(normalized, chunk_size, chunk_overlap)
    chunks: list[str] = []
    current = ""
    prev_sep = ""

    for piece, next_sep in pieces:
        if not current:
            current = piece
            prev_sep = next_sep
            continue

        if len(current) + len(prev_sep) + len(piece) <= chunk_size:
            current = f"{current}{prev_sep}{piece}"
            prev_sep = next_sep
            continue

        chunks.append(current)
        overlap_budget = min(chunk_overlap, chunk_size - len(piece) - len(prev_sep))
        overlap = _overlap_tail(current, overlap_budget) if overlap_budget > 0 else ""
        current = f"{overlap}{prev_sep}{piece}" if overlap else piece
        prev_sep = next_sep

    if current:
        chunks.append(current)

    return chunks


def chunk_document(
    document: CrawledDocument,
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[TextChunk]:
    """Split a crawled HTML or PDF document into indexed TextChunk records."""
    _validate_chunk_params(chunk_size, chunk_overlap)

    chunks: list[TextChunk] = []
    chunk_index = 0

    if document.source_type == "pdf" and document.pages:
        for page in document.pages:
            for content in split_text(
                page.text,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
            ):
                chunks.append(
                    TextChunk(
                        document_url=document.url,
                        document_title=document.title,
                        source_type=document.source_type,
                        language=document.language,
                        chunk_index=chunk_index,
                        content=content,
                        page_number=page.page_number,
                    )
                )
                chunk_index += 1
        return chunks

    for content in split_text(
        document.text,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    ):
        chunks.append(
            TextChunk(
                document_url=document.url,
                document_title=document.title,
                source_type=document.source_type,
                language=document.language,
                chunk_index=chunk_index,
                content=content,
                page_number=None,
            )
        )
        chunk_index += 1

    return chunks


def chunk_documents(
    documents: Iterable[CrawledDocument],
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[TextChunk]:
    """Chunk an iterable of crawled documents in order."""
    _validate_chunk_params(chunk_size, chunk_overlap)

    all_chunks: list[TextChunk] = []
    for document in documents:
        all_chunks.extend(
            chunk_document(
                document,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
            )
        )
    return all_chunks
