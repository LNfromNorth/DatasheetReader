#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "Usage: ./run_datasheet.sh path/to/datasheet.pdf [part_name]" >&2
  exit 64
fi

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"
export PYTHONPATH="$ROOT_DIR/src${PYTHONPATH:+:$PYTHONPATH}"

PDF_PATH="$1"
CONFIG_PATH="${DATASHEETREADER_CONFIG:-datasheetreader.config.json}"

if [[ ! -f "$PDF_PATH" ]]; then
  echo "ERROR datasheet not found: $PDF_PATH" >&2
  exit 66
fi

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi

PYTHON_BIN="${DATASHEETREADER_PYTHON:-}"
if [[ -z "$PYTHON_BIN" ]]; then
  if [[ -x .venv/bin/python ]]; then
    PYTHON_BIN=".venv/bin/python"
  else
    PYTHON_BIN="python3"
  fi
fi

if [[ $# -ge 2 ]]; then
  PART_NAME="$2"
else
  PDF_FILE="$(basename "$PDF_PATH")"
  PART_NAME="${PDF_FILE%.*}"
fi

PART_NAME="$(printf '%s' "$PART_NAME" | tr -cs 'A-Za-z0-9._+-' '_' | sed 's/^_*//; s/_*$//')"
if [[ -z "$PART_NAME" ]]; then
  PART_NAME="datasheet"
fi

OUT_DIR="output/$PART_NAME"

USE_LLM="$("$PYTHON_BIN" - "$CONFIG_PATH" <<'PY'
from pathlib import Path
import sys
from datasheetreader.config import load_config

config = load_config(Path(sys.argv[1]))
provider = config.get_provider()
print("1" if provider.resolved_api_key() else "")
PY
)"

LLM_ARGS=()
if [[ -n "$USE_LLM" ]]; then
  LLM_ARGS=(--use-llm)
  if [[ -n "${DEEPSEEK_MODEL:-}" ]]; then
    LLM_ARGS+=(--deepseek-model "$DEEPSEEK_MODEL")
  fi
else
  echo "WARN no configured LLM API key found; using local PDF table extraction only" >&2
fi

"$PYTHON_BIN" -m datasheetreader run "$PDF_PATH" \
  --config "$CONFIG_PATH" \
  --part "$PART_NAME" \
  --out "$OUT_DIR" \
  "${LLM_ARGS[@]}"

echo "Generated bundle: $OUT_DIR"
