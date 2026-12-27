import json

import httpx
import pytest

from upb_assistant.config import Settings
from upb_assistant.llm import (
    NO_CONTEXT_FALLBACK_EN,
    NO_CONTEXT_FALLBACK_PT,
    SYSTEM_PROMPT,
    GeminiLLMProvider,
    LLMError,
    LLMRateLimitError,
    build_no_context_fallback,
    build_rag_prompt,
    create_llm_provider,
    detect_question_language,
)
from upb_assistant.retrieval import RetrievedChunk


def _chunk(
    *,
    chunk_id: int,
    url: str,
    title: str,
    content: str,
    source_type: str = "html",
    language: str = "pt",
    page_number: int | None = None,
    score: float = 0.78,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        document_id=chunk_id,
        document_url=url,
        document_title=title,
        source_type=source_type,
        language=language,
        chunk_index=0,
        page_number=page_number,
        content=content,
        score=score,
    )


def test_build_rag_prompt_deduplicates_citations_and_preserves_pdf_pages() -> None:
    chunks = [
        _chunk(
            chunk_id=1,
            url="https://estig.unipb.pt/propinas",
            title="Propinas ESTiG",
            content="As propinas podem ser pagas em prestações mensais.",
        ),
        _chunk(
            chunk_id=2,
            url="https://estig.unipb.pt/propinas",
            title="Propinas ESTiG",
            content="As referências Multibanco estão no portal académico.",
        ),
        _chunk(
            chunk_id=3,
            url="https://estig.unipb.pt/regulamento.pdf",
            title="Regulamento Académico",
            source_type="pdf",
            page_number=3,
            content="O prazo limite de pagamento é definido anualmente.",
        ),
    ]

    rag_prompt = build_rag_prompt("How do I pay tuition fees?", chunks)

    assert rag_prompt.system_prompt == SYSTEM_PROMPT
    assert len(rag_prompt.citations) == 2
    assert rag_prompt.citations[0].index == 1
    assert rag_prompt.citations[0].url == "https://estig.unipb.pt/propinas"
    assert rag_prompt.citations[0].page_number is None
    assert rag_prompt.citations[1].index == 2
    assert rag_prompt.citations[1].url == "https://estig.unipb.pt/regulamento.pdf"
    assert rag_prompt.citations[1].page_number == 3

    assert "<context>" in rag_prompt.user_prompt
    assert "<question>\nHow do I pay tuition fees?\n</question>" in rag_prompt.user_prompt
    assert "Answer in English using only <context>" in rag_prompt.user_prompt
    assert rag_prompt.user_prompt.count("[1] Propinas ESTiG") == 2
    assert "[2] Regulamento Académico (p. 3)" in rag_prompt.user_prompt


def test_build_rag_prompt_rejects_blank_question_and_handles_empty_chunks() -> None:
    with pytest.raises(ValueError, match="Question"):
        build_rag_prompt("   ", [])

    rag_prompt = build_rag_prompt("Qual é o horário?", [])
    assert rag_prompt.citations == []
    assert "No relevant UPB sources found." in rag_prompt.user_prompt
    assert "Answer in Portuguese using only <context>" in rag_prompt.user_prompt


def test_no_context_fallback_matches_pt_and_en_question_language() -> None:
    assert detect_question_language("Como posso pagar as propinas?") == "pt"
    assert detect_question_language("Quem ganhou o Mundial de futebol?") == "pt"
    assert build_no_context_fallback("Quem ganhou o Mundial?") == NO_CONTEXT_FALLBACK_PT

    assert detect_question_language("Who won the 2022 World Cup?") == "en"
    assert detect_question_language("How do I setup MFA?") == "en"
    assert detect_question_language("Hi!") == "en"
    assert build_no_context_fallback("Who won the World Cup?") == NO_CONTEXT_FALLBACK_EN


def test_gemini_generate_payload_headers_and_skips_thought_parts() -> None:
    captured_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "Internal reasoning step...", "thought": True},
                                {"text": "You can pay tuition fees online [1]."},
                            ]
                        },
                        "finishReason": "STOP",
                    }
                ]
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = GeminiLLMProvider(
        api_key="secret-test-key",
        model="gemini-3.5-flash-lite",
        client=client,
    )

    answer = provider.generate(
        system_prompt="Answer using only UPB context.",
        user_prompt="How do I pay tuition?",
        temperature=0.1,
        max_output_tokens=256,
    )

    assert answer == "You can pay tuition fees online [1]."
    assert len(captured_requests) == 1
    req = captured_requests[0]
    assert req.method == "POST"
    assert req.url.path == "/v1beta/models/gemini-3.5-flash-lite:generateContent"
    assert "secret-test-key" not in str(req.url)
    assert req.headers["x-goog-api-key"] == "secret-test-key"

    body = json.loads(req.content)
    assert body == {
        "contents": [{"role": "user", "parts": [{"text": "How do I pay tuition?"}]}],
        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 256},
        "systemInstruction": {"parts": [{"text": "Answer using only UPB context."}]},
    }


