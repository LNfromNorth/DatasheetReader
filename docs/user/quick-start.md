# 用户快速使用指南

本文面向只想从 datasheet 生成 KiCad symbol 的用户。

## 1. 安装

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e ".[full]"
cp .env.example .env
```

在 `.env` 中填写 LLM API key，例如：

```bash
DEEPSEEK_API_KEY=your_api_key_here
```

`.[full]` 会安装 PDF 处理和 KiPart 相关依赖。若你只想先运行测试，可使用：

```bash
pip install -e .
```

## 2. 一键生成

推荐使用项目根目录的一键脚本：

```bash
./run_datasheet.sh ~/Downloads/stm32f40x.pdf stm32f40x
```

脚本会执行完整流程：

1. 识别 datasheet 中可生成的目标器件/封装。
2. 列出候选 target，让你选择。
3. 按选中的 target 过滤证据页。
4. 抽取引脚和封装信息。
5. 生成 KiCad symbol。
6. 匹配已有 KiCad footprint。
7. 生成 review report。

如果你已经知道目标封装和引脚数，可以跳过交互：

```bash
./run_datasheet.sh ~/Downloads/stm32f40x.pdf stm32f40x LQFP64 64
```

也可以使用环境变量：

```bash
TARGET_INDEX=2 ./run_datasheet.sh ~/Downloads/stm32f40x.pdf stm32f40x
```

## 3. 输出目录

生成结果位于 `output/`，常见文件包括：

- `part.json` - 结构化抽取结果。
- `pins.csv` - 可人工检查和编辑的引脚表。
- `pins.kipart.csv` - KiPart 输入 CSV。
- `symbol.kicad_sym` - 生成的 KiCad symbol library。
- `symbol_single.kicad_sym` / `symbol_split.kicad_sym` - 可选布局变体。
- `footprint_candidates.json` - footprint 匹配候选。
- `review-report.md` - 自动审查报告。
- `evidence/` - 用于人工核对的 datasheet 页面图片/PDF。

## 4. 手动 CLI 流程

初始化配置：

```bash
datasheetreader init-config --out datasheetreader.config.json
```

预览多目标 datasheet：

```bash
datasheetreader targets ~/Downloads/stm32f40x.pdf \
  --out output/stm32f40x__targets \
  --part stm32f40x
```

生成指定 target：

```bash
datasheetreader run ~/Downloads/stm32f40x.pdf \
  --part stm32f40x \
  --target "STM32F405xx/STM32F407xx" \
  --package LQFP64 \
  --pin-count 64 \
  --out output/stm32f40x-LQFP64 \
  --use-llm
```

## 5. 常见问题

- 没有 API key：脚本会退回本地启发式抽取，复杂 datasheet 准确度会下降。
- KiPart 不可用：系统会使用内部 KiCad writer 生成 `.kicad_sym`。
- KiCad CLI 不可用：会跳过 SVG 导出，但 symbol 文件仍会生成。
- 多封装 datasheet：先选择 target，不要把不同封装的引脚混合到同一个 symbol。
