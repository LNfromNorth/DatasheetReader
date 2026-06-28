# DatasheetReader 实现设计

## 1. 设计结论

DatasheetReader 的第一阶段应实现为一个 **证据驱动的 KiCad symbol 生成系统**：

```text
PDF datasheet
  -> 证据页分类与摘取
  -> 引脚表和封装信息抽取
  -> 结构化 IR
  -> 人工可审核 pin table
  -> KiPart 生成 .kicad_sym
  -> 现有 KiCad footprint 匹配
  -> 自动审核报告
```

核心原则：

- AI 负责理解、抽取、归类和解释不确定性。
- 规则代码负责数据校验、格式转换和 KiCad 文件生成。
- 每个关键字段必须能追溯到 datasheet 页码和 bbox。
- symbol 是主目标；footprint 第一阶段只做推荐和一致性检查。
- 输出结果必须包含证据包，方便人工审核。

## 2. 技术栈

推荐使用 Python 作为后端和 CLI 主语言。

理由：

- PDF 处理生态成熟；
- KiPart 是 Python 工具；
- KiCad 相关脚本和库工具多为 Python；
- 适合做本地 CLI、批处理、后续 Web API；
- 便于接入 LLM、OCR、表格抽取、规则校验。

建议技术选型：

| 模块 | 推荐技术 | 用途 |
| --- | --- | --- |
| CLI | Typer 或 Click | 本地命令行入口 |
| 数据模型 | Pydantic | IR schema、校验、JSON 输出 |
| PDF 解析 | PyMuPDF | 页面渲染、文本块、words、bbox、裁剪、标注 |
| 表格抽取 | PyMuPDF table / pdfplumber / Camelot 可插拔 | pin table 和封装表抽取 |
| OCR 兜底 | Tesseract 或 PaddleOCR 可选 | 扫描 PDF 或图像表格 |
| LLM 接入 | OpenAI-compatible structured output adapter | 页面分类、pin 语义归类、字段纠错 |
| Symbol 后端 | KiPart | MVP 阶段 CSV 到 `.kicad_sym` |
| KiCad 校验 | kicad-cli | symbol export、ERC/DRC smoke test |
| KLC 校验 | kicad-library-utils | symbol/footprint 规范检查 |
| Frontend | React + TypeScript + Vite | 后续 review UI |
| 表格 UI | TanStack Table | pin table 编辑 |
| PDF 预览 | PDF.js | 证据页展示和 bbox 高亮 |

第一阶段可以只做 CLI，不需要立即做 Web UI。

## 3. 系统模块

建议目录结构：

```text
datasheetreader/
  cli.py
  config.py
  models/
    ir.py
    checks.py
  pdf/
    loader.py
    page_classifier.py
    table_extractor.py
    evidence_exporter.py
  extraction/
    pin_extractor.py
    package_extractor.py
    llm_client.py
    normalizer.py
  symbol/
    kipart_csv.py
    kipart_runner.py
    symbol_policy.py
  footprint/
    library_index.py
    matcher.py
    kicad_mod_parser.py
  review/
    validators.py
    report.py
    kicad_cli.py
  projects/
    bundle_writer.py
```

模块职责：

- `pdf/`：只负责读 PDF、分类页面、摘取页面和 crop。
- `extraction/`：从候选页中抽取 pin/package 信息，调用 LLM 或规则。
- `models/`：定义稳定 IR，不依赖 KiPart 或 KiCad 具体格式。
- `symbol/`：把 IR 转成 KiPart CSV，再调用 KiPart 生成 symbol。
- `footprint/`：索引已有 KiCad footprint，做候选匹配。
- `review/`：做自动检查，生成报告。
- `projects/`：把所有产物写成 review bundle。

## 4. 数据模型

IR 是系统核心。不要让上游 PDF 解析结果直接进入 KiPart，也不要让 LLM 直接写 `.kicad_sym`。

建议 `part.json` 顶层结构：

```json
{
  "part": {
    "mpn": "STM32F103C8T6",
    "manufacturer": "STMicroelectronics",
    "description": "ARM Cortex-M3 MCU",
    "datasheet": {
      "file": "stm32f103.pdf",
      "url": null,
      "revision": null
    }
  },
  "packages": [],
  "symbols": [],
  "evidence_pages": [],
  "checks": []
}
```

`Pin` 模型：

