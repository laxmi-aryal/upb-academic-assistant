import json
import time
from collections.abc import Callable, Iterator
from typing import Any, Self

import httpx

from upb_assistant.llm.base import LLMError, LLMRateLimitError

GEMINI_API_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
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


def _extract_text(body: Any, *, allow_empty: bool = False) -> str:
    if not isinstance(body, dict):
        raise LLMError("Gemini API returned an invalid response payload.")

    candidates = body.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        prompt_feedback = body.get("promptFeedback")
        if isinstance(prompt_feedback, dict) and prompt_feedback.get("blockReason"):
            reason = prompt_feedback["blockReason"]
            raise LLMError(f"Gemini blocked the prompt ({reason}).")
        if allow_empty:
            return ""
        raise LLMError("Gemini API returned no candidates.")

    first = candidates[0]
    content = first.get("content") if isinstance(first, dict) else None
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list):
        if allow_empty:
            return ""
        raise LLMError("Gemini API response did not include text parts.")

    text_parts: list[str] = []
    for part in parts:
        if not isinstance(part, dict):
            continue
        if part.get("thought") is True:
            continue
        text = part.get("text")
        if isinstance(text, str):
            text_parts.append(text)

    combined = "".join(text_parts)
    if not combined and not allow_empty:
        finish_reason = first.get("finishReason") if isinstance(first, dict) else None
        if finish_reason:
            raise LLMError(f"Gemini returned empty output (finishReason={finish_reason}).")
        raise LLMError("Gemini API returned empty text.")
    return combined


def _validate_generation_args(
    user_prompt: str,
    temperature: float,
    max_output_tokens: int,
) -> None:
    if not user_prompt.strip():
        raise ValueError("user_prompt must not be empty.")
    if not 0.0 <= temperature <= 2.0:
        raise ValueError("temperature must be between 0.0 and 2.0.")
    if max_output_tokens <= 0:
        raise ValueError("max_output_tokens must be positive.")


class GeminiLLMProvider:
    """Gemini REST chat provider supporting sync generation and SSE streaming."""

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "gemini-3.5-flash-lite",
        max_retries: int = 3,
        base_backoff_seconds: float = 1.0,
        timeout_seconds: float = 60.0,
        base_url: str = GEMINI_API_BASE_URL,
        client: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        cleaned_key = api_key.strip()
        if not cleaned_key:
            raise ValueError("Gemini API key must not be empty.")

        cleaned_model = model.removeprefix("models/").strip()
        if not cleaned_model:
            raise ValueError("Gemini chat model name must not be empty.")
        if max_retries < 0:
            raise ValueError("max_retries must be non-negative.")
        if base_backoff_seconds < 0:
            raise ValueError("base_backoff_seconds must be non-negative.")

        self._api_key = cleaned_key
        self._model = cleaned_model
        self._max_retries = max_retries
        self._base_backoff = base_backoff_seconds
        base = base_url.rstrip("/")
        self._generate_endpoint = f"{base}/models/{cleaned_model}:generateContent"
        self._stream_endpoint = f"{base}/models/{cleaned_model}:streamGenerateContent?alt=sse"
        self._sleep = sleep_fn
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=timeout_seconds)

    @property
    def model_name(self) -> str:
        return self._model

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _headers(self) -> dict[str, str]:
        return {
            "x-goog-api-key": self._api_key,
            "Content-Type": "application/json",
        }

    def _build_payload(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        max_output_tokens: int,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": user_prompt}],
                }
            ],
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_output_tokens,
            },
        }
        if system_prompt.strip():
            payload["systemInstruction"] = {
                "parts": [{"text": system_prompt}],
            }
        return payload

    def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        max_output_tokens: int = 1024,
    ) -> str:
        _validate_generation_args(user_prompt, temperature, max_output_tokens)
        payload = self._build_payload(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        )

        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.post(
                    self._generate_endpoint,
                    json=payload,
                    headers=self._headers(),
                )
            except httpx.HTTPError as exc:
                if attempt < self._max_retries:
                    self._sleep(self._base_backoff * (2**attempt))
                    continue
                raise LLMError(f"Gemini request failed: {exc}") from exc

            if response.status_code == 200:
                try:
                    body: Any = response.json()
                except ValueError as exc:
                    raise LLMError("Gemini API returned invalid JSON.") from exc
                return _extract_text(body, allow_empty=False)

            detail = _extract_error_detail(response)
            if response.status_code in RETRYABLE_STATUS_CODES:
                if attempt < self._max_retries:
                    self._sleep(_retry_delay(response, attempt, self._base_backoff))
                    continue
                if response.status_code == 429:
                    raise LLMRateLimitError(f"Gemini rate limit exceeded: {detail}")
                raise LLMError(f"Gemini API error ({response.status_code}): {detail}")

            raise LLMError(f"Gemini API error ({response.status_code}): {detail}")

        raise LLMError("Gemini request failed after retries.")

    def stream(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        max_output_tokens: int = 1024,
    ) -> Iterator[str]:
        _validate_generation_args(user_prompt, temperature, max_output_tokens)
        payload = self._build_payload(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        )
        return self._stream_chunks(payload)

    def _stream_chunks(self, payload: dict[str, Any]) -> Iterator[str]:
        for attempt in range(self._max_retries + 1):
            emitted_any = False
            try:
                with self._client.stream(
                    "POST",
                    self._stream_endpoint,
                    json=payload,
                    headers=self._headers(),
                ) as response:
                    if response.status_code != 200:
                        response.read()
                        detail = _extract_error_detail(response)
                        if response.status_code in RETRYABLE_STATUS_CODES:
                            if attempt < self._max_retries:
                                self._sleep(_retry_delay(response, attempt, self._base_backoff))
                                continue
                            if response.status_code == 429:
                                raise LLMRateLimitError(f"Gemini rate limit exceeded: {detail}")
                            raise LLMError(f"Gemini API error ({response.status_code}): {detail}")
                        raise LLMError(f"Gemini API error ({response.status_code}): {detail}")

                    for line in response.iter_lines():
                        if not line.startswith("data:"):
                            continue
                        raw_data = line[5:].strip()
                        if not raw_data or raw_data == "[DONE]":
                            continue
                        try:
                            chunk_body: Any = json.loads(raw_data)
                        except ValueError as exc:
                            raise LLMError("Gemini stream returned invalid JSON.") from exc

                        text = _extract_text(chunk_body, allow_empty=True)
                        if text:
                            emitted_any = True
                            yield text

                    if not emitted_any:
                        raise LLMError("Gemini stream returned empty text.")
                    return
            except httpx.HTTPError as exc:
                if not emitted_any and attempt < self._max_retries:
                    self._sleep(self._base_backoff * (2**attempt))
                    continue
                raise LLMError(f"Gemini stream request failed: {exc}") from exc

        raise LLMError("Gemini stream request failed after retries.")
