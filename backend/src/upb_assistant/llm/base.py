from collections.abc import Iterator
from typing import Protocol


class LLMError(Exception):
    """Raised when an LLM request fails or returns invalid data."""


class LLMRateLimitError(LLMError):
    """Raised when the LLM provider rate-limits requests after retries."""


class LLMProvider(Protocol):
    @property
    def model_name(self) -> str: ...

    def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        max_output_tokens: int = 1024,
    ) -> str: ...

    def stream(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        max_output_tokens: int = 1024,
    ) -> Iterator[str]: ...
