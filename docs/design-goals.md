# DatasheetReader 设计目标与可行方案

## 1. 产品定位

本项目应优先解决 **从 datasheet 可信生成 KiCad 符号** 的问题。封装不应作为第一阶段的主要绘制目标，因为大多数标准封装已经存在于 KiCad 官方库或用户本地库中。

建议的产品定义：

> DatasheetReader 读取电子元件 datasheet，提取绘制和审核 KiCad 符号所需的证据页、引脚表、封装信息和机械参考页，生成可人工审核的中间表，再生成 `.kicad_sym`，并推荐已有 KiCad footprint。

这个项目不应该让 AI 直接输出“可信最终库文件”。更可靠的流程是：

```text
datasheet PDF
  -> 相关证据页摘取
  -> 引脚/封装/机械信息抽取
  -> 可审核中间表示 IR
  -> KiPart CSV 或内部 symbol IR
  -> KiCad symbol 生成
  -> 现有 footprint 匹配
  -> 自动一致性检查
  -> 人工审核包
```

## 2. 目标产物

每个器件处理后生成一个 review bundle：

- `part.json`：标准化机器可读抽取结果。
- `pins.csv`：可编辑、可 diff、可作为 KiPart 输入的引脚表。
- `symbol.kicad_sym`：生成的 KiCad symbol library。
- `symbol.svg`：如果本机存在 KiCad CLI，则导出 symbol 预览图。
- `footprint_candidates.json`：按置信度排序的现有封装候选。
- `review-report.md`：自动检查结果，包含 pass/warn/fail 和证据链接。
- `evidence/`：从 PDF 摘出的相关页面和局部截图。

证据包是核心功能。用户提到的 LIBRIZER 流程中，单独摘出封装、引脚定义和绘制参考页便于人工校验；DatasheetReader 也应把这点作为一等需求，而不是只输出 symbol 文件。

## 3. PDF 证据页摘取

PDF 流水线需要识别并保存这些页面：

- pin table / pin description；
- pinout diagram；
- package variant / ordering information；
- mechanical drawing；
- recommended land pattern；
- exposed pad / thermal pad 说明；
- NC/DNC/EP 连接规则；
- package marking 和 pin-1 orientation；
- MPN 与 package code 对照表。

推荐的页面分类流程：

1. 先用确定性 PDF 工具提取 text blocks、words、bbox、表格、图片和矢量绘图区域。
2. 对页面做关键词和版面打分。
3. 只把候选页交给 LLM 做语义判断，避免整本 datasheet 盲读。
4. 保存整页 PDF/PNG，并对表格和图形区域保存 crop。
5. 每个抽取字段都记录来源：

```json
{
  "pin_number": "17",
  "pin_name": "PA0",
  "electrical_type": "bidirectional",
  "source": {
    "page": 45,
    "kind": "table",
    "bbox": [72.1, 140.5, 520.2, 621.0],
    "text": "17 PA0 WKUP1/USART2_CTS..."
  },
  "confidence": 0.91
}
```

页面关键词建议：

- 引脚相关：`pin`、`pinout`、`pin configuration`、`pin assignment`、`terminal`、`ball`、`pad`、`signal`、`function`、`description`。
- 封装相关：`package`、`mechanical`、`dimension`、`outline`、`land pattern`、`recommended footprint`、`solder`、`thermal`、`exposed pad`、`courtyard`、`pitch`。
- 型号相关：`ordering information`、`package code`、`part number`、`device summary`、`available in`。

实现注意点：

- PDF 文本顺序经常不可靠，必须保存 page coordinate 和 page image。
- 表格跨页、双栏排版、旋转表格、BGA ball map 是难点。
- PyMuPDF 可以提取带坐标的文本块和 words，也支持文本搜索、表格识别、页面渲染和标注，适合做证据页和高亮 review PDF。

## 4. Symbol 生成范围

