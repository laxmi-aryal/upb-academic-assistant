import json
from collections.abc import Iterator, Sequence
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from upb_assistant.api.chat import get_embedding_provider, get_llm_provider, get_rate_limiter
from upb_assistant.api.rate_limit import SlidingWindowRateLimiter
from upb_assistant.config import Settings, get_settings
from upb_assistant.db.init_db import init_db
from upb_assistant.db.session import get_db
from upb_assistant.embeddings import EmbeddingError, EmbeddingRateLimitError
from upb_assistant.ingestion.crawler import CrawledDocument
from upb_assistant.ingestion.indexer import index_documents
from upb_assistant.ingestion.pdf_parser import PdfPage
from upb_assistant.llm import (
    NO_CONTEXT_FALLBACK_EN,
    NO_CONTEXT_FALLBACK_PT,
    LLMError,
    LLMRateLimitError,
)
from upb_assistant.main import create_app


class FakeTopicEmbedder:
    def __init__(self, dims: int | None = None, error: Exception | None = None) -> None:
        self._dims = dims or get_settings().embedding_dimensions
        self._error = error
        self.closed = False

    @property
    def dimensions(self) -> int:
        return self._dims

    def close(self) -> None:
        self.closed = True

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._encode(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        if self._error is not None:
            raise self._error
        return self._encode(text)

    def _encode(self, text: str) -> list[float]:
        lowered = text.lower()
        vec = [0.0] * self._dims
        if any(word in lowered for word in ("propinas", "tuition", "fees")):
            vec[0] = 1.0
        elif any(word in lowered for word in ("mfa", "autenticação", "authenticator")):
            vec[1] = 1.0
        else:
            vec[2] = 1.0
        return vec


class FakeLLM:
    def __init__(
        self,
        answer: str = "You can pay tuition fees online [1] [2].",
        chunks: Sequence[str] = ("You can pay ", "tuition fees\nonline [1]."),
        error: Exception | None = None,
        mid_stream_error: Exception | None = None,
    ) -> None:
        self._answer = answer
        self._chunks = list(chunks)
        self._error = error
        self._mid_stream_error = mid_stream_error
        self.generate_calls: list[tuple[str, str]] = []
        self.stream_calls: list[tuple[str, str]] = []
        self.closed = False

    @property
    def model_name(self) -> str:
        return "fake-gemini"

    def close(self) -> None:
        self.closed = True

    def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        max_output_tokens: int = 1024,
    ) -> str:
        self.generate_calls.append((system_prompt, user_prompt))
        if self._error is not None:
            raise self._error
        return self._answer

    def stream(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        max_output_tokens: int = 1024,
    ) -> Iterator[str]:
        self.stream_calls.append((system_prompt, user_prompt))
        return self._iter_tokens()

    def _iter_tokens(self) -> Iterator[str]:
        if self._error is not None:
            raise self._error
        yield from self._chunks
        if self._mid_stream_error is not None:
            raise self._mid_stream_error


def _parse_sse_events(raw_body: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_body.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = "message"
        data_payload: dict[str, Any] = {}
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_payload = json.loads(line[5:].strip())
        events.append((event_name, data_payload))
    return events


@pytest.fixture
def seeded_db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    init_db(engine)
    try:
        with Session(engine) as session:
            docs = [
                CrawledDocument(
                    url="https://estig.unipb.pt/propinas",
                    title="Propinas ESTiG",
                    source_type="html",
                    language="pt",
                    content_hash="h-propinas",
                    text="As propinas podem ser pagas em prestações mensais no portal.",
                ),
                CrawledDocument(
                    url="https://estig.unipb.pt/regulamento.pdf",
                    title="Regulamento de Propinas",
                    source_type="pdf",
                    language="pt",
                    content_hash="h-reg",
                    text="Artigo 1\n\nArtigo 2",
                    pages=[
                        PdfPage(
                            page_number=4,
                            text="O pagamento de propinas fora de prazo implica juros.",
                        )
                    ],
                ),
            ]
            index_documents(session, docs, FakeTopicEmbedder())
            yield session
    finally:
        engine.dispose()


def _build_test_app(
    session: Session,
    *,
    embedder: FakeTopicEmbedder | None = None,
    llm: FakeLLM | None = None,
    settings: Settings | None = None,
) -> tuple[FastAPI, FakeTopicEmbedder, FakeLLM]:
    active_settings = settings or Settings(
        _env_file=None,
        app_env="test",
        cors_origins="http://localhost:3000,https://upb-chat.example.com",
        rate_limit_requests=20,
        rate_limit_window_seconds=60,
    )
    active_embedder = embedder or FakeTopicEmbedder()
    active_llm = llm or FakeLLM()

    app = create_app(active_settings)
    app.dependency_overrides[get_settings] = lambda: active_settings
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_embedding_provider] = lambda: active_embedder
    app.dependency_overrides[get_llm_provider] = lambda: active_llm
    return app, active_embedder, active_llm