```json
{
  "number": "17",
  "name": "PA0-WKUP",
  "display_name": "PA0",
  "functions": ["PA0", "WKUP", "USART2_CTS", "ADC_IN0"],
  "electrical_type": "bidirectional",
  "unit": "GPIOA",
  "side": "left",
  "style": "line",
  "hidden": false,
  "description": "GPIO port A pin 0 / wakeup",
  "source": {
    "page": 45,
    "bbox": [72.1, 140.5, 520.2, 621.0],
    "kind": "pin_table",
    "text": "17 PA0-WKUP ..."
  },
  "confidence": 0.91,
  "warnings": []
}
```

`PackageCandidate` 模型：

```json
{
  "package_family": "LQFP",
  "pin_count": 64,
  "pitch_mm": 0.5,
  "body_size_mm": [10.0, 10.0],
  "lead_span_mm": [12.0, 12.0],
  "exposed_pad": false,
  "manufacturer_package_code": "LQFP64",
  "source": {
    "page": 121,
    "bbox": [55.0, 90.0, 540.0, 720.0],
    "kind": "mechanical_drawing"
  },
  "confidence": 0.84
}
```

`EvidencePage` 模型：

```json
{
  "page": 45,
  "roles": ["pin_table", "pin_description"],
  "score": 0.96,
  "text_excerpt": "Pinouts and pin description...",
  "image": "evidence/page-045.png",
  "pdf": "evidence/page-045.pdf"
}
```

## 5. PDF 处理方案

PDF 处理分三步：页面索引、页面分类、证据导出。

### 5.1 页面索引

对每一页生成：

- text blocks；
- words with bbox；
- page image；
- detected tables；
- image/vector drawing regions；
- keywords score。

缓存为：

```text
work/index/pages.jsonl
work/index/page-001.png
work/index/page-002.png
```

### 5.2 页面分类

先用规则打分：

- `pin_table`：出现 pin/function/description/terminal/signal 等词，且有表格结构。
- `pinout_diagram`：出现 pinout/pin configuration，且图形密度高。
- `mechanical_drawing`：出现 package/dimension/outline，且包含尺寸符号。
- `land_pattern`：出现 land pattern/recommended footprint/solder/paste。
- `ordering`：出现 ordering information/package code/part number。

再让 LLM 对 top-N 页面做结构化分类：

```json
{
  "page": 45,
  "roles": ["pin_table", "pin_description"],
  "reason": "Contains table columns Pin, Name, Type, Description",
  "confidence": 0.94
}
```

### 5.3 证据导出

导出：

- 整页 PNG；
- 整页 PDF；
- 表格区域 crop；
- 机械图 crop；
- 带 bbox 高亮的 review image。

最终 review bundle 应允许用户不打开原 PDF，也能看到所有绘制 symbol/footprint 推荐所需页面。

## 6. 引脚抽取方案

优先顺序：

1. 结构化表格抽取；
2. 基于坐标的文本行/列重建；
3. LLM 读取候选页文本和截图进行结构化抽取；
4. OCR 兜底；
5. 人工编辑 pin table。

抽取流程：

```text
candidate pin pages
  -> table candidates
  -> normalize columns
  -> detect pin number/name/function/type/description
  -> merge multi-page tables
  -> resolve package variants
  -> infer electrical_type/unit/side
  -> produce pins.csv + part.json
```

列名归一化示例：

| Datasheet 列名 | IR 字段 |
| --- | --- |
| Pin / No. / Terminal / Ball | `number` |
| Name / Signal / Symbol | `name` |
| Type / I/O / Direction | `electrical_type_raw` |
| Function / Description | `description` |
| Package / LQFP / QFN / BGA | `package_variant` |

电气类型推断策略：

- `VDD`, `VCC`, `AVDD`, `VBAT` -> `power_in`
- `GND`, `VSS`, `AGND` -> `power_in` 或项目策略中的 ground type
- `NC`, `DNC` -> `no_connect`
- `GPIO`, `IO`, `I/O` -> `bidirectional`
- `RESET`, `BOOT`, `EN`, `CS`, `CLK input` -> `input`
- `TX`, `MISO`, `OUT`, `INT` -> `output`
- `crystal`, `analog`, `passive`, `resistor`, `sense` -> 保守映射，必要时 warning

任何推断类型都应记录 `confidence` 和 `warning`，不能伪装为 datasheet 明确结论。

## 7. Symbol 生成方案

MVP 使用 KiPart：

```text
part.json
  -> symbol_policy
  -> pins.kipart.csv
  -> kipart
  -> symbol.kicad_sym
```

`symbol_policy` 负责：

