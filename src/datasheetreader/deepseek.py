"""DeepSeek provider — re-exports from llm.providers.deepseek.

For backward compatibility. New code should import from
datasheetreader.llm.providers.deepseek directly.
"""
from __future__ import annotations

from .llm.providers.deepseek import (
    extract_with_llm,
    extract_with_deepseek,
    filter_review_pages_with_llm,
    identify_targets_with_llm,
    normalize_electrical_type,
    DeepSeekConfig,
    DeepSeekError,
)

__all__ = [
    "extract_with_llm",
    "extract_with_deepseek",
    "filter_review_pages_with_llm",
    "identify_targets_with_llm",
    "normalize_electrical_type",
    "DeepSeekConfig",
    "DeepSeekError",
]