第一阶段的 symbol 生成应追求正确、可审、可维护，而不是视觉花哨：

- 生成矩形或多单元 symbol；
- 按功能分组，而不是照抄封装脚位顺序；
- 每个 pin 都能追溯到 datasheet 页面和 bbox；
- 不同 package variant 如果 pinout 不同，必须拆成不同 pin table；
- 人工可以在生成前编辑 pin table；
- electrical type 默认视为“推断值”，除非 datasheet 明确说明。

推荐 symbol 布局策略：

- Power pin：放上方，或拆到独立 Power unit。
- GND/VSS/VEE：放下方，或拆到独立 Power unit。
- 输入/控制：左侧。
- 输出/驱动：右侧。
- GPIO/总线：默认左侧，按 port 或 bus 分组。
- 模拟/无源 pin：按功能分组，电气类型保守处理。
- NC/DNC：显式标记为 `no_connect`，除非项目策略选择隐藏。
- EP/thermal pad：显式作为 pin/pad 记录，并保留连接说明。

应该自动检查的 KiCad/KLC 规则：

- pin origin 落在 100 mil 网格；
- pin number 唯一；
- pin name 与 datasheet 完全一致；
- pins 尽量按功能分组；
- MCU 可编程 IO 使用 `Bidirectional`；
- 避免不必要 hidden pin；
- footprint filter 不应过宽；
- KiCad 10 场景下优先考虑原生 pin stacks，而不是旧式重叠 pin workaround。

## 5. Footprint 策略

封装第一阶段做“推荐与校验”，不默认重画。

footprint matcher 输入示例：

```json
{
  "package_family": "LQFP",
  "pin_count": 64,
  "pitch_mm": 0.5,
  "body_size_mm": [10.0, 10.0],
  "lead_span_mm": [12.0, 12.0],
  "exposed_pad": false,
  "manufacturer_package_code": "LQFP64"
}
```

候选 footprint 打分信号：

- pin count 是否一致；
- package family 是否一致；
- pitch 是否一致；
- body size 是否一致；
- exposed pad / thermal pad 是否一致；
- footprint 名称是否符合 KiCad 官方命名模式；
- symbol footprint filter 是否能匹配；
- package drawing 抽取置信度。

只有这些情况才建议生成自定义 footprint：

- KiCad 官方库和本地库都没有匹配项；
- 厂商 recommended land pattern 明显非标准；
- 特殊 pad、thermal via、cutout、keepout、antenna 区域等需要定制；
- 模块、连接器、传感器、LED、开关等机械外形强相关器件。

## 6. KiPart 功能和用法

KiPart 是一个适合 MVP 阶段使用的 symbol 生成后端。它可以从 CSV、Excel、文本或 SPD 输入生成 KiCad 多单元 schematic symbol。

它对本项目的价值：

- AI 可以输出可审核 CSV，而不是直接输出 KiCad S-expression。
- CSV 易读、易改、易 diff，适合作为人工审核界面背后的数据格式。
- KiPart 能生成多 unit box symbol。
- 支持 pin side、type、style、unit、hidden、排序、alternate function，以及合并到已有 `.kicad_sym`。
- 附带 `kilib2csv`，可以把已有 KiCad symbol library 反向转换成表格，用于学习布局或做回归测试。

安装：

```bash
pip install kipart
```

常用命令：

- `kipart`：从 CSV/Excel/text/SPD-derived 输入生成 KiCad symbol。
- `spd2csv`：把 shorthand part description 转成 CSV。
- `kilib2csv`：把 KiCad symbol library 转回 CSV。

最小 CSV 示例：

