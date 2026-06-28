# Multi-target datasheets

Some datasheets describe a family instead of one concrete component. STM32 family PDFs and USB hub PDFs such as VL817 may contain multiple device variants, packages, pin counts, or pinout tables. A symbol generator must not merge those definitions into one `PartIR`.

## Workflow

The flow follows the same two-stage shape shown in `docs/librizer.log`.

### One-click script

Use the project script for the standard flow:

```bash
./run_datasheet.sh ~/download/stm32xxx.pdf STM32F405xx
```

The script lists all detected targets and prompts for a selection before
generating the symbol.

To skip the prompt when you already know the package:

```bash
./run_datasheet.sh ~/download/stm32xxx.pdf STM32F405xx LQFP-64 64
```

Equivalent environment-variable forms:

```bash
TARGET_PART=STM32F405xx TARGET_PACKAGE=LQFP-64 TARGET_PIN_COUNT=64 \
  ./run_datasheet.sh ~/download/stm32xxx.pdf

TARGET_INDEX=2 ./run_datasheet.sh ~/download/stm32xxx.pdf STM32F405xx
```

When an LLM API key is configured, the script first writes a target preview to
`output/<part>__targets/`, displays the candidates, then generates
`output/<part>-<package>/` for the selected target. In non-interactive
environments, or when `TARGET_AUTO_SELECT=1` is set, it selects the
highest-confidence recommended target and prints the selected part/package/pin
count.

### Manual commands

1. Preview targets:

   ```bash
   datasheetreader targets ~/download/stm32xxx.pdf --out output/stm32-preview --part STM32F405xx
   ```

   This writes `targets.json` and stores the candidate list in `part.json`.

2. Generate one selected target:

   ```bash
   datasheetreader run ~/download/stm32xxx.pdf \
     --part STM32F405xx \
     --package LQFP-64 \
     --pin-count 64 \
     --out output/STM32F405xx-LQFP64 \
     --use-llm
   ```

   The selected target is saved as `selected_target` in `part.json`. Evidence filtering and LLM extraction then receive the same target constraint, so pages and pins for other packages or device variants are excluded.

## Data model

`PartIR` now has:

- `targets`: candidate `ComponentTarget` entries discovered from the datasheet.
- `selected_target`: the concrete target to generate.

A target captures `part_number`, `package`, `package_family`, `pin_count`, optional `package_code`, evidence `pages`, confidence, and rationale.

## Symbol layout

Split symbols no longer trust incoming `pin.side` values blindly. For each split unit, the KiCad writer locally reassigns sides:

- power pins: top, or bottom for ground pins
- output pins: right
- input pins: left
- no-connect pins: bottom
- bidirectional/passive/unspecified pins: balanced across left and right

This keeps split units readable even when the LLM only provides unit assignments or defaults every pin to `left`.