def test_gemini_generate_retries_on_429_and_503_with_backoff() -> None:
    responses = [
        httpx.Response(
            429,
            headers={"Retry-After": "1.5"},
            json={"error": {"message": "Rate limited"}},
        ),
        httpx.Response(503, json={"error": {"message": "Service unavailable"}}),
        httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "Resposta UPB [1]."}]}}]},
        ),
    ]
    sleeps: list[float] = []

    client = httpx.Client(transport=httpx.MockTransport(lambda req: responses.pop(0)))
    provider = GeminiLLMProvider(
        api_key="test-key",
        max_retries=3,
        base_backoff_seconds=0.5,
        client=client,
        sleep_fn=sleeps.append,
    )

    result = provider.generate(system_prompt="System", user_prompt="Calendário?")

    assert result == "Resposta UPB [1]."
    assert sleeps == [1.5, 1.0]


def test_gemini_generate_raises_rate_limit_and_does_not_retry_400() -> None:
    attempts_429 = 0
    sleeps_429: list[float] = []

    def handler_429(request: httpx.Request) -> httpx.Response:
        nonlocal attempts_429
        attempts_429 += 1
        return httpx.Response(429, json={"error": {"message": "Quota exceeded"}})

    provider_429 = GeminiLLMProvider(
        api_key="test-key",
        max_retries=1,
        base_backoff_seconds=0.25,
        client=httpx.Client(transport=httpx.MockTransport(handler_429)),
        sleep_fn=sleeps_429.append,
    )
    with pytest.raises(LLMRateLimitError, match="Quota exceeded"):
        provider_429.generate(system_prompt="System", user_prompt="Propinas?")
    assert attempts_429 == 2
    assert sleeps_429 == [0.25]

    attempts_400 = 0
    sleeps_400: list[float] = []

    def handler_400(request: httpx.Request) -> httpx.Response:
        nonlocal attempts_400
        attempts_400 += 1
        return httpx.Response(400, json={"error": {"message": "API key not valid."}})

    provider_400 = GeminiLLMProvider(
        api_key="bad-key",
        max_retries=3,
        client=httpx.Client(transport=httpx.MockTransport(handler_400)),
        sleep_fn=sleeps_400.append,
    )
    with pytest.raises(LLMError, match="API key not valid."):
        provider_400.generate(system_prompt="System", user_prompt="Propinas?")
    assert attempts_400 == 1
    assert sleeps_400 == []


def test_gemini_generate_handles_blocked_or_empty_candidates() -> None:
    blocked_client = httpx.Client(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}})
        )
    )
    blocked_provider = GeminiLLMProvider(api_key="test-key", client=blocked_client)
    with pytest.raises(LLMError, match="SAFETY"):
        blocked_provider.generate(system_prompt="System", user_prompt="Test")

    thought_only_client = httpx.Client(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {"parts": [{"text": "thinking...", "thought": True}]},
                            "finishReason": "MAX_TOKENS",
                        }
                    ]
                },
            )
        )
    )
    thought_only_provider = GeminiLLMProvider(api_key="test-key", client=thought_only_client)
    with pytest.raises(LLMError, match="MAX_TOKENS"):
        thought_only_provider.generate(system_prompt="System", user_prompt="Test")


def test_gemini_stream_yields_sse_chunks_and_skips_thoughts() -> None:
    captured_urls: list[str] = []
    sse_payload = (
        'data: {"candidates": [{"content": {"parts": [{"text": "plan", "thought": true}]}}]}\n\n'
        'data: {"candidates": [{"content": {"parts": [{"text": "As propinas "}]}}]}\n\n'
        'data: {"candidates": [{"content": {"parts": [{"text": "são pagas online [1]."}]}}]}\n\n'
        'data: {"candidates": []}\n\n'
    ).encode()

    def handler(request: httpx.Request) -> httpx.Response:
        captured_urls.append(str(request.url))
        return httpx.Response(
            200,
            content=sse_payload,
            headers={"content-type": "text/event-stream"},
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = GeminiLLMProvider(api_key="test-key", model="gemini-3.5-flash-lite", client=client)

    chunks = list(provider.stream(system_prompt="System", user_prompt="Como pagar propinas?"))

    assert chunks == ["As propinas ", "são pagas online [1]."]
    assert captured_urls == [
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:streamGenerateContent?alt=sse"
    ]


def test_gemini_stream_retries_before_streaming_and_raises_on_empty_or_429() -> None:
    responses = [
        httpx.Response(503, json={"error": {"message": "Overloaded"}}),
        httpx.Response(
            200,
            content=b'data: {"candidates": [{"content": {"parts": [{"text": "OK"}]}}]}\n\n',
            headers={"content-type": "text/event-stream"},
        ),
    ]
    sleeps: list[float] = []
    provider = GeminiLLMProvider(
        api_key="test-key",
        max_retries=2,
        base_backoff_seconds=0.5,
        client=httpx.Client(transport=httpx.MockTransport(lambda req: responses.pop(0))),
        sleep_fn=sleeps.append,
    )
    assert list(provider.stream(system_prompt="System", user_prompt="Hello")) == ["OK"]
    assert sleeps == [0.5]

    rate_limited = GeminiLLMProvider(
        api_key="test-key",
        max_retries=1,
        base_backoff_seconds=0.1,
        client=httpx.Client(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(429, json={"error": {"message": "Too many requests"}})
            )
        ),
        sleep_fn=lambda _: None,
    )
    with pytest.raises(LLMRateLimitError, match="Too many requests"):
        list(rate_limited.stream(system_prompt="System", user_prompt="Hello"))

    thought_only_sse = (
        b'data: {"candidates": [{"content": {"parts": [{"text": "h", "thought": true}]}}]}\n\n'
    )

    empty_stream = GeminiLLMProvider(
        api_key="test-key",
        client=httpx.Client(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    200,
                    content=thought_only_sse,
                    headers={"content-type": "text/event-stream"},
                )
            )
        ),
    )
    with pytest.raises(LLMError, match="empty text"):
        list(empty_stream.stream(system_prompt="System", user_prompt="Hello"))


def test_gemini_validates_config_and_generation_args() -> None:
    with pytest.raises(ValueError, match="API key"):
        GeminiLLMProvider(api_key="   ")
    with pytest.raises(ValueError, match="model name"):
        GeminiLLMProvider(api_key="test-key", model="   ")
    with pytest.raises(ValueError, match="max_retries"):
        GeminiLLMProvider(api_key="test-key", max_retries=-1)

    client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200)))
    provider = GeminiLLMProvider(api_key="test-key", client=client)

    with pytest.raises(ValueError, match="user_prompt"):
        provider.generate(system_prompt="System", user_prompt="   ")
    with pytest.raises(ValueError, match="temperature"):
        provider.generate(system_prompt="System", user_prompt="Hi", temperature=2.5)
    with pytest.raises(ValueError, match="max_output_tokens"):
        provider.generate(system_prompt="System", user_prompt="Hi", max_output_tokens=0)

    # stream() should validate eagerly when called, before anyone iterates over it.
    with pytest.raises(ValueError, match="user_prompt"):
        provider.stream(system_prompt="System", user_prompt="   ")


def test_create_llm_provider_factory() -> None:
    gemini_settings = Settings(
        _env_file=None,
        llm_provider="gemini",
        gemini_api_key="test-key",
        gemini_chat_model="gemini-3.5-flash-lite",
    )
    provider = create_llm_provider(gemini_settings)
    assert isinstance(provider, GeminiLLMProvider)
    assert provider.model_name == "gemini-3.5-flash-lite"
    provider.close()

    ollama_settings = Settings(_env_file=None, llm_provider="ollama")
    with pytest.raises(NotImplementedError):
        create_llm_provider(ollama_settings)


def test_extract_citations_disambiguates_duplicate_titles() -> None:
    chunks = [
        _chunk(
            chunk_id=1,
            url="https://estig.unipb.pt/",
            title="ESTiG - Site ESTiG",
            content="Página inicial da ESTiG.",
        ),
        _chunk(
            chunk_id=2,
            url="https://estig.unipb.pt/en",
            title="ESTiG - Site ESTiG",
            content="ESTiG homepage in English.",
        ),
    ]

    rag_prompt = build_rag_prompt("What is ESTiG?", chunks)

    assert [item.title for item in rag_prompt.citations] == [
        "ESTiG - Site ESTiG",
        "ESTiG - Site ESTiG (/en)",
    ]
