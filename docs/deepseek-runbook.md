# DeepSeek 端到端运行手册

本文档说明如何从一个 datasheet PDF 生成 KiCad 可用的 symbol 文件。

## 1. 安装

推荐在虚拟环境中安装：

```bash
cd /home/hubotao/Workspace/DatasheetReader
/home/hubotao/.pyenv/versions/3.12.9/bin/python -m venv .venv
source .venv/bin/activate
pip install -e ".[full]"
```

`full` 会安装：

- `PyMuPDF`：解析和渲染 PDF；
- `KiPart`：从 pin CSV 生成 `.kicad_sym`。

KiPart 依赖 `pandas`，而 `pandas` 需要 Python 的 `_ctypes` 模块。若看到：

```text
ModuleNotFoundError: No module named '_ctypes'
```

说明当前 Python 构建不完整。请换用带 `_ctypes` 的 Python，例如本机验证通过的 `3.12.9`。检查命令：

```bash
.venv/bin/python - <<'PY'
import _ctypes, pandas, kipart
print("KiPart environment OK")
PY
```

KiCad CLI 是外部程序。如果本机安装了 KiCad，`review` 阶段会尝试用 `kicad-cli` 导出 SVG。

## 2. 默认配置

项目根目录提供了默认配置文件：

- `datasheetreader.config.json`：配置 LLM provider、模型、KiCad footprint library 路径、symbol 分块和 pin 名称显示策略；
- `.env.example`：环境变量模板。复制为 `.env` 后填入真实 key。

最常用的配置项：

```json
{
  "llm_provider": "deepseek",
  "kicad_footprint_libraries": ["/usr/share/kicad/footprints"],
  "symbol_layout": {
    "mode": "auto",
    "ai_decision": true,
    "single_unit_pin_limit": 64,
    "split_pin_threshold": 96,
    "split_units": true,
    "pin_name_mode": "full"
  },
  "evidence": {
    "review_roles": [
      "pin_assignment",
      "pin_description",
      "pinout_diagram",
      "package_reference",
      "mechanical_drawing",
      "land_pattern"
    ],
    "ai_context_roles": [
      "pin_assignment",
      "pin_description",
      "pinout_diagram",
      "package_reference",
      "mechanical_drawing",
      "land_pattern",
      "ordering",
      "table_of_contents"
    ],
    "top_review_pages": 16,
    "top_ai_pages": 16
  }
}
```

DeepSeek API key 推荐放在 `.env` 中，不要写入 git：

```bash
cp .env.example .env
# 编辑 .env：
# DEEPSEEK_API_KEY=你的 DeepSeek API Key
```

默认配置包含两个 OpenAI-compatible provider：`deepseek` 和 `openai`。如需切换 provider，修改 `datasheetreader.config.json` 的 `llm_provider`、`base_url`、`api_key_env` 和 `model`。

也可以用命令行生成一份新配置：

```bash
PYTHONPATH=src python -m datasheetreader init-config --out datasheetreader.config.json
```

命令行仍然支持临时覆盖：

```bash
--use-llm
--llm-provider deepseek
--api-key "你的 key"
```

兼容旧参数：

```bash
--use-deepseek
--deepseek-api-key "你的 key"
--deepseek-model deepseek-chat
--deepseek-base-url https://api.deepseek.com
```

配置文件中的 `symbol_layout` 可控制 fallback symbol writer 的布局：

```json
{
  "symbol_layout": {
    "pin_spacing_mm": 3.81,
    "pin_length_mm": 5.08,
    "max_pins_per_side": 32,
    "font_size_mm": 1.0,
    "split_units": true,
    "pin_name_mode": "full"
  }
}
```

大引脚器件如果出现 pin 名称拥挤，可以增大 `pin_spacing_mm` 或减小 `max_pins_per_side`。

`pin_name_mode` 控制最终 symbol 的 pin 名称：

- `full`：默认值，显示完整多功能名称，例如 `GPIO02/RG2_TXD2/M2M_TXD2/M2P_RXD2/UART_TX`。
- `primary`：只显示 `/` 前的主名称，例如 `GPIO02`，更紧凑但需要对照 datasheet。

对 MCU、SoC、交换芯片等多复用 pin 器件，建议使用 `full`。

`symbol_layout.mode` 控制分块策略：

- `auto`：默认。优先采用 AI 的 `symbol_decision`，没有 AI 时使用本地指标；
- `single`：强制生成单 unit symbol；
- `split`：强制按 unit 生成多 part symbol。

`auto` 模式下的判断指标包括：