def test_chat_returns_grounded_answer_and_citations(seeded_db: Session) -> None:
    app, _, llm = _build_test_app(seeded_db)
    client = TestClient(app)

    response = client.post("/api/v1/chat", json={"question": "  How do I pay tuition fees?  "})

    assert response.status_code == 200
    assert response.json() == {
        "answer": "You can pay tuition fees online [1] [2].",
        "citations": [
            {
                "index": 1,
                "title": "Propinas ESTiG",
                "url": "https://estig.unipb.pt/propinas",
                "source_type": "html",
                "page_number": None,
            },
            {
                "index": 2,
                "title": "Regulamento de Propinas",
                "url": "https://estig.unipb.pt/regulamento.pdf",
                "source_type": "pdf",
                "page_number": 4,
            },
        ],
    }
    assert len(llm.generate_calls) == 1
    assert "<question>\nHow do I pay tuition fees?\n</question>" in llm.generate_calls[0][1]


def test_chat_returns_fallback_without_calling_llm_when_no_context_matches(
    seeded_db: Session,
) -> None:
    app, _, llm = _build_test_app(seeded_db)
    client = TestClient(app)

    en_res = client.post("/api/v1/chat", json={"question": "Who won the 2022 World Cup?"})
    pt_res = client.post("/api/v1/chat", json={"question": "Como fazer uma pizza em casa?"})

    assert en_res.status_code == 200
    assert en_res.json() == {"answer": NO_CONTEXT_FALLBACK_EN, "citations": []}
    assert pt_res.status_code == 200
    assert pt_res.json() == {"answer": NO_CONTEXT_FALLBACK_PT, "citations": []}
    assert llm.generate_calls == []


def test_chat_validates_input_limits_and_extra_fields(seeded_db: Session) -> None:
    app, _, _ = _build_test_app(seeded_db)
    client = TestClient(app)

    assert client.post("/api/v1/chat", json={"question": "   "}).status_code == 422
    assert client.post("/api/v1/chat", json={"question": "a" * 1001}).status_code == 422
    assert (
        client.post("/api/v1/chat", json={"question": "MFA?", "extra_field": True}).status_code
        == 422
    )


