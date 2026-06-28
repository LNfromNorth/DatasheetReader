"""Model-specific provider modules.

Each provider module should expose:
  - extract_with_llm(work_dir, config, ...)  — main extraction entry point
  - filter_review_pages_with_llm(work_dir, config, ...)  — page filter entry point

The provider is responsible for its own prompts and any model-specific
post-processing of LLM responses.
"""
