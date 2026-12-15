from upb_assistant.config import Settings, get_settings
from upb_assistant.embeddings.base import (
    EmbeddingError,
    EmbeddingProvider,
    EmbeddingRateLimitError,
    EmbeddingTaskType,
    normalize_vector,
)
from upb_assistant.embeddings.gemini import GeminiEmbeddingProvider


def create_embedding_provider(settings: Settings | None = None) -> EmbeddingProvider:
    """Create the configured embedding provider from application settings."""
    current = settings or get_settings()
    if current.llm_provider == "gemini":
        return GeminiEmbeddingProvider(
            api_key=current.gemini_api_key,
            model=current.gemini_embedding_model,
            dimensions=current.embedding_dimensions,
        )
    raise NotImplementedError(
        f"Embedding provider '{current.llm_provider}' is not implemented yet."
    )


__all__ = [
    "EmbeddingError",
    "EmbeddingProvider",
    "EmbeddingRateLimitError",
    "EmbeddingTaskType",
    "GeminiEmbeddingProvider",
    "create_embedding_provider",
    "normalize_vector",
]
