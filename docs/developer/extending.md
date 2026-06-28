# 开发者扩展指南

本文面向希望维护代码、接入新的 EDA 后端或新的 LLM provider 的开发者。

## 1. 代码结构

```text
src/datasheetreader/
  cli.py                 CLI 和 pipeline 编排
  models.py              PartIR、ComponentTarget、Pin、PackageCandidate 等数据模型
  pdf_pipeline.py        PDF 页面分类、证据页导出
  extraction.py          本地启发式引脚抽取
  llm/                   LLM 通信、JSON 解析、provider 实现
  backend/               EDA 后端接口和具体实现
  symbol_decision.py     单 symbol / split symbol 决策
  symbol_policy.py       引脚类型、unit、side 的本地推断
```

核心数据流：

```text
PDF
  -> page-index.jsonl / evidence/
  -> PartIR(part, targets, selected_target, pins, packages)
  -> backend.generate_symbol()
  -> review-report.md / symbol.kicad_sym
```

## 2. 接入新的 EDA 后端

后端接口定义在 `src/datasheetreader/backend/base.py`。

一个新后端至少需要实现：

```python
from pathlib import Path

from datasheetreader.backend.base import Backend
from datasheetreader.config import SymbolLayoutConfig
from datasheetreader.models import PartIR


class MyBackend(Backend):
    name = "my_backend"

    def generate_symbol(
        self,
        ir: PartIR,
        work_dir: Path,
        layout: SymbolLayoutConfig,
        footprint: str = "",
    ) -> list[str]:
        # Write backend-specific symbol artifacts.
        return []
```

可选实现：

- `generate_pin_table()` - 生成后端专用引脚表。
- `generate_symbol_variants()` - 同时生成 single/split 等布局变体。
- `match_footprints()` - 匹配后端 footprint/library。
- `run_review()` - 运行后端专用检查并写 review report。

接入 CLI：

1. 在 `config.py` 中允许新的 `backend` 名称。
2. 在 `cli.py` 的 `_get_backend()` 中返回后端实例。
3. 添加 focused tests，至少覆盖 symbol 输出文件存在、警告行为和 review 行为。

KiCad 参考实现位于 `src/datasheetreader/backend/kicad/`。

## 3. 接入新的 LLM provider

LLM 通用层在 `src/datasheetreader/llm/`：

- `client.py` - OpenAI-compatible HTTP client。
- `parsing.py` - 从模型回复中提取 JSON。
- `errors.py` - `LLMError`。
- `providers/` - provider-specific prompt 和后处理。

一个 provider 通常实现：

```python
def identify_targets_with_llm(work_dir, config, api_key=None, max_pages=12, max_chars=30000):
    """识别多目标 datasheet 中的 part/package/pin-count 候选。"""


def filter_review_pages_with_llm(work_dir, config, api_key=None, review_roles=None, top_pages=16, target=None):
    """筛选真正值得人工审核和抽取的 evidence pages。"""


def extract_with_llm(work_dir, config, api_key=None, max_pages=16, max_chars=45000, context_roles=None, review_roles=None):
    """抽取 part、pins、packages、symbol_decision，并写回 part.json。"""
```

注册配置：

```json
{
  "llm_provider": "my_provider",
  "llm_providers": {
    "my_provider": {
      "provider_type": "openai_compatible",
      "base_url": "https://example.com/v1",
      "api_key_env": "MY_PROVIDER_API_KEY",
      "model": "my-model",
      "temperature": 0.0,
      "max_tokens": 65536,
      "timeout": 120,
      "max_retries": 2
    }
  }
}
```

如果 provider 兼容 OpenAI Chat Completions，优先复用 `make_llm_client()`，避免重复实现 HTTP/retry/JSON 解析。

## 4. 数据模型约束

- 不要把同一 datasheet 的不同封装/引脚数合并到一个 `PartIR.pins`。
- 多目标 datasheet 必须先写入 `PartIR.targets`，再通过 `selected_target` 约束 evidence 过滤和提取。
- 每个 pin/package 应尽量保留 `SourceRef.page` 和 `SourceRef.text`，方便 review。
- LLM 可以建议 `symbol_decision`，但本地 writer 仍需要做 side/layout 兜底。

## 5. 验证

```bash
python -m pytest
python -m compileall src
```

修改后端时，额外检查输出文件：

```bash
datasheetreader run path/to/datasheet.pdf --out output/manual-check --use-llm
```

修改 provider 时，至少验证：

- target preview 能生成 `targets.json`。
- selected target 能传入 page filter 和 extraction prompt。
- `part.json` 中 pins/packages 没有混入其它 target。