```csv
MY_PART
Reference:,U
Value:,MY_PART
Footprint:,Package_QFP:LQFP-64_10x10mm_P0.5mm
Datasheet:,https://example.com/datasheet.pdf
Description:,Example MCU
Filters:,LQFP*64*P0.5*

Pin,Unit,Type,Name,Side,Style,Hidden
1,GPIO,bidirectional,PA0,left,line,
2,GPIO,bidirectional,PA1,left,line,
15,Power,power_in,VDD,top,line,
16,Power,power_in,VSS,bottom,line,
64,Power,no_connect,NC,left,line,Y
```

生成 symbol：

```bash
kipart pins.csv -o symbol.kicad_sym -w
```

合并到已有 library：

```bash
kipart pins.csv -o my_library.kicad_sym -m -w
```

排序方式：

```bash
kipart pins.csv -s row     # 保持 CSV 顺序
kipart pins.csv -s num     # 按 pin number 排序
kipart pins.csv -s name    # 按 pin name 排序
```

常用选项：

- `--side left|right|top|bottom`：默认 pin side。
- `--type TYPE`：默认 electrical type。
- `--style STYLE`：默认 pin style。
- `--ccw`：按逆时针方向放置 pins。
- `--scrunch`：压缩四边 pin symbol 的 body。
- `-a /`：将 slash-separated pin names 拆成 alternate functions。
- `-b`：把同名电源/地 pin bundle 在一起。
- `--bundle-style none|count|range`：设置 bundled pin 标签风格。
- `--hide-pin-num`：隐藏 pin number。
- `-j left|center|right`：属性文本对齐方式。

KiPart 局限：

- 主要生成 box-like symbol，不解决特殊图形符号。
- `-b` bundle 选项可能与 KiCad 10/KLC 对 native pin stacks 的偏好不完全一致，需要实测。
- 它不会读 datasheet，不会判断 pin type，也不会验证 pin table 正确性。
- 它不生成 footprint。
- 它应该作为可替换 backend 使用；项目内部仍应保留自己的 symbol IR。

推荐 MVP 用法：

```text
datasheet -> extracted pin IR -> reviewable KiPart CSV -> KiPart -> .kicad_sym
```

## 7. 正确性审核设计

自动检查的目标是生成报告，而不是在不确定时静默修正。

数据层检查：

- pin 数量等于 package pin count；
- pin number 唯一；
- pin number 没有异常缺口，除非封装编号规则允许；
- 每个 pin 都有 source evidence；
- 低置信度字段必须标红；
- 不同 package variant 拆成不同 pin table；
- NC/DNC/EP 处理明确。

Symbol 层检查：

- `.kicad_sym` 能被 KiCad S-expression parser 接受；
- KiCad CLI 可以 upgrade/export；
- 可以导出 symbol SVG 供人工预览；
- pin side 和 electrical type 符合项目策略；
- KLC helper scripts 通过，或产生可解释 warning。

Footprint 推荐检查：

- 推荐 footprint 存在于配置的 KiCad libraries；
- footprint pad count 与 symbol/package 一致；
- package family、pitch、body size、exposed pad 一致；
- symbol footprint filter 能匹配推荐 footprint；
- 近似匹配必须明确标注差异。

工程级 smoke test：

- 创建临时 KiCad project；
- 放置生成 symbol；
- 关联候选 footprint；
- 使用 `kicad-cli` 跑 ERC/DRC；
- 将日志附到 `review-report.md`。

## 8. 开源实现调研与需求启发

### Robotips/uConfig

uConfig 与本项目高度相关：它从 PDF datasheet 抽取 pinout，并保存 KiCad schematic library。README 中说明它使用 Poppler 提取 text blocks，再通过基于规则的排序关联 pin number 和 label；同时有一个 KSS style 层用于重排 symbol。

启发：

- PDF pinout 抽取可以先用确定性工具和规则，不必从纯 LLM OCR 开始。
- 厂商 datasheet 版式重复，规则和 style sheet 很有价值。
- 其 TODO 提到 CSV importer、multi-page components、BGA footprint，说明跨页表格和高密度封装是实际难点。
- 它面向旧 KiCad `.lib`，现代实现应直接支持 `.kicad_sym`。

