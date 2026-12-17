from upb_assistant.config import Settings, get_settings
from upb_assistant.llm.base import LLMError, LLMProvider, LLMRateLimitError
from upb_assistant.llm.gemini import GeminiLLMProvider
from upb_assistant.llm.prompts import (
    NO_CONTEXT_FALLBACK_EN,
    NO_CONTEXT_FALLBACK_PT,
    SYSTEM_PROMPT,
    RagPrompt,
    SourceCitation,
    build_context_block,
    build_no_context_fallback,
    build_rag_prompt,
    detect_question_language,
    extract_citations,
)


def create_llm_provider(settings: Settings | None = None) -> LLMProvider:
    """Create the configured LLM provider from application settings."""
    current = settings or get_settings()
    if current.llm_provider == "gemini":
        return GeminiLLMProvider(
            api_key=current.gemini_api_key,
            model=current.gemini_chat_model,
        )
    raise NotImplementedError(f"LLM provider '{current.llm_provider}' is not implemented yet.")


__all__ = [
    "GeminiLLMProvider",
    "LLMError",
    "LLMProvider",
    "LLMRateLimitError",
    "NO_CONTEXT_FALLBACK_EN",
    "NO_CONTEXT_FALLBACK_PT",
    "RagPrompt",
    "SYSTEM_PROMPT",
    "SourceCitation",
    "build_context_block",
    "build_no_context_fallback",
    "build_rag_prompt",
    "create_llm_provider",
    "detect_question_language",
    "extract_citations",
]
