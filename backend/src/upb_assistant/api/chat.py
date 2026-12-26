import json
from collections.abc import Iterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from upb_assistant.api.rate_limit import SlidingWindowRateLimiter, get_client_ip
from upb_assistant.api.schemas import ChatRequest, ChatResponse, CitationResponse
from upb_assistant.config import Settings, get_settings
from upb_assistant.db.session import get_db
from upb_assistant.embeddings import (
    EmbeddingError,
    EmbeddingProvider,
    EmbeddingRateLimitError,
    create_embedding_provider,
)
from upb_assistant.llm import (
    LLMError,
    LLMProvider,
    LLMRateLimitError,
    build_no_context_fallback,
    build_rag_prompt,
    create_llm_provider,
)
from upb_assistant.retrieval import RetrievedChunk, retrieve_chunks

router = APIRouter(prefix="/api/v1", tags=["chat"])

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",
}


def get_embedding_provider(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> EmbeddingProvider:
    provider: EmbeddingProvider | None = getattr(request.app.state, "embedder", None)
    if provider is None:
        try:
            provider = create_embedding_provider(settings)
        except (ValueError, NotImplementedError) as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Embedding provider is not configured: {exc}",
            ) from exc
        request.app.state.embedder = provider
    return provider


def get_llm_provider(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> LLMProvider:
    provider: LLMProvider | None = getattr(request.app.state, "llm", None)
    if provider is None:
        try:
            provider = create_llm_provider(settings)
        except (ValueError, NotImplementedError) as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"LLM provider is not configured: {exc}",
            ) from exc
        request.app.state.llm = provider
    return provider


def get_rate_limiter(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> SlidingWindowRateLimiter:
    limiter: SlidingWindowRateLimiter | None = getattr(request.app.state, "rate_limiter", None)
    if limiter is None:
        limiter = SlidingWindowRateLimiter(
            max_requests=settings.rate_limit_requests,
            window_seconds=settings.rate_limit_window_seconds,
        )
        request.app.state.rate_limiter = limiter
    return limiter


def enforce_rate_limit(
    request: Request,
    limiter: Annotated[SlidingWindowRateLimiter, Depends(get_rate_limiter)],
) -> None:
    allowed, retry_after = limiter.allow(get_client_ip(request))
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please wait before sending more questions.",
            headers={"Retry-After": str(retry_after)},
        )


def _format_sse(event: str, data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: {event}\ndata: {payload}\n\n"


def _retrieve_or_raise(
    db: Session,
    question: str,
    embedder: EmbeddingProvider,
    settings: Settings,
) -> list[RetrievedChunk]:
    try:
        return retrieve_chunks(
            db,
            question,
            embedder,
            top_k=settings.retrieval_top_k,
            min_similarity=settings.retrieval_min_similarity,
        )
    except EmbeddingRateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Upstream AI rate limit exceeded. Please try again shortly.",
        ) from exc
    except EmbeddingError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Upstream embedding service failed.",
        ) from exc


def _start_stream(
    llm: LLMProvider,
    system_prompt: str,
    user_prompt: str,
) -> tuple[str, Iterator[str]]:
    token_iter = iter(llm.stream(system_prompt=system_prompt, user_prompt=user_prompt))
    try:
        first_piece = next(token_iter)
    except StopIteration as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Upstream LLM returned an empty stream.",
        ) from exc
    except LLMRateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Upstream AI rate limit exceeded. Please try again shortly.",
        ) from exc
    except LLMError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Upstream LLM service failed.",
        ) from exc
    return first_piece, token_iter


@router.post("/chat", response_model=ChatResponse, dependencies=[Depends(enforce_rate_limit)])
def chat(
    payload: ChatRequest,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    embedder: Annotated[EmbeddingProvider, Depends(get_embedding_provider)],
    llm: Annotated[LLMProvider, Depends(get_llm_provider)],
) -> ChatResponse:
    chunks = _retrieve_or_raise(db, payload.question, embedder, settings)
    if not chunks:
        return ChatResponse(
            answer=build_no_context_fallback(payload.question),
            citations=[],
        )

    rag_prompt = build_rag_prompt(payload.question, chunks)
    try:
        answer = llm.generate(
            system_prompt=rag_prompt.system_prompt,
            user_prompt=rag_prompt.user_prompt,
        )
    except LLMRateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Upstream AI rate limit exceeded. Please try again shortly.",
        ) from exc
    except LLMError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Upstream LLM service failed.",
        ) from exc

    citations = [CitationResponse.model_validate(item) for item in rag_prompt.citations]
    return ChatResponse(answer=answer, citations=citations)


@router.post("/chat/stream", dependencies=[Depends(enforce_rate_limit)])
def chat_stream(
    payload: ChatRequest,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    embedder: Annotated[EmbeddingProvider, Depends(get_embedding_provider)],
    llm: Annotated[LLMProvider, Depends(get_llm_provider)],
) -> StreamingResponse:
    chunks = _retrieve_or_raise(db, payload.question, embedder, settings)
    if not chunks:
        fallback = build_no_context_fallback(payload.question)

        def fallback_events() -> Iterator[str]:
            yield _format_sse("citations", {"citations": []})
            yield _format_sse("delta", {"text": fallback})
            yield _format_sse("done", {})

        return StreamingResponse(
            fallback_events(),
            media_type="text/event-stream",
            headers=SSE_HEADERS,
        )

    rag_prompt = build_rag_prompt(payload.question, chunks)
    first_piece, token_iter = _start_stream(
        llm,
        rag_prompt.system_prompt,
        rag_prompt.user_prompt,
    )
    citations = [
        CitationResponse.model_validate(item).model_dump() for item in rag_prompt.citations
    ]

    def stream_events() -> Iterator[str]:
        yield _format_sse("citations", {"citations": citations})
        yield _format_sse("delta", {"text": first_piece})
        try:
            for piece in token_iter:
                yield _format_sse("delta", {"text": piece})
        except LLMError:
            yield _format_sse("error", {"detail": "Stream interrupted by upstream LLM error."})
            return
        yield _format_sse("done", {})

    return StreamingResponse(
        stream_events(),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )
