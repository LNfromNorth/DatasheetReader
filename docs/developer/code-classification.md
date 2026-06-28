# DatasheetReader 代码分类与架构说明

## 当前架构

```
datasheetreader.config.json  ← 用户配置: LLM provider、KiCad 后端、证据页面、符号布局
run_datasheet.sh             ← 一键运行脚本，支持 DEEPSEEK_MODEL 覆盖
src/datasheetreader/
├── cli.py                   ← CLI 入口与 6 阶段 pipeline 编排
├── config.py                ← AppConfig / LLMProviderConfig / SymbolLayoutConfig / EvidenceConfig
├── models.py                ← PartIR、ComponentTarget、Pin、PackageCandidate、EvidencePage、SymbolDecision
├── pdf_pipeline.py          ← PDF 摄取、页面分类、证据页导出，含中文数据手册关键词识别
├── extraction.py            ← 本地启发式引脚提取
├── llm/                     ← provider-agnostic LLM 通信与解析层
│   ├── client.py            ← OpenAI-compatible HTTP client、重试、response_format 回退
│   ├── parsing.py           ← LLM JSON 提取与截断诊断
│   ├── errors.py            ← LLMError
│   └── providers/deepseek.py← DeepSeek prompt、目标识别、引脚/封装提取、AI 证据页过滤
├── backend/                 ← EDA 后端抽象
│   ├── base.py              ← Backend 接口
│   └── kicad/               ← KiCad 参考后端: symbol、writer、footprint、review
├── deepseek.py              ← 兼容层，re-export DeepSeek provider
├── symbol.py                ← 兼容层，re-export KiCad symbol helper
├── kicad_symbol_writer.py   ← 兼容层，re-export KiCad writer
├── footprint.py             ← 兼容层，re-export KiCad footprint matcher
├── review.py                ← 兼容层，转调 KiCadBackend review
├── symbol_decision.py       ← 符号拆分决策: 配置 > AI > 启发式
├── symbol_policy.py         ← 引脚类型、unit、side 的本地推断策略
├── bundle.py                ← 输出捆绑
└── pipeline_log.py          ← JSONL pipeline log 与 Markdown report
```

## Pipeline 阶段

| 阶段 | 入口 | 主要输出 | AI 使用 |
|---|---|---|---|
| 1. PDF 摄取 | `pdf_pipeline.ingest_pdf()` | `page-index.jsonl`, `part.json`, `evidence/` | 可选: run 命令会用 LLM 再过滤证据页 |
| 1a. 目标预览 | `datasheetreader targets` / `identify_targets_with_llm()` | `targets.json`, `part.json.targets` | 是 |
| 2. 引脚/封装提取 | `extraction.extract()` 或 `llm.providers.deepseek.extract_with_llm()` | `part.json`, `pins.csv`, `*-extraction.json` | `--use-llm` / `--use-deepseek` 启用 |
| 3. 符号布局决策 | `symbol_decision.decide_symbol_layout()` | `symbol-decision.json` | 优先采用 LLM 返回的 `symbol_decision` |
| 4. KiCad 符号生成 | `KiCadBackend.generate_symbol*()` | `pins.kipart.csv`, `symbol.kicad_sym`, variant symbols | 否 |
| 5. 封装匹配 | `KiCadBackend.match_footprints()` | `footprint_candidates.json` | 否 |
| 6. 审查 | `KiCadBackend.run_review()` | `review-report.md`, optional SVG | 否 |

## 这批 DeepSeek 相关修改

- LLM 通信从单文件 `llm.py` 拆分为 `src/datasheetreader/llm/` 包，保留 `LLMError`、`parse_json_content`、`LLMClient` 和 `make_llm_client` 公开 API。
- DeepSeek 业务逻辑迁移到 `src/datasheetreader/llm/providers/deepseek.py`，旧 `src/datasheetreader/deepseek.py` 只做向后兼容导出。
- 新增 `filter_review_pages_with_llm()`，在关键词分类后用 LLM 严格筛掉目录页、订购页、误命中页，再通过 `export_filtered_evidence()` 重新导出证据图/PDF。
- 新增 `identify_targets_with_llm()` 和 `ComponentTarget`，支持先列出同一 datasheet 中的 part/package/pin-count 候选，再按 `--target` / `--package` / `--pin-count` 约束 evidence 过滤与引脚提取。
- DeepSeek prompt 强化符号拆分约束，要求按数据手册中的功能块合并，避免按信号名过度拆分。
- 配置支持 provider `max_tokens`，默认 DeepSeek 与 OpenAI-compatible 配置都设为 `65536`。
- `run_datasheet.sh` 支持通过 `DEEPSEEK_MODEL` 环境变量覆盖模型。

## KiCad 后端化修改

- 新增 `Backend` 抽象接口，隔离 pin table、symbol generation、footprint matching、review checks。
- 新增 `KiCadBackend` 作为参考后端，整合 KiPart CSV、内部 KiCad S-expression writer、封装匹配、审查报告与 SVG 导出。
- `symbol.py`、`kicad_symbol_writer.py`、`footprint.py`、`review.py` 保留为兼容导出层，减少旧调用方破坏面。
- AI 决策为来源时会生成主符号和相反布局 variant，便于比较单 unit 与 split unit 输出。
- split unit 生成时会在每个 unit 内重新分配 side：电源上/下，输入左，输出右，双向/无明确方向信号左右平衡，避免所有引脚挤在同一侧。

## 页面分类与证据改进

- `pdf_pipeline.py` 增加中文关键词和中文目录、引脚定义、引脚描述、封装/焊盘页面识别。
- evidence 角色仍限制在 pin assignment、pin description、pinout/package reference、mechanical drawing、land pattern 这些人工审查真正需要的页面。

## 文档

- `docs/developer/llm-provider-guide.md` 说明 LLM 分层、DeepSeek provider 入口和添加新 provider 的最小接口。
- `docs/user/multi-target-datasheets.md` 说明多目标 datasheet 的两阶段工作流。
