# DatasheetReader

DatasheetReader is an evidence-driven assistant for generating KiCad schematic
symbols from component datasheets. It ingests PDF datasheets, identifies relevant
pin/package evidence pages, optionally uses an OpenAI-compatible LLM provider for
structured extraction, and writes KiCad symbol artifacts plus review reports.

## Features

- PDF page indexing and evidence-page export with PyMuPDF.
- Multi-target datasheet flow for family PDFs such as STM32 and VL817.
- OpenAI-compatible LLM client with DeepSeek provider support.
- KiCad backend with KiPart CSV output and internal `.kicad_sym` fallback writer.
- Footprint candidate matching against KiCad footprint libraries.
- Review reports with data consistency checks and optional KiCad CLI SVG export.

## Quick Start

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e ".[full]"
cp .env.example .env
```

Set `DEEPSEEK_API_KEY` or another configured provider key in `.env`.

Run the target-aware one-click flow:

```bash
./run_datasheet.sh ~/Downloads/stm32f40x.pdf stm32f40x
```

For known targets, pass the package and pin count directly:

```bash
./run_datasheet.sh ~/Downloads/stm32f40x.pdf stm32f40x LQFP64 64
```

Generated artifacts are written under `output/`, which is ignored by Git.

## CLI

Initialize a config file:

```bash
datasheetreader init-config --out datasheetreader.config.json
```

Preview targets in a multi-variant datasheet:

```bash
datasheetreader targets ~/Downloads/stm32f40x.pdf --out output/stm32f40x__targets --part stm32f40x
```

Generate one selected target:

```bash
datasheetreader run ~/Downloads/stm32f40x.pdf \
  --part stm32f40x \
  --target "STM32F405xx/STM32F407xx" \
  --package LQFP64 \
  --pin-count 64 \
  --out output/stm32f40x-LQFP64 \
  --use-llm
```

## Project Layout

```text
src/datasheetreader/
  backend/          EDA backend abstraction and KiCad implementation
  llm/              provider-agnostic LLM client, parsing, and providers
  cli.py            command-line pipeline orchestration
  models.py         PartIR, pins, packages, targets, and review models
  pdf_pipeline.py   PDF indexing and evidence export
  symbol_policy.py  local pin type/unit/side inference
tests/              unit tests
docs/               architecture, provider, and workflow notes
```

## Documentation

- `docs/README.md` - documentation index.
- `docs/user/quick-start.md` - quick start for users.
- `docs/user/multi-target-datasheets.md` - target preview and selected-target workflow.
- `docs/developer/extending.md` - adding EDA backends and LLM providers.
- `docs/developer/llm-provider-guide.md` - provider-specific LLM guidance.
- `docs/design/` - design goals and implementation notes.
- `docs/operations/github-publish.md` - publishing to GitHub.

## Verification

```bash
python -m pytest
python -m compileall src
```

## Notes

- `output/`, virtual environments, logs, PDFs, and `.env` are intentionally
  ignored.
- `.env.example` is safe to commit; real API keys belong in `.env`.

## Acknowledgements

DatasheetReader builds on and is designed to interoperate with several excellent
projects and ecosystems:

- [KiCad](https://www.kicad.org/) and `kicad-cli` for schematic library tooling
  and symbol preview/export workflows.
- [KiPart](https://github.com/devbisme/KiPart) for the CSV-to-KiCad-symbol path
  used by the KiCad backend.
- [PyMuPDF](https://pymupdf.readthedocs.io/) for PDF text extraction, rendering,
  and evidence-page export.
- OpenAI-compatible LLM APIs, including DeepSeek-compatible deployments, for
  structured extraction from complex datasheets.
