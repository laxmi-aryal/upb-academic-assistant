import math
from collections.abc import Sequence
from typing import Literal, Protocol

EmbeddingTaskType = Literal["RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY"]


class EmbeddingError(Exception):
    """Raised when an embedding request fails or returns invalid data."""


class EmbeddingRateLimitError(EmbeddingError):
    """Raised when the embedding provider rate-limits requests after retries."""


class EmbeddingProvider(Protocol):
    @property
    def dimensions(self) -> int: ...

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


def normalize_vector(values: Sequence[float]) -> list[float]:
    """L2-normalize an embedding vector so its Euclidean length is 1.0."""
    if not values:
        raise EmbeddingError("Embedding vector cannot be empty.")

    norm = math.sqrt(sum(value * value for value in values))
    if norm == 0.0:
        raise EmbeddingError("Cannot normalize a zero-magnitude embedding vector.")

    return [value / norm for value in values]
