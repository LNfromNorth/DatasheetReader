"""LLM integration layer.

Package structure:
  errors.py    — LLMError exception class
  parsing.py   — JSON content extraction & truncation diagnosis (provider-agnostic)
  client.py    — OpenAI-compatible HTTP client with retry & response_format fallback
  providers/   — model-specific configurations & prompts
    deepseek.py  — DeepSeek provider (config, prompts, extraction logic)

To add a new provider, see docs/llm-provider-guide.md.
"""

from .errors import LLMError
from .parsing import parse_json_content
from .client import LLMClient, make_llm_client

__all__ = ["LLMError", "parse_json_content", "LLMClient", "make_llm_client"]
