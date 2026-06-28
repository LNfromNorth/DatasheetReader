# LLM Provider Guide

## 架构概览

```
src/datasheetreader/llm/          ← LLM 集成层 (provider-agnostic)
├── __init__.py                   ← 公开 API: LLMError, parse_json_content, LLMClient, make_llm_client
├── errors.py                     ← LLMError 异常类
├── parsing.py                    ← JSON 提取、截断检测 (所有 provider 通用)
├── client.py                     ← OpenAI-compatible HTTP 客户端 (重试、response_format 回退)
└── providers/                    ← 模型特定配置 & prompt
    ├── __init__.py
    └── deepseek.py               ← DeepSeek provider 示例
```

**分层职责**：

| 层 | 文件 | 职责 |
|---|---|---|
| 通用解析 | `parsing.py` | `parse_json_content()` — 从任意 LLM 响应中提取 JSON 对象，含截断检测 |
| 通用通信 | `client.py` | `LLMClient` — HTTP 请求、重试、`response_format: json_object` 自动回退 |
| Provider | `providers/*.py` | 模型名、base URL、system/user prompt、响应后处理 |

## 已有 Provider: DeepSeek

**文件**: `src/datasheetreader/llm/providers/deepseek.py`

**导出函数**:
- `identify_targets_with_llm(work_dir, config, ...)` — 多 part/package 目标识别
- `extract_with_llm(work_dir, config, ...)` — 引脚/封装提取
- `filter_review_pages_with_llm(work_dir, config, ...)` — 页面筛选
- `normalize_electrical_type(value)` — 电气类型规范化

**向后兼容**: `src/datasheetreader/deepseek.py` 仍可用，会 re-export 到新位置。

## 如何添加新 Provider

### Step 1: 创建 provider 文件

在 `src/datasheetreader/llm/providers/` 下创建新文件，例如 `openai.py`:

```python
"""OpenAI provider for DatasheetReader."""
from __future__ import annotations

from pathlib import Path
from typing import Any
import json

from ...config import LLMProviderConfig
from ..client import make_llm_client
from ..errors import LLMError

# 1. 定义模型配置 (可选，也可复用 config.py 中的 LLMProviderConfig)
DEFAULT_MODEL = "gpt-4.1-mini"
DEFAULT_BASE_URL = "https://api.openai.com/v1"


# 2. 定义 prompt (每个 provider 可以有自己的 prompt 策略)
def _system_prompt() -> str:
    return "You extract KiCad symbol data from electronic component datasheets..."


def _user_prompt(part_name: str, pages: list[dict[str, Any]]) -> str:
    # Build the extraction prompt
    ...


# 3. 实现 extraction 入口
def extract_with_llm(
    work_dir: Path,
    config: LLMProviderConfig,
    api_key: str | None = None,
    max_pages: int = 16,
    max_chars: int = 45000,
    context_roles: list[str] | None = None,
    review_roles: list[str] | None = None,
) -> dict[str, Any]:
    """Extract pins/packages using this provider's LLM."""
    ir = load_ir(work_dir / "part.json")  # from ...models
    pages = _load_relevant_pages(work_dir, max_pages, max_chars, context_roles)
    client = make_llm_client(config, api_key=api_key)
    result = client.chat_json(_system_prompt(), _user_prompt(ir.part.mpn, pages))
    # Post-process result...
    return result


# 4. (可选) 实现 page filter 入口
def filter_review_pages_with_llm(
    work_dir: Path,
    config: LLMProviderConfig,
    api_key: str | None = None,
    review_roles: list[str] | None = None,
    top_pages: int = 16,
) -> list[int]:
    """Filter candidate pages using this provider's LLM."""
    ...

# 5. (可选) 实现 target preview 入口
def identify_targets_with_llm(
    work_dir: Path,
    config: LLMProviderConfig,
    api_key: str | None = None,
    max_pages: int = 12,
    max_chars: int = 30000,
) -> list[ComponentTarget]:
    """Identify selectable part/package/pin-count targets in a family datasheet."""
    ...
```

### Step 2: 注册 Provider 配置

在 `datasheetreader.config.json` 中添加新 provider:

```json
{
  "llm_providers": {
    "deepseek": { ... },
    "openai": {
      "provider_type": "openai_compatible",
      "base_url": "https://api.openai.com/v1",
      "api_key_env": "OPENAI_API_KEY",
      "model": "gpt-4.1-mini",
      "temperature": 0.0,
      "max_tokens": 65536,
      "timeout": 120,
      "max_retries": 2
    }
  }
}
```

### Step 3: 在 CLI 中集成

在 `src/datasheetreader/cli.py` 的 `_run_llm_extract()` 中，根据 provider name 路由到对应的 `extract_with_llm`:

```python
if provider_name == "openai":
    from .llm.providers.openai import extract_with_llm
else:
    from .llm.providers.deepseek import extract_with_llm
```

### 最小接口

一个新 provider 只需要实现一个函数：

```python
def extract_with_llm(work_dir: Path, config: LLMProviderConfig, **kwargs) -> dict[str, Any]:
    """必须：从 work_dir/part.json 读取 PartIR，调用 LLM，写回结果。"""
    ...
```

可选实现：
- `filter_review_pages_with_llm()` — LLM 辅助页面筛选
- `identify_targets_with_llm()` — 多目标 datasheet 的候选目标预览

通用层 (`client.py` / `parsing.py`) 已经处理了 HTTP 通信、重试、JSON 解析，provider 只需关注 prompt 和业务逻辑。

## 通用层 API

### `LLMClient(config, api_key=None)`

```python
from datasheetreader.llm import LLMClient

client = LLMClient(config)
result = client.chat_json(system_prompt, user_prompt)
# result is a dict parsed from the LLM's JSON response
```

特性：
- 自动重试 (指数退避)
- `response_format: json_object` 优先，不支持时自动回退
- JSON 截断检测和诊断日志
- 打印响应长度和 completion_tokens 到 stderr

### `parse_json_content(content: str) -> dict`

```python
from datasheetreader.llm import parse_json_content

result = parse_json_content(llm_response_text)
```

从任意文本中提取 JSON 对象 (含 markdown fence 处理、截断检测)。

## 参考

- DeepSeek provider 完整实现: `src/datasheetreader/llm/providers/deepseek.py`
- 代码分类总览: `code-classification.md`