### devbisme/KiPart

KiPart 是最适合当前 MVP 的 CSV-to-symbol 后端。它不是 datasheet reader，但能把最耗时的 symbol 绘制工作转化为表格生成和审核问题。

### KiCad 官方库和工具

KiCad 官方 symbol/footprint library 可以用于：

- 学习命名规范；
- 匹配已有 footprint；
- 参考 symbol 布局；
- 构建 regression corpus。

KiCad 还维护 KLC 检查工具和 footprint/3D model generator，可以作为验证器和生成参考。

### easyeda2kicad.py

easyeda2kicad 可以把 LCSC/EasyEDA 元件转换为 KiCad symbol、footprint 和 3D model。其 README 明确提示生成结果不能保证正确，需要 double-check。这与本项目原则一致：生成必须配套证据和审核。

### 额外需求信号

从开源和商业工具可以归纳出这些需求：

- 减少 pin table 手工录入；
- 保留人工可编辑中间格式；
- 生成 symbol/footprint 预览图；
- 保留来源证据页；
- 支持大 pin count 器件；
- symbol 生成与 footprint 匹配分离；
- 把不确定性显式报告出来，而不是隐藏。

## 9. MVP 路线

### Milestone 1：证据页与 pin table

- 支持 PDF 上传或 CLI 输入。
- 页面分类：pin/package/mechanical/reference。
- 保存相关页面 PNG/PDF。
- 抽取候选 pin table，保留 page/bbox evidence。
- 生成 `pins.csv` 和 `part.json`。
- 先允许人工手动编辑 CSV。

### Milestone 2：KiPart symbol 生成

- 将 reviewed pin IR/CSV 转成 KiPart-compatible CSV。
- 调用 KiPart 后端。
- 生成 `.kicad_sym`。
- 如果安装 KiCad CLI，则导出 symbol SVG。
- 增加 pin count、重复 pin、缺失证据等检查。

### Milestone 3：Footprint 推荐

- 索引配置的 KiCad footprint libraries。
- 解析 footprint 名称和 `.kicad_mod` metadata。
- 按 package family、pin count、pitch、body size、exposed pad 匹配。
- 生成 ranked candidate report。

### Milestone 4：Review UI

- 左侧显示 PDF 证据页，右侧显示 pin table。
- 点击 pin row 时高亮对应 PDF bbox。
- 支持编辑 pin type/unit/side/name。
- 修改后实时重新生成 symbol preview。
- 显示 pass/warn/fail 报告。

### Milestone 5：直接 KiCad writer

- 在 IR 稳定后实现内部 `.kicad_sym` writer。
- 保留 KiPart backend 作为兼容路径。
- 如果 KiPart 无法表达需要的 KiCad 10 pin-stack 风格，再补直接生成能力。

## 10. 主要资料来源

- KiCad symbol library file format: https://dev-docs.kicad.org/en/file-formats/sexpr-symbol-lib/
- KiCad footprint library file format: https://dev-docs.kicad.org/en/file-formats/sexpr-footprint/
- KiCad Library Convention: https://klc.kicad.org/
- KiCad CLI documentation: https://docs.kicad.org/10.0/en/cli/cli.html
- KiPart: https://github.com/devbisme/KiPart
- uConfig: https://github.com/Robotips/uConfig
- KiCad library utilities: https://gitlab.com/kicad/libraries/kicad-library-utils
- KiCad official symbols: https://gitlab.com/kicad/libraries/kicad-symbols
- KiCad official footprints: https://gitlab.com/kicad/libraries/kicad-footprints
- KiCad footprint generator: https://gitlab.com/kicad/libraries/kicad-footprint-generator
- easyeda2kicad: https://github.com/uPesy/easyeda2kicad.py
- PyMuPDF text extraction: https://pymupdf.readthedocs.io/en/latest/recipes-text.html
