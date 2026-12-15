import time
from collections.abc import Callable, Sequence
from typing import Any, Self

import httpx

from upb_assistant.embeddings.base import (
    EmbeddingError,
    EmbeddingRateLimitError,
    EmbeddingTaskType,
    normalize_vector,
)

GEMINI_API_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
MAX_GEMINI_BATCH_SIZE = 100
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


def _retry_delay(response: httpx.Response, attempt: int, base_backoff: float) -> float:
    retry_after = response.headers.get("Retry-After")
    if retry_after is not None:
        try:
            parsed = float(retry_after)
            if parsed >= 0:
                return parsed
        except ValueError:
            pass
    return base_backoff * (2**attempt)


def _extract_error_detail(response: httpx.Response) -> str:
    try:
        body: Any = response.json()
    except ValueError:
        return response.text.strip()[:200] or response.reason_phrase

    if isinstance(body, dict):
        error_obj = body.get("error")
        if isinstance(error_obj, dict) and isinstance(error_obj.get("message"), str):
            return error_obj["message"]
    return response.text.strip()[:200] or response.reason_phrase


def _parse_embeddings(
    response: httpx.Response,
    expected_count: int,
    expected_dimensions: int,
) -> list[list[float]]:
    try:
        body: Any = response.json()
    except ValueError as exc:
        raise EmbeddingError("Gemini API returned invalid JSON.") from exc

    raw_embeddings = body.get("embeddings") if isinstance(body, dict) else None
    if not isinstance(raw_embeddings, list) or len(raw_embeddings) != expected_count:
        actual_count = len(raw_embeddings) if isinstance(raw_embeddings, list) else "invalid"
        raise EmbeddingError(
            f"Expected {expected_count} embeddings from Gemini, got {actual_count}."
        )

    vectors: list[list[float]] = []
    for item in raw_embeddings:
        values = item.get("values") if isinstance(item, dict) else None
        if not isinstance(values, list) or len(values) != expected_dimensions:
            actual = len(values) if isinstance(values, list) else "invalid"
            raise EmbeddingError(
                f"Expected {expected_dimensions}-dim embedding vector, got {actual}."
            )
        try:
            floats = [float(value) for value in values]
        except (TypeError, ValueError) as exc:
            raise EmbeddingError("Embedding vector contains non-numeric values.") from exc
        vectors.append(normalize_vector(floats))

    return vectors


class GeminiEmbeddingProvider:
    """Gemini REST embedding provider using batchEmbedContents with retries."""

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "gemini-embedding-001",
        dimensions: int = 768,
        batch_size: int = MAX_GEMINI_BATCH_SIZE,
        max_retries: int = 3,
        base_backoff_seconds: float = 1.0,
        timeout_seconds: float = 30.0,
        base_url: str = GEMINI_API_BASE_URL,
        client: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        cleaned_key = api_key.strip()
        if not cleaned_key:
            raise ValueError("Gemini API key must not be empty.")

        cleaned_model = model.removeprefix("models/").strip()
        if not cleaned_model:
            raise ValueError("Gemini embedding model name must not be empty.")
        if dimensions <= 0:
            raise ValueError("dimensions must be positive.")
        if not 1 <= batch_size <= MAX_GEMINI_BATCH_SIZE:
            raise ValueError(f"batch_size must be between 1 and {MAX_GEMINI_BATCH_SIZE}.")
        if max_retries < 0:
            raise ValueError("max_retries must be non-negative.")
        if base_backoff_seconds < 0:
            raise ValueError("base_backoff_seconds must be non-negative.")

        self._api_key = cleaned_key
        self._model = cleaned_model
        self._model_resource = f"models/{cleaned_model}"
        self._dimensions = dimensions
        self._batch_size = batch_size
        self._max_retries = max_retries
        self._base_backoff = base_backoff_seconds
        self._endpoint = f"{base_url.rstrip('/')}/models/{cleaned_model}:batchEmbedContents"
        self._sleep = sleep_fn
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=timeout_seconds)

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        for text in texts:
            if not text.strip():
                raise ValueError("Cannot embed empty or whitespace-only text.")

        vectors: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            batch = texts[start : start + self._batch_size]
            vectors.extend(self._embed_batch(batch, task_type="RETRIEVAL_DOCUMENT"))
        return vectors

    def embed_query(self, text: str) -> list[float]:
        if not text.strip():
            raise ValueError("Cannot embed empty or whitespace-only text.")
        return self._embed_batch([text], task_type="RETRIEVAL_QUERY")[0]

    def _embed_batch(
        self,
        batch: Sequence[str],
        *,
        task_type: EmbeddingTaskType,
    ) -> list[list[float]]:
        payload = {
            "requests": [
                {
                    "model": self._model_resource,
                    "content": {"parts": [{"text": text}]},
                    "taskType": task_type,
                    "outputDimensionality": self._dimensions,
                }
                for text in batch
            ]
        }
        headers = {
            "x-goog-api-key": self._api_key,
            "Content-Type": "application/json",
        }

        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.post(self._endpoint, json=payload, headers=headers)
            except httpx.HTTPError as exc:
                if attempt < self._max_retries:
                    self._sleep(self._base_backoff * (2**attempt))
                    continue
                raise EmbeddingError(f"Gemini embedding request failed: {exc}") from exc

            if response.status_code == 200:
                return _parse_embeddings(
                    response,
                    expected_count=len(batch),
                    expected_dimensions=self._dimensions,
                )

            detail = _extract_error_detail(response)
            if response.status_code in RETRYABLE_STATUS_CODES:
                if attempt < self._max_retries:
                    delay = _retry_delay(response, attempt, self._base_backoff)
                    self._sleep(delay)
                    continue
                if response.status_code == 429:
                    raise EmbeddingRateLimitError(f"Gemini rate limit exceeded: {detail}")
                raise EmbeddingError(f"Gemini API error ({response.status_code}): {detail}")

            raise EmbeddingError(f"Gemini API error ({response.status_code}): {detail}")

        raise EmbeddingError("Gemini embedding request failed after retries.")