def test_chat_stream_emits_citations_deltas_and_done(seeded_db: Session) -> None:
    app, _, llm = _build_test_app(seeded_db)
    client = TestClient(app)

    response = client.post("/api/v1/chat/stream", json={"question": "How do I pay tuition fees?"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"

    events = _parse_sse_events(response.text)
    assert [name for name, _ in events] == ["citations", "delta", "delta", "done"]
    assert len(events[0][1]["citations"]) == 2
    assert events[1][1] == {"text": "You can pay "}
    assert events[2][1] == {"text": "tuition fees\nonline [1]."}
    assert events[3][1] == {}
    assert len(llm.stream_calls) == 1


def test_chat_stream_emits_fallback_when_no_context_matches(seeded_db: Session) -> None:
    app, _, llm = _build_test_app(seeded_db)
    client = TestClient(app)

    response = client.post("/api/v1/chat/stream", json={"question": "Who won the World Cup?"})

    assert response.status_code == 200
    assert _parse_sse_events(response.text) == [
        ("citations", {"citations": []}),
        ("delta", {"text": NO_CONTEXT_FALLBACK_EN}),
        ("done", {}),
    ]
    assert llm.stream_calls == []


def test_rate_limiter_enforces_per_ip_sliding_window(seeded_db: Session) -> None:
    now = 100.0
    limiter = SlidingWindowRateLimiter(
        max_requests=2,
        window_seconds=60.0,
        clock_fn=lambda: now,
    )
    app, _, _ = _build_test_app(seeded_db)
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    client = TestClient(app)

    headers_a = {"X-Forwarded-For": "203.0.113.10, 10.0.0.1"}
    headers_b = {"X-Forwarded-For": "203.0.113.99"}

    assert (
        client.post("/api/v1/chat", json={"question": "Propinas?"}, headers=headers_a).status_code
        == 200
    )
    now = 120.0
    assert (
        client.post("/api/v1/chat", json={"question": "Propinas?"}, headers=headers_a).status_code
        == 200
    )

    blocked = client.post("/api/v1/chat", json={"question": "Propinas?"}, headers=headers_a)
    assert blocked.status_code == 429
    assert blocked.headers["retry-after"] == "40"

    assert (
        client.post("/api/v1/chat", json={"question": "Propinas?"}, headers=headers_b).status_code
        == 200
    )

    now = 161.0
    assert (
        client.post("/api/v1/chat", json={"question": "Propinas?"}, headers=headers_a).status_code
        == 200
    )


def test_chat_maps_embedding_errors_to_429_and_502(seeded_db: Session) -> None:
    app_429, _, _ = _build_test_app(
        seeded_db,
        embedder=FakeTopicEmbedder(error=EmbeddingRateLimitError("quota")),
    )
    assert (
        TestClient(app_429)
        .post("/api/v1/chat", json={"question": "How do I pay tuition fees?"})
        .status_code
        == 429
    )

    app_502, _, _ = _build_test_app(
        seeded_db,
        embedder=FakeTopicEmbedder(error=EmbeddingError("down")),
    )
    assert (
        TestClient(app_502)
        .post("/api/v1/chat", json={"question": "How do I pay tuition fees?"})
        .status_code
        == 502
    )


def test_chat_maps_llm_errors_to_429_and_502(seeded_db: Session) -> None:
    app_429, _, _ = _build_test_app(
        seeded_db,
        llm=FakeLLM(error=LLMRateLimitError("quota")),
    )
    client_429 = TestClient(app_429)
    assert (
        client_429.post("/api/v1/chat", json={"question": "How do I pay tuition fees?"}).status_code
        == 429
    )
    assert (
        client_429.post(
            "/api/v1/chat/stream", json={"question": "How do I pay tuition fees?"}
        ).status_code
        == 429
    )

    app_502, _, _ = _build_test_app(
        seeded_db,
        llm=FakeLLM(error=LLMError("bad gateway")),
    )
    client_502 = TestClient(app_502)
    assert (
        client_502.post("/api/v1/chat", json={"question": "How do I pay tuition fees?"}).status_code
        == 502
    )
    assert (
        client_502.post(
            "/api/v1/chat/stream", json={"question": "How do I pay tuition fees?"}
        ).status_code
        == 502
    )


def test_chat_stream_emits_error_event_on_mid_stream_failure(seeded_db: Session) -> None:
    app, _, _ = _build_test_app(
        seeded_db,
        llm=FakeLLM(chunks=("Partial ",), mid_stream_error=LLMError("socket reset")),
    )
    response = TestClient(app).post(
        "/api/v1/chat/stream",
        json={"question": "How do I pay tuition fees?"},
    )
    assert response.status_code == 200
    events = _parse_sse_events(response.text)
    assert [name for name, _ in events] == ["citations", "delta", "error"]


def test_cors_preflight_and_lifespan_cleanup(seeded_db: Session) -> None:
    app, embedder, llm = _build_test_app(seeded_db)
    app.state.embedder = embedder
    app.state.llm = llm

    with TestClient(app) as client:
        allowed = client.options(
            "/api/v1/chat",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert allowed.headers.get("access-control-allow-origin") == "http://localhost:3000"

        disallowed = client.options(
            "/api/v1/chat",
            headers={
                "Origin": "https://evil.example.com",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert "access-control-allow-origin" not in disallowed.headers

        actual = client.post(
            "/api/v1/chat",
            json={"question": "How do I pay tuition fees?"},
            headers={"Origin": "http://localhost:3000"},
        )
        assert actual.headers.get("access-control-expose-headers") == "Retry-After"

    assert embedder.closed is True
    assert llm.closed is True


def test_chat_returns_503_when_api_key_missing(seeded_db: Session) -> None:
    unconfigured = Settings(_env_file=None, app_env="test", gemini_api_key="")
    app = create_app(unconfigured)
    app.dependency_overrides[get_settings] = lambda: unconfigured
    app.dependency_overrides[get_db] = lambda: seeded_db

    response = TestClient(app).post("/api/v1/chat", json={"question": "Propinas?"})
    assert response.status_code == 503
    assert response.json() == {"detail": "AI service is temporarily unavailable."}


def test_rate_limiter_blocks_spoofed_forwarded_for_and_prefers_cf_ip(seeded_db: Session) -> None:
    limiter = SlidingWindowRateLimiter(max_requests=1, window_seconds=60.0, clock_fn=lambda: 100.0)
    app, _, _ = _build_test_app(seeded_db)
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    client = TestClient(app)

    assert (
        client.post(
            "/api/v1/chat",
            json={"question": "Propinas?"},
            headers={"X-Forwarded-For": "1.1.1.1, 203.0.113.10"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/chat",
            json={"question": "Propinas?"},
            headers={"X-Forwarded-For": "9.9.9.9, 203.0.113.10"},
        ).status_code
        == 429
    )

    assert (
        client.post(
            "/api/v1/chat",
            json={"question": "Propinas?"},
            headers={"CF-Connecting-IP": "198.51.100.5", "X-Forwarded-For": "8.8.8.8"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/chat",
            json={"question": "Propinas?"},
            headers={"CF-Connecting-IP": "198.51.100.5", "X-Forwarded-For": "7.7.7.7"},
        ).status_code
        == 429
    )


def test_rate_limiter_bounds_tracked_keys_in_memory() -> None:
    limiter = SlidingWindowRateLimiter(
        max_requests=5,
        window_seconds=60.0,
        max_tracked_keys=3,
        clock_fn=lambda: 100.0,
    )
    for idx in range(5):
        allowed, _ = limiter.allow(f"198.51.100.{idx}")
        assert allowed is True

    assert len(limiter._hits) == 3
    assert "198.51.100.0" not in limiter._hits
    assert "198.51.100.4" in limiter._hits


def test_security_headers_and_payload_size_limit(seeded_db: Session) -> None:
    app, _, _ = _build_test_app(seeded_db)
    client = TestClient(app)

    ok_response = client.post("/api/v1/chat", json={"question": "Propinas?"})
    assert ok_response.status_code == 200
    assert ok_response.headers["x-content-type-options"] == "nosniff"
    assert ok_response.headers["x-frame-options"] == "DENY"
    assert ok_response.headers["referrer-policy"] == "no-referrer"
    assert "permissions-policy" in ok_response.headers

    oversized_body = b'{"question":"' + (b"a" * 20_000) + b'"}'
    too_large = client.post(
        "/api/v1/chat",
        content=oversized_body,
        headers={"Content-Type": "application/json"},
    )
    assert too_large.status_code == 413
    assert too_large.headers["x-content-type-options"] == "nosniff"


def test_production_hides_openapi_docs() -> None:
    prod_app = create_app(Settings(_env_file=None, app_env="production"))
    prod_client = TestClient(prod_app)
    assert prod_client.get("/docs").status_code == 404
    assert prod_client.get("/redoc").status_code == 404
    assert prod_client.get("/openapi.json").status_code == 404

    dev_app = create_app(Settings(_env_file=None, app_env="development"))
    dev_client = TestClient(dev_app)
    assert dev_client.get("/openapi.json").status_code == 200