- 按功能分 unit；
- 选择 pin side；
- 选择 electrical type；
- 设置 hidden/style；
- 设置 Reference/Value/Footprint/Datasheet/Description/Filters；
- 处理 NC、EP、power pin；
- 生成 KiPart CSV。

KiPart CSV 生成示例：

```csv
STM32F103C8T6
Reference:,U
Value:,STM32F103C8T6
Footprint:,Package_QFP:LQFP-48_7x7mm_P0.5mm
Datasheet:,stm32f103.pdf
Description:,ARM Cortex-M3 MCU
Filters:,LQFP*48*P0.5*

Pin,Unit,Type,Name,Side,Style,Hidden
1,Power,power_in,VBAT,top,line,
2,GPIOA,bidirectional,PC13,left,line,
3,GPIOA,bidirectional,PC14,left,line,
47,Power,power_in,VSS,bottom,line,
48,Power,power_in,VDD,top,line,
```

命令：

```bash
kipart pins.kipart.csv -o symbol.kicad_sym -w
```

中长期保留直接 `.kicad_sym` writer：

- KiPart 作为 MVP 和兼容后端；
- 直接 writer 用于更精细布局、KiCad 10 pin stack、特殊 symbol 和更强 KLC 控制；
- 两个后端共用同一个 IR。

## 8. Footprint 匹配方案

footprint 不默认生成，先索引已有库：

```text
KiCad official footprints
user footprint libraries
  -> library index
  -> package metadata
  -> ranked candidates
```

索引字段：

- footprint library name；
- footprint name；
- pad count；
- pad type；
- package family；
- pitch；
- body size；
- exposed pad；
- 3D model presence；
- path。

匹配步骤：

1. 从 datasheet 抽取 package family、pin count、pitch、body size。
2. 从 KiCad footprint 名称和 `.kicad_mod` pad geometry 中提取 metadata。
3. 先硬过滤 pin count/package family。
4. 再按 pitch/body/exposed pad 打分。
5. 输出 ranked candidates 和差异说明。

输出示例：

```json
[
  {
    "footprint": "Package_QFP:LQFP-48_7x7mm_P0.5mm",
    "score": 0.96,
    "matches": ["pin_count", "family", "pitch", "body_size"],
    "warnings": []
  },
  {
    "footprint": "Package_QFP:TQFP-48_7x7mm_P0.5mm",
    "score": 0.78,
    "matches": ["pin_count", "pitch", "body_size"],
    "warnings": ["package family differs: datasheet LQFP vs footprint TQFP"]
  }
]
```

## 9. 审核与报告

审核输出统一写入 `review-report.md`。

检查分级：

- `PASS`：明确通过。
- `WARN`：可继续，但需要人工确认。
- `FAIL`：不能生成最终 symbol 或不能推荐 footprint。

数据检查：

- pin count 是否一致；
- pin number 是否重复；
- 是否存在缺失 pin；
- 每个 pin 是否有 evidence；
- 低置信度字段数量；
- package variant 是否混淆。

Symbol 检查：

- KiPart 是否成功；
- `.kicad_sym` 是否存在；
- `kicad-cli sym export svg` 是否成功；
- symbol pin count 是否与 IR 一致；
- KLC helper scripts 是否通过。

Footprint 检查：

- 是否找到候选 footprint；
- top candidate 是否 exact match；
- pad count 是否一致；
- exposed pad 是否一致；
- footprint filter 是否能匹配。

报告示例：

```text
# Review Report

## Summary

PASS Generated symbol.kicad_sym
PASS Extracted 48 pins
WARN 7 pin electrical types inferred from names
WARN Footprint candidate differs in package family label

## Evidence

- Pin table: evidence/page-045.png
- Package drawing: evidence/page-121.png
- Ordering information: evidence/page-008.png
```

## 10. CLI 设计

MVP CLI：

```bash
datasheetreader init-config
datasheetreader ingest datasheet.pdf --out work/my_part
datasheetreader extract work/my_part
datasheetreader generate-symbol work/my_part
datasheetreader match-footprint work/my_part --kicad-lib ~/.local/share/kicad/10.0/footprints
datasheetreader review work/my_part
datasheetreader bundle work/my_part --out output/MY_PART
```

便捷一键命令：

```bash
datasheetreader run datasheet.pdf --part STM32F103C8T6 --out output/STM32F103C8T6
```

推荐输出目录：

