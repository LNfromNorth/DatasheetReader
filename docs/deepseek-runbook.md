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

## 2. 配置 DeepSeek

模型调用通过 `datasheetreader.config.json` 配置。先生成默认配置：

```bash
PYTHONPATH=src python -m datasheetreader init-config
```

默认配置包含两个 OpenAI-compatible provider：`deepseek` 和 `openai`。DeepSeek 使用 OpenAI-compatible Chat API。

```bash
export DEEPSEEK_API_KEY="你的 DeepSeek API Key"
export DEEPSEEK_MODEL="deepseek-chat"
export DEEPSEEK_BASE_URL="https://api.deepseek.com"
```

也可以通过命令行覆盖：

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

## 3. 一键运行

```bash
PYTHONPATH=src python -m datasheetreader run /path/to/datasheet.pdf \
  --part YOUR_PART_NUMBER \
  --out output/YOUR_PART_NUMBER \
  --use-llm \
  --llm-provider deepseek \
  --kicad-lib /path/to/kicad/footprints
```

如果暂时没有 KiCad footprint library，可以省略 `--kicad-lib`：

```bash
PYTHONPATH=src python -m datasheetreader run /path/to/datasheet.pdf \
  --part YOUR_PART_NUMBER \
  --out output/YOUR_PART_NUMBER \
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
