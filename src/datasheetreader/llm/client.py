"""OpenAI-compatible LLM client with response_format fallback.

This is the provider-agnostic HTTP layer. Providers supply configuration
(models, URLs, prompts); this client handles the API communication.
"""
from __future__ import annotations

from typing import Any

import json
import sys
import time
import urllib.error
import urllib.request

from ..config import LLMProviderConfig
from .errors import LLMError
from .parsing import _parse_json_content


class LLMClient:
    """OpenAI-compatible chat completions client.

    Handles:
    - API key resolution
    - Request/retry with exponential backoff
    - response_format: json_object with automatic fallback
    - JSON parsing with truncation diagnostics
    """

    def __init__(self, config: LLMProviderConfig, api_key: str | None = None):
        self.config = config
        self.api_key = config.resolved_api_key(api_key)
        if not self.api_key:
            raise LLMError(
                f"API key is required for provider '{config.name}'. "
                f"Set {config.api_key_env} or pass an explicit API key."
            )

    def chat_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        """Send a chat request and extract a JSON object from the response.

        Tries response_format: json_object first; falls back to no
        response_format if the model returns text instead.
        """
        return self._send_and_parse(system_prompt, user_prompt) or self._send_and_parse(
            system_prompt, user_prompt, use_response_format=False
        )

    def _send_and_parse(
        self,
        system_prompt: str,
        user_prompt: str,
        use_response_format: bool = True,
    ) -> dict[str, Any] | None:
        payload: dict[str, object] = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
        }
        if use_response_format and self.config.provider_type == "openai_compatible":
            payload["response_format"] = {"type": "json_object"}
        body = json.dumps(payload).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        url = f"{self.config.base_url.rstrip('/')}/chat/completions"
        last_error: Exception | None = None
        for attempt in range(self.config.max_retries + 1):
            request = urllib.request.Request(url, data=body, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(request, timeout=self.config.timeout) as response:
                    raw = response.read().decode("utf-8")
                data = json.loads(raw)
                content = data["choices"][0]["message"]["content"]
                usage = data.get("usage", {})
                print(
                    f"        LLM response: {len(content)} chars, "
                    f"completion_tokens={usage.get('completion_tokens', '?')}",
                    file=sys.stderr, flush=True,
                )
                result = _parse_json_content(content, self.config.max_tokens)
                return result
            except urllib.error.HTTPError as exc:
                last_error = exc
                if exc.code in {401, 403}:
                    raise LLMError(
                        f"{self.config.name} authorization failed with HTTP {exc.code}. "
                        "Check the API key and provider configuration."
                    ) from exc
                if attempt < self.config.max_retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
            except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as exc:
                last_error = exc
                if attempt < self.config.max_retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
            except LLMError:
                if not use_response_format:
                    raise
                return None
        raise LLMError(f"{self.config.name} request failed: {last_error}")


def make_llm_client(config: LLMProviderConfig, api_key: str | None = None) -> LLMClient:
    """Create an LLM client for the given provider configuration.

    Raises LLMError if the provider_type is unsupported.
    """
    if config.provider_type != "openai_compatible":
        raise LLMError(f"Unsupported LLM provider_type: {config.provider_type}")
    return LLMClient(config, api_key=api_key)
