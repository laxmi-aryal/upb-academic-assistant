import json
import math

import httpx
import pytest

from upb_assistant.config import Settings
from upb_assistant.embeddings import (
    EmbeddingError,
    EmbeddingRateLimitError,
    GeminiEmbeddingProvider,
    create_embedding_provider,
    normalize_vector,
)


def test_normalize_vector_scales_to_unit_length():
    result = normalize_vector([3.0, 4.0])
    assert result == pytest.approx([0.6, 0.8])
    assert math.sqrt(sum(v * v for v in result)) == pytest.approx(1.0)


def test_normalize_vector_rejects_empty_and_zero_vectors():
    with pytest.raises(EmbeddingError):
        normalize_vector([])
    with pytest.raises(EmbeddingError):
        normalize_vector([0.0, 0.0, 0.0])


def test_gemini_embed_documents_payload_and_normalization():
    captured_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        return httpx.Response(
            200,
            json={
                "embeddings": [
                    {"values": [3.0, 4.0, 0.0, 0.0]},
                    {"values": [0.0, 0.0, 5.0, 12.0]},
                ]
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = GeminiEmbeddingProvider(
        api_key="secret-test-key",
        model="gemini-embedding-001",
        dimensions=4,
        client=client,
    )

    vectors = provider.embed_documents(["Propinas UPB", "Tuition fees UPB"])

    assert len(captured_requests) == 1
    req = captured_requests[0]
    assert req.method == "POST"
    assert req.url.path == "/v1beta/models/gemini-embedding-001:batchEmbedContents"
    assert "secret-test-key" not in str(req.url)
    assert req.headers["x-goog-api-key"] == "secret-test-key"

    body = json.loads(req.content)
    assert body == {
        "requests": [
            {
                "model": "models/gemini-embedding-001",
                "content": {"parts": [{"text": "Propinas UPB"}]},
                "taskType": "RETRIEVAL_DOCUMENT",
                "outputDimensionality": 4,
            },
            {
                "model": "models/gemini-embedding-001",
                "content": {"parts": [{"text": "Tuition fees UPB"}]},
                "taskType": "RETRIEVAL_DOCUMENT",
                "outputDimensionality": 4,
            },
        ]
    }
    assert vectors[0] == pytest.approx([0.6, 0.8, 0.0, 0.0])
    assert vectors[1] == pytest.approx([0.0, 0.0, 5.0 / 13.0, 12.0 / 13.0])


def test_gemini_embed_query_uses_retrieval_query_task_type():
    seen_task_types: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen_task_types.extend(item["taskType"] for item in body["requests"])
        return httpx.Response(200, json={"embeddings": [{"values": [0.0, 2.0, 0.0]}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = GeminiEmbeddingProvider(api_key="test-key", dimensions=3, client=client)

    vector = provider.embed_query("Como ativar o MFA na UPB?")

    assert seen_task_types == ["RETRIEVAL_QUERY"]
    assert vector == pytest.approx([0.0, 1.0, 0.0])


def test_gemini_embed_documents_splits_into_batches_in_order():
    batch_sizes: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        items = body["requests"]
        batch_sizes.append(len(items))
        embeddings = []
        for item in items:
            num = float(item["content"]["parts"][0]["text"])
            embeddings.append({"values": [num, 1.0]})
        return httpx.Response(200, json={"embeddings": embeddings})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = GeminiEmbeddingProvider(
        api_key="test-key",
        dimensions=2,
        batch_size=2,
        client=client,
    )

    vectors = provider.embed_documents(["1", "2", "3", "4", "5"])

    assert batch_sizes == [2, 2, 1]
    assert len(vectors) == 5
    first_coords = [vector[0] for vector in vectors]
    assert first_coords == sorted(first_coords)
    assert len(set(first_coords)) == 5


def test_gemini_embed_documents_empty_list_makes_no_requests():
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={"embeddings": []})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = GeminiEmbeddingProvider(api_key="test-key", dimensions=2, client=client)

    assert provider.embed_documents([]) == []
    assert called is False


def test_gemini_retries_on_429_and_503_with_backoff():
    responses = [
        httpx.Response(
            429,
            headers={"Retry-After": "2.5"},
            json={"error": {"message": "Rate limited"}},
        ),
        httpx.Response(503, json={"error": {"message": "Temporarily unavailable"}}),
        httpx.Response(200, json={"embeddings": [{"values": [1.0, 0.0]}]}),
    ]
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        return responses.pop(0)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = GeminiEmbeddingProvider(
        api_key="test-key",
        dimensions=2,
        max_retries=3,
        base_backoff_seconds=0.5,
        client=client,
        sleep_fn=sleeps.append,
    )

    vector = provider.embed_query("Calendário escolar")

    assert vector == pytest.approx([1.0, 0.0])
    assert sleeps == [2.5, 1.0]


def test_gemini_raises_rate_limit_error_after_retries():
    attempts = 0
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(429, json={"error": {"message": "Quota exceeded"}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = GeminiEmbeddingProvider(
        api_key="test-key",
        dimensions=2,
        max_retries=2,
        base_backoff_seconds=0.5,
        client=client,
        sleep_fn=sleeps.append,
    )

    with pytest.raises(EmbeddingRateLimitError, match="Quota exceeded"):
        provider.embed_query("Calendário escolar")

    assert attempts == 3
    assert sleeps == [0.5, 1.0]


def test_gemini_retries_network_errors():
    attempts = 0
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ConnectTimeout("timed out")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = GeminiEmbeddingProvider(
        api_key="test-key",
        dimensions=2,
        max_retries=1,
        base_backoff_seconds=0.25,
        client=client,
        sleep_fn=sleeps.append,
    )

    with pytest.raises(EmbeddingError, match="timed out"):
        provider.embed_query("Bolsas de estudo")

    assert attempts == 2
    assert sleeps == [0.25]


def test_gemini_does_not_retry_non_retryable_4xx():
    attempts = 0
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(400, json={"error": {"message": "API key not valid."}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = GeminiEmbeddingProvider(
        api_key="bad-key",
        dimensions=2,
        max_retries=3,
        client=client,
        sleep_fn=sleeps.append,
    )

    with pytest.raises(EmbeddingError, match="API key not valid."):
        provider.embed_query("Matrículas")

    assert attempts == 1
    assert sleeps == []


def test_gemini_rejects_mismatched_dimensions_and_counts():
    def wrong_dims_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"embeddings": [{"values": [1.0, 2.0]}]})

    client = httpx.Client(transport=httpx.MockTransport(wrong_dims_handler))
    provider = GeminiEmbeddingProvider(api_key="test-key", dimensions=4, client=client)

    with pytest.raises(EmbeddingError, match="4-dim"):
        provider.embed_query("Horários")

    def wrong_count_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"embeddings": []})

    client2 = httpx.Client(transport=httpx.MockTransport(wrong_count_handler))
    provider2 = GeminiEmbeddingProvider(api_key="test-key", dimensions=2, client=client2)

    with pytest.raises(EmbeddingError, match="Expected 1 embeddings"):
        provider2.embed_query("Horários")


def test_gemini_validates_config_and_blank_inputs():
    with pytest.raises(ValueError, match="API key"):
        GeminiEmbeddingProvider(api_key="   ")
    with pytest.raises(ValueError, match="batch_size"):
        GeminiEmbeddingProvider(api_key="test-key", batch_size=101)
    with pytest.raises(ValueError, match="dimensions"):
        GeminiEmbeddingProvider(api_key="test-key", dimensions=0)

    client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200)))
    provider = GeminiEmbeddingProvider(api_key="test-key", dimensions=2, client=client)

    with pytest.raises(ValueError, match="empty"):
        provider.embed_query("   ")
    with pytest.raises(ValueError, match="empty"):
        provider.embed_documents(["valid", " "])


def test_create_embedding_provider_factory():
    gemini_settings = Settings(
        _env_file=None,
        llm_provider="gemini",
        gemini_api_key="test-key",
        gemini_embedding_model="gemini-embedding-001",
        embedding_dimensions=768,
    )
    provider = create_embedding_provider(gemini_settings)
    assert isinstance(provider, GeminiEmbeddingProvider)
    assert provider.dimensions == 768
    provider.close()

    ollama_settings = Settings(_env_file=None, llm_provider="ollama")
    with pytest.raises(NotImplementedError):
        create_embedding_provider(ollama_settings)
