from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from upb_assistant.db.models import Chunk, Document
from upb_assistant.embeddings.base import EmbeddingProvider
from upb_assistant.ingestion.chunker import (
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    chunk_document,
)
from upb_assistant.ingestion.crawler import CrawledDocument

MAX_TITLE_LENGTH = 512

IndexAction = Literal["inserted", "updated", "skipped"]


@dataclass
class IndexStats:
    inserted: int = 0
    updated: int = 0
    skipped: int = 0
    chunks_indexed: int = 0


def index_document(
    session: Session,
    document: CrawledDocument,
    embedder: EmbeddingProvider,
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> tuple[IndexAction, int]:
    """Index one crawled document idempotently using its URL and content_hash."""
    existing = session.scalar(select(Document).where(Document.url == document.url))
    if existing is not None and existing.content_hash == document.content_hash:
        return "skipped", 0

    text_chunks = chunk_document(
        document,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    if not text_chunks:
        return "skipped", 0

    vectors = embedder.embed_documents([chunk.content for chunk in text_chunks])
    if len(vectors) != len(text_chunks):
        raise ValueError(f"Embedder returned {len(vectors)} vectors for {len(text_chunks)} chunks.")

    safe_title = document.title[:MAX_TITLE_LENGTH]
    if existing is None:
        db_doc = Document(
            url=document.url,
            title=safe_title,
            source_type=document.source_type,
            language=document.language,
            content_hash=document.content_hash,
        )
        session.add(db_doc)
        session.flush()
        action: IndexAction = "inserted"
    else:
        existing.title = safe_title
        existing.source_type = document.source_type
        existing.language = document.language
        existing.content_hash = document.content_hash
        session.execute(delete(Chunk).where(Chunk.document_id == existing.id))
        session.flush()
        db_doc = existing
        action = "updated"

    session.add_all(
        [
            Chunk(
                document_id=db_doc.id,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                page_number=chunk.page_number,
                embedding=vector,
            )
            for chunk, vector in zip(text_chunks, vectors, strict=True)
        ]
    )
    session.commit()
    return action, len(text_chunks)


def index_documents(
    session: Session,
    documents: Iterable[CrawledDocument],
    embedder: EmbeddingProvider,
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> IndexStats:
    """Index an iterable of crawled documents and return summary counts."""
    stats = IndexStats()
    for document in documents:
        action, chunk_count = index_document(
            session,
            document,
            embedder,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )
        if action == "inserted":
            stats.inserted += 1
        elif action == "updated":
            stats.updated += 1
        else:
            stats.skipped += 1
        stats.chunks_indexed += chunk_count
    return stats
