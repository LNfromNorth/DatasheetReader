from __future__ import annotations

from typing import Any

import json
import re
import time
import urllib.error
import urllib.request

from .config import LLMProviderConfig


class LLMError(RuntimeError):
    pass


class OpenAICompatibleClient:
    def __init__(self, config: LLMProviderConfig, api_key: str | None = None):
        self.config = config
        self.api_key = config.resolved_api_key(api_key)
        if not self.api_key:
            raise LLMError(
                f"API key is required for provider '{config.name}'. "
                f"Set {config.api_key_env} or pass an explicit API key."
            )

    def chat_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        payload = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": self.config.temperature,
            "response_format": {"type": "json_object"},
        }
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
                return parse_json_content(content)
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
        raise LLMError(f"{self.config.name} request failed: {last_error}")


def make_llm_client(config: LLMProviderConfig, api_key: str | None = None) -> OpenAICompatibleClient:
    if config.provider_type != "openai_compatible":
        raise LLMError(f"Unsupported LLM provider_type: {config.provider_type}")
    return OpenAICompatibleClient(config, api_key=api_key)


def parse_json_content(content: str) -> dict[str, Any]:
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        pass
    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", content, re.S)
    if match:
        return json.loads(match.group(1))
    start = content.find("{")
    end = content.rfind("}")
    if start >= 0 and end > start:
        return json.loads(content[start : end + 1])
    raise LLMError("LLM response did not contain a JSON object.")