```text
output/STM32F103C8T6/
  part.json
  pins.csv
  pins.kipart.csv
  symbol.kicad_sym
  symbol.svg
  footprint_candidates.json
  review-report.md
  evidence/
    page-008.png
    page-045.png
    page-121.png
    crop-pin-table-045-01.png
```

## 11. Review UI 设计

Web UI 可以在 CLI 稳定后实现。建议用 React + TypeScript。

首屏不做营销页，直接进入工作台：

```text
┌──────────────────────────┬─────────────────────────────┐
│ PDF evidence viewer      │ Pin table editor            │
│ - page thumbnails        │ - pin number                │
│ - bbox highlight         │ - name                      │
│ - crop preview           │ - type/unit/side            │
│                          │ - confidence/warnings       │
├──────────────────────────┴─────────────────────────────┤
│ Symbol preview | Footprint candidates | Review report   │
└────────────────────────────────────────────────────────┘
```

关键交互：

- 点击 pin row，高亮 PDF bbox；
- 修改 pin type/unit/side 后重新生成 symbol preview；
- 低置信度字段用状态标记；
- footprint 候选显示匹配项和差异；
- report 中的 warning 能跳转到对应 pin 或 evidence page。

## 12. MVP 实施顺序

### 阶段 1：离线 CLI 证据包

目标：输入 PDF，输出相关页面和初步 `part.json`。

实现：

- PyMuPDF 页面索引；
- 规则页面分类；
- evidence PNG/PDF/crop 导出；
- `evidence_pages` JSON。

验收：

- 对 5 份不同厂商 datasheet 能找出 pin table 和 mechanical drawing 页；
- 输出证据页可人工打开检查。

### 阶段 2：Pin table 抽取

目标：输出可审核 `pins.csv`。

实现：

- 表格抽取；
- 列归一化；
- 多页表合并；
- LLM 结构化兜底；
- source bbox 记录。

验收：

- pin count 正确；
- 每个 pin 有 page/bbox；
- 不确定字段产生 warning。

### 阶段 3：KiPart symbol 生成

目标：输出 `.kicad_sym` 和 `symbol.svg`。

实现：

- IR -> KiPart CSV；
- KiPart runner；
- KiCad CLI SVG export；
- symbol checks。

验收：

- KiPart 成功生成；
- KiCad 能加载或导出；
- pin count 与 IR 一致。

### 阶段 4：Footprint 匹配

目标：推荐现有 KiCad footprint。

实现：

- footprint library index；
- `.kicad_mod` pad count/parser；
- package metadata matcher；
- candidate report。

验收：

- 标准 QFP/SOIC/QFN/SOT 能推荐合理候选；
- 差异能在报告中解释。

### 阶段 5：Review UI

目标：人工审核效率提升。

实现：

- PDF.js evidence viewer；
- pin table editor；
- symbol preview；
- report/candidate panels。

验收：

- 用户能从 evidence 跳到 pin row；
- 编辑 pin table 后能重新生成 symbol；
- warning 可定位。

## 13. 风险与处理

| 风险 | 处理方式 |
| --- | --- |
| PDF 表格抽取失败 | 多抽取器策略 + LLM 兜底 + 人工 CSV 编辑 |
| 多 package variant 混淆 | package-aware pin table，variant 不同则强制拆分 |
| electrical type 推断错误 | 标记为 inferred，低置信度 warning，人工确认 |
| KiPart 输出风格不符合 KiCad 10/KLC | 保留直接 `.kicad_sym` writer 作为后续后端 |
| footprint 误匹配 | 使用硬过滤 + 差异报告，不自动确认 |
| 扫描版 PDF | OCR 可选依赖，不作为 MVP 阻塞项 |
| 复杂 BGA/FPGA | 先作为高级场景，MVP 以 QFP/QFN/SOIC/SOT/连接器为主 |

## 14. 不做事项

MVP 明确不做：

- 不直接让 LLM 生成 `.kicad_sym`；
- 不默认生成自定义 footprint；
- 不承诺全自动无人工审核；
- 不优先支持所有 BGA/FPGA 超大器件；
- 不把 KiCad 官方库检查结果当成唯一正确性证明。

## 15. 与 `design-goals.md` 的关系

`design-goals.md` 定义产品目标、需求来源和总体路线。

本文档定义工程实现方案，包括：

- 技术栈；
- 模块边界；
- IR schema；
- PDF 证据抽取；
- KiPart symbol 生成；
- footprint 匹配；
- 自动审核；
- CLI/UI；
- MVP 实施顺序。
