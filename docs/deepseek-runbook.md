# DeepSeek 端到端运行手册

本文档说明如何从一个 datasheet PDF 生成 KiCad 可用的 symbol 文件。

## 1. 安装

推荐在虚拟环境中安装：

```bash
cd /home/hubotao/Workspace/DatasheetReader
python -m venv .venv
source .venv/bin/activate
pip install -e ".[full]"
```

`full` 会安装：

- `PyMuPDF`：解析和渲染 PDF；
- `KiPart`：从 pin CSV 生成 `.kicad_sym`。

KiCad CLI 是外部程序。如果本机安装了 KiCad，`review` 阶段会尝试用 `kicad-cli` 导出 SVG。

## 2. 配置 DeepSeek

DeepSeek 使用 OpenAI-compatible Chat API。

```bash
export DEEPSEEK_API_KEY="你的 DeepSeek API Key"
export DEEPSEEK_MODEL="deepseek-chat"
export DEEPSEEK_BASE_URL="https://api.deepseek.com"
```

也可以通过命令行传入：

```bash
--deepseek-api-key "你的 key"
--deepseek-model deepseek-chat
--deepseek-base-url https://api.deepseek.com
```

## 3. 一键运行

```bash
PYTHONPATH=src python -m datasheetreader run /path/to/datasheet.pdf \
  --part YOUR_PART_NUMBER \
  --out output/YOUR_PART_NUMBER \
  --use-deepseek \
  --kicad-lib /path/to/kicad/footprints
```

如果暂时没有 KiCad footprint library，可以省略 `--kicad-lib`：

```bash
PYTHONPATH=src python -m datasheetreader run /path/to/datasheet.pdf \
  --part YOUR_PART_NUMBER \
  --out output/YOUR_PART_NUMBER \
  --use-deepseek
```

## 4. 分步运行

### 4.1 解析 PDF 并摘取证据页

```bash
PYTHONPATH=src python -m datasheetreader ingest /path/to/datasheet.pdf \
  --part YOUR_PART_NUMBER \
  --out output/YOUR_PART_NUMBER
```

输出：

- `page-index.jsonl`：每页文本、表格文本、角色和得分；
- `evidence/`：疑似 pin/package/mechanical/ordering 页面 PNG/PDF；
- `part.json`：初始 IR。

### 4.2 使用 DeepSeek 抽取引脚和封装信息

```bash
PYTHONPATH=src python -m datasheetreader extract output/YOUR_PART_NUMBER \
  --use-deepseek
```

输出：

- `deepseek-extraction.json`：DeepSeek 原始结构化结果；
- `part.json`：归一化后的 IR；
- `pins.csv`：人工可审核 pin 表。

### 4.3 生成 KiCad symbol

```bash
PYTHONPATH=src python -m datasheetreader generate-symbol output/YOUR_PART_NUMBER
```

输出：

- `pins.kipart.csv`；
- `symbol.kicad_sym`，前提是已安装 KiPart。

如果只想生成 KiPart CSV，不调用 KiPart：

```bash
PYTHONPATH=src python -m datasheetreader generate-symbol output/YOUR_PART_NUMBER --no-kipart
```

### 4.4 匹配已有 footprint

```bash
PYTHONPATH=src python -m datasheetreader match-footprint output/YOUR_PART_NUMBER \
  --kicad-lib /path/to/kicad/footprints
```

输出：

- `footprint_candidates.json`

### 4.5 生成审核报告

```bash
PYTHONPATH=src python -m datasheetreader review output/YOUR_PART_NUMBER
```

输出：

- `review-report.md`

## 5. 典型输出目录

```text
output/YOUR_PART_NUMBER/
  part.json
  page-index.jsonl
  deepseek-extraction.json
  pins.csv
  pins.kipart.csv
  symbol.kicad_sym
  footprint_candidates.json
  review-report.md
  evidence/
    page-003.png
    page-003.pdf
    page-010.png
    page-010.pdf
```

## 6. 正确性注意事项

生成出的 `.kicad_sym` 应视为“待审核结果”，不是免审核结果。

必须人工检查：

- `pins.csv` 中 pin number/name 是否和 datasheet 一致；
- NC/DNC/EP 是否正确；
- electrical type 是否合理；
- power/GND/GPIO 是否分组合理；
- footprint candidate 是否真的匹配封装；
- `review-report.md` 中所有 WARN/FAIL。

DeepSeek 抽取结果会保存在 `deepseek-extraction.json`，便于追踪模型输出和后续调试。
