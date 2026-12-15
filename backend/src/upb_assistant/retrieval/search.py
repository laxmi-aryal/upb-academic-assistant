import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from upb_assistant.db.models import Chunk, Document
from upb_assistant.embeddings.base import EmbeddingProvider

DEFAULT_TOP_K = 5
DEFAULT_MIN_SIMILARITY = 0.45


@dataclass
class RetrievedChunk:
    chunk_id: int
    document_id: int
    document_url: str
    document_title: str
    source_type: str
    language: str
    chunk_index: int
    page_number: int | None
    content: str
    score: float


def _validate_search_params(
    query_vector: Sequence[float],
    top_k: int,
    min_similarity: float,
) -> None:
    if not query_vector:
        raise ValueError("query_vector must not be empty.")
    if top_k <= 0:
        raise ValueError("top_k must be positive.")
    if not -1.0 <= min_similarity <= 1.0:
        raise ValueError("min_similarity must be between -1.0 and 1.0.")


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """Compute cosine similarity in [-1.0, 1.0] between two equal-length vectors."""
    if not a or len(a) != len(b):
        raise ValueError("Vectors must be non-empty and have the same dimensions.")

    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def build_pgvector_search_query(
    query_vector: Sequence[float],
    *,
    top_k: int = DEFAULT_TOP_K,
    min_similarity: float = DEFAULT_MIN_SIMILARITY,
    language: str | None = None,
) -> Select[Any]:
    """Build a PostgreSQL pgvector cosine-similarity query ordered by closest match."""
    _validate_search_params(query_vector, top_k, min_similarity)

    max_distance = 1.0 - min_similarity
    distance_expr = Chunk.embedding.cosine_distance(list(query_vector)).label("distance")

    stmt = (
        select(Chunk, Document, distance_expr)
        .join(Document, Chunk.document_id == Document.id)
        .where(distance_expr <= max_distance)
    )
    if language is not None:
        stmt = stmt.where(Document.language == language)

    return stmt.order_by(distance_expr.asc(), Chunk.id.asc()).limit(top_k)


def _to_retrieved_chunk(chunk: Chunk, document: Document, score: float) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk.id,
        document_id=document.id,
        document_url=document.url,
        document_title=document.title,
        source_type=document.source_type,
        language=document.language,
        chunk_index=chunk.chunk_index,
        page_number=chunk.page_number,
        content=chunk.content,
        score=score,
    )


def search_by_vector(
    session: Session,
    query_vector: Sequence[float],
    *,
    top_k: int = DEFAULT_TOP_K,
    min_similarity: float = DEFAULT_MIN_SIMILARITY,
    language: str | None = None,
) -> list[RetrievedChunk]:
    """Return top-K chunks whose cosine similarity meets min_similarity."""
    _validate_search_params(query_vector, top_k, min_similarity)

    dialect_name = session.get_bind().dialect.name
    if dialect_name == "postgresql":
        stmt = build_pgvector_search_query(
            query_vector,
            top_k=top_k,
            min_similarity=min_similarity,
            language=language,
        )
        rows = session.execute(stmt).all()
        return [
            _to_retrieved_chunk(chunk, document, score=1.0 - float(distance))
            for chunk, document, distance in rows
        ]

    # Exact Python fallback for non-PostgreSQL backends (such as SQLite in unit tests).
    fallback_stmt = select(Chunk, Document).join(Document, Chunk.document_id == Document.id)
    if language is not None:
        fallback_stmt = fallback_stmt.where(Document.language == language)

    scored: list[tuple[float, Chunk, Document]] = []
    for chunk, document in session.execute(fallback_stmt).all():
        score = cosine_similarity(query_vector, chunk.embedding)
        if score >= min_similarity:
            scored.append((score, chunk, document))

    scored.sort(key=lambda item: (-item[0], item[1].id))
    return [
        _to_retrieved_chunk(chunk, document, score=score)
        for score, chunk, document in scored[:top_k]
    ]


def retrieve_chunks(
    session: Session,
    query: str,
    embedder: EmbeddingProvider,
    *,
    top_k: int = DEFAULT_TOP_K,
    min_similarity: float = DEFAULT_MIN_SIMILARITY,
    language: str | None = None,
) -> list[RetrievedChunk]:
    """Embed a user question and retrieve the most relevant indexed UPB chunks."""
    if not query.strip():
        raise ValueError("Query must not be empty.")

    query_vector = embedder.embed_query(query)
    return search_by_vector(
        session,
        query_vector,
        top_k=top_k,
        min_similarity=min_similarity,
        language=language,
    )