- pin 数较少，例如 ESP32 这类 48-pin 器件，且侧边密度可读时优先单 unit；
- pin 数超过 `split_pin_threshold` 时拆分；
- 单侧 pin 数超过 `max_pins_per_side` 时拆分；
- datasheet/AI 明确识别出独立功能区，并且拆分有利于原理图布局时拆分。

`evidence.review_roles` 控制最终给人工看的证据页。默认不会把目录页和仅 ordering 的页面输出到最终审核证据中。`evidence.ai_context_roles` 控制给 AI 参考的页，目录页可以作为 AI 上下文，但不会默认展示给人工审核。

## 3. 一键运行

推荐使用根目录脚本。只需要传入 datasheet PDF：

```bash
./run_datasheet.sh /path/to/datasheet.pdf
```

脚本会自动：

- 读取 `datasheetreader.config.json`；
- 读取 `.env` 中的 API key；
- 使用 `.venv/bin/python`，如果不存在则使用 `python3`；
- 按 PDF 文件名创建 `output/<PDF文件名>/`；
- 有 API key 时调用 LLM 抽取 pin 信息，没有 API key 时降级为本地 PDF 表格抽取；
- 生成 `pins.csv`、`pins.kipart.csv`、`symbol.kicad_sym`、证据页、symbol 决策文件和审核/流程报告。

可选地指定 part name：

```bash
./run_datasheet.sh /path/to/datasheet.pdf RTL8367S-CG
```

等价的 Python 命令如下。`--out` 可以省略，省略时默认输出到 `output/<PDF文件名>/`：

```bash
PYTHONPATH=src python -m datasheetreader run /path/to/datasheet.pdf \
  --part YOUR_PART_NUMBER \
  --use-llm \
  --llm-provider deepseek
```

`run` 命令会从 `datasheetreader.config.json` 的 `kicad_footprint_libraries` 中寻找 footprint library。如果暂时没有 KiCad footprint library，也可以留空该配置项：

```bash
PYTHONPATH=src python -m datasheetreader run /path/to/datasheet.pdf \
  --part YOUR_PART_NUMBER \
  --use-llm \
  --llm-provider deepseek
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
- `evidence/by-role/pin_assignment/`：引脚分配页；
- `evidence/by-role/pin_description/`：引脚描述页；
- `evidence/by-role/package_reference/`：封装/型号参考页；
- `evidence/by-role/mechanical_drawing/`：机械尺寸或封装参考页；
- `evidence/by-role/land_pattern/`：推荐焊盘页；
- `part.json`：初始 IR。

### 4.2 使用 DeepSeek 抽取引脚和封装信息

```bash
PYTHONPATH=src python -m datasheetreader extract output/YOUR_PART_NUMBER \
  --use-llm \
  --llm-provider deepseek
```

输出：

- `deepseek-extraction.json`：DeepSeek 原始结构化结果；
- `part.json`：归一化后的 IR；
- `pins.csv`：人工可审核 pin 表。
- `symbol_decision`：写入 `part.json`，记录 AI 对单 unit/多 unit 的建议、理由和指标。

### 4.3 生成 KiCad symbol

```bash
PYTHONPATH=src python -m datasheetreader generate-symbol output/YOUR_PART_NUMBER
```

输出：

- `pins.kipart.csv`；
- `symbol-decision.json`；
- `symbol.kicad_sym`，前提是已安装 KiPart。

如果只想生成 KiPart CSV，不调用 KiPart：

```bash
PYTHONPATH=src python -m datasheetreader generate-symbol output/YOUR_PART_NUMBER --no-kipart
```

当前程序会优先调用 KiPart。只有在 KiPart 不存在或运行失败时，才使用内部 fallback writer。

大引脚器件会按功能设置 KiPart `unit`，例如：

- `Power_Ground`
- `Ethernet_MDI_Ports`
- `Extension_GMAC2_RGMII_MII`
- `LED_Strapping_GPIO`
- `Management_SMI_GPIO`
- `SerDes_Clock_Reset_Regulator`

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
  symbol-decision.json
  pipeline-log.jsonl
  pipeline-report.md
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
- `evidence/` 中是否覆盖所有 pin assignment、pin description、package/mechanical/land pattern 页面；
- `symbol-decision.json` 中单 unit/多 unit 决策是否符合原理图使用习惯；
- NC/DNC/EP 是否正确；
- electrical type 是否合理；
- power/GND/GPIO 是否分组合理；
- footprint candidate 是否真的匹配封装；
- `review-report.md` 中所有 WARN/FAIL。

DeepSeek 抽取结果会保存在 `deepseek-extraction.json`，便于追踪模型输出和后续调试。
