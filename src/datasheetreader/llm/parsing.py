"""JSON content parsing and diagnostics for LLM responses.

These functions are provider-agnostic: they work with any LLM that returns
JSON (with or without markdown fences).
"""
from __future__ import annotations

from typing import Any

import json
import re


def parse_json_content(content: str) -> dict[str, Any]:
    """Public entry point for parsing LLM response content into a JSON dict."""
    return _parse_json_content(content, max_tokens=16384)


def _parse_json_content(content: str, max_tokens: int = 16384) -> dict[str, Any]:
    """Parse an LLM response into a JSON dict, with diagnostics for truncation."""
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        pass
    json_text = _extract_first_json_object(content)
    if json_text is not None:
        try:
            return json.loads(json_text)
        except json.JSONDecodeError as exc:
            preview = content[:500].replace("\n", "\\n")
            _diagnose_truncation(content, exc)
            from .errors import LLMError
            raise LLMError(
                f"Extracted JSON could not be parsed (may be truncated). "
                f"Try increasing max_tokens (current: {max_tokens}). "
                f"JSON error: {exc}. Response preview: {preview}"
            ) from exc
    preview = content[:500].replace("\n", "\\n")
    if _looks_truncated(content):
        from .errors import LLMError
        raise LLMError(
            f"LLM response appears truncated (ends mid-JSON). "
            f"Try increasing max_tokens (current: {max_tokens}). "
            f"Response preview: {preview}"
        )
    from .errors import LLMError
    raise LLMError(f"LLM response did not contain a JSON object. Response preview: {preview}")


def _extract_first_json_object(text: str) -> str | None:
    """Extract the first complete JSON object from text by balancing braces."""
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_string = False
    escaped = False
    for i in range(start, len(text)):
        char = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return None


def _looks_truncated(content: str) -> bool:
    """Heuristic: does the content appear to end mid-JSON?"""
    stripped = content.rstrip()
    if stripped.endswith(("{", "[", ":", ",", '"')):
        return True
    return stripped.rfind("{") > stripped.rfind("}")


def _diagnose_truncation(content: str, exc: json.JSONDecodeError) -> None:
    """Log diagnostic information about a potentially truncated JSON response."""
    pos = exc.pos
    content_len = len(content)
    context_start = max(0, pos - 60)
    context_end = min(content_len, pos + 60)
    snippet = content[context_start:context_end].replace("\n", "\\n")
    print(
        f"WARN JSON parsing failed at byte {pos} of {content_len}. "
        f"Context near failure: ...{snippet}...",
        flush=True,
    )
