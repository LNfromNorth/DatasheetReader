#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat >&2 <<'USAGE'
Usage:
  ./run_datasheet.sh path/to/datasheet.pdf [part_name] [package] [pin_count]

Environment overrides:
  TARGET_PART        Selected part/device variant. Defaults to [part_name] or PDF stem.
  TARGET_PACKAGE     Selected package, e.g. LQFP-64.
  TARGET_PIN_COUNT   Selected pin count, e.g. 64.
  TARGET_INDEX       1-based target index from the preview list.
  TARGET_AUTO_SELECT Set to 1 to skip prompts and use the recommended target.
  DATASHEETREADER_CONFIG  Config path. Defaults to datasheetreader.config.json.
  DATASHEETREADER_PYTHON  Python executable. Defaults to .venv/bin/python or python3.
  DEEPSEEK_MODEL     Optional model override passed to the CLI.
  DEEPSEEK_BASE_URL  Optional DeepSeek-compatible base URL override.

The script runs the multi-target flow when an LLM API key is configured:
  1. identify targets into output/<part>__targets/
  2. list targets and ask for a selection unless a target was already specified
  3. generate output/<part>-<package-or-pin-count>/ for that selected target
USAGE
}

if [[ $# -lt 1 ]]; then
  usage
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

PDF_FILE="$(basename "$PDF_PATH")"
DEFAULT_PART="${PDF_FILE%.*}"
REQUESTED_PART="${TARGET_PART:-${2:-$DEFAULT_PART}}"
REQUESTED_PACKAGE="${TARGET_PACKAGE:-${3:-}}"
REQUESTED_PIN_COUNT="${TARGET_PIN_COUNT:-${4:-}}"
REQUESTED_INDEX="${TARGET_INDEX:-}"
AUTO_SELECT="${TARGET_AUTO_SELECT:-}"

sanitize() {
  "$PYTHON_BIN" - "$1" <<'PY'
import re
import sys

text = sys.argv[1]
safe = re.sub(r"[^A-Za-z0-9._+-]+", "_", text).strip("_")
print(safe or "datasheet")
PY
}

SAFE_PART="$(sanitize "$REQUESTED_PART")"
PREVIEW_DIR="output/${SAFE_PART}__targets"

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
TARGET_DISCOVERY_ARGS=()
if [[ -n "$USE_LLM" ]]; then
  LLM_ARGS=(--use-llm)
  if [[ -n "${DEEPSEEK_MODEL:-}" ]]; then
    LLM_ARGS+=(--deepseek-model "$DEEPSEEK_MODEL")
    TARGET_DISCOVERY_ARGS+=(--deepseek-model "$DEEPSEEK_MODEL")
  fi
  if [[ -n "${DEEPSEEK_BASE_URL:-}" ]]; then
    LLM_ARGS+=(--deepseek-base-url "$DEEPSEEK_BASE_URL")
    TARGET_DISCOVERY_ARGS+=(--deepseek-base-url "$DEEPSEEK_BASE_URL")
  fi
else
  echo "WARN no configured LLM API key found; using local single-target PDF table extraction only" >&2
fi

TARGET_ARGS=()
SELECTED_PART="$REQUESTED_PART"
SELECTED_PACKAGE="$REQUESTED_PACKAGE"
SELECTED_PIN_COUNT="$REQUESTED_PIN_COUNT"

if [[ -n "$USE_LLM" ]]; then
  echo "[1/7] Identifying selectable datasheet targets..." >&2
  "$PYTHON_BIN" -m datasheetreader targets "$PDF_PATH" \
    --config "$CONFIG_PATH" \
    --part "$REQUESTED_PART" \
    --out "$PREVIEW_DIR" \
    "${TARGET_DISCOVERY_ARGS[@]}" >/dev/null

  TARGETS_FILE="$PREVIEW_DIR/targets.json"
  if [[ ! -s "$TARGETS_FILE" ]]; then
    echo "WARN target preview did not produce $TARGETS_FILE; falling back to requested/default target" >&2
    TARGETS_FILE=""
  fi

  if [[ -n "$TARGETS_FILE" && -z "$REQUESTED_INDEX" && -z "$REQUESTED_PACKAGE" && -z "$REQUESTED_PIN_COUNT" && -z "$AUTO_SELECT" ]]; then
    RECOMMENDATION="$("$PYTHON_BIN" - "$TARGETS_FILE" "$REQUESTED_PART" <<'PY'
import json
import sys

targets_file = sys.argv[1]
requested_part = sys.argv[2].strip().lower()

with open(targets_file, encoding="utf-8") as handle:
    targets = json.load(handle)

def norm(value):
    return str(value or "").strip().lower()

def score(target):
    value = 0
    if requested_part and requested_part in norm(target.get("part_number")):
        value += 4
    value += float(target.get("confidence") or 0.0)
    return value

def label(target, index):
    bits = [
        target.get("part_number") or "<unknown part>",
        target.get("package") or target.get("package_family") or "",
        f"{target.get('pin_count')} pins" if target.get("pin_count") else "",
        target.get("package_code") or "",
    ]
    head = " | ".join(str(bit) for bit in bits if bit)
    confidence = target.get("confidence")
    suffix = f" confidence={confidence:.2f}" if isinstance(confidence, (int, float)) else ""
    rationale = target.get("rationale") or target.get("description") or ""
    if rationale:
        suffix += f" - {rationale}"
    return f"{index}. {head}{suffix}"

if not targets:
    print("0 0")
    raise SystemExit

recommended = max(targets, key=score)
recommended_number = targets.index(recommended) + 1
print("", file=sys.stderr)
print("Available datasheet targets:", file=sys.stderr)
for idx, target in enumerate(targets, start=1):
    marker = " [recommended]" if idx == recommended_number else ""
    print(label(target, idx) + marker, file=sys.stderr)
print("", file=sys.stderr)
print(f"{recommended_number} {len(targets)}")
PY
)"
    read -r RECOMMENDED_INDEX TARGET_COUNT <<< "$RECOMMENDATION"
    if [[ "${TARGET_COUNT:-0}" -gt 1 ]]; then
      TARGET_PROMPT="Select target [1-${TARGET_COUNT}] (default ${RECOMMENDED_INDEX}): "
      TARGET_CHOICE=""
      if [[ -t 0 ]]; then
        while true; do
          read -r -p "$TARGET_PROMPT" TARGET_CHOICE
          TARGET_CHOICE="${TARGET_CHOICE:-$RECOMMENDED_INDEX}"
          if [[ "$TARGET_CHOICE" =~ ^[0-9]+$ && "$TARGET_CHOICE" -ge 1 && "$TARGET_CHOICE" -le "$TARGET_COUNT" ]]; then
            break
          fi
          echo "Invalid target index: $TARGET_CHOICE" >&2
        done
      elif [[ -r /dev/tty && -w /dev/tty ]]; then
        while true; do
          printf "%s" "$TARGET_PROMPT" > /dev/tty
          read -r TARGET_CHOICE < /dev/tty
          TARGET_CHOICE="${TARGET_CHOICE:-$RECOMMENDED_INDEX}"
          if [[ "$TARGET_CHOICE" =~ ^[0-9]+$ && "$TARGET_CHOICE" -ge 1 && "$TARGET_CHOICE" -le "$TARGET_COUNT" ]]; then
            break
          fi
          echo "Invalid target index: $TARGET_CHOICE" > /dev/tty
        done
      else
        echo "Multiple targets found but no interactive input is available; auto-selected recommended target." >&2
        TARGET_CHOICE="$RECOMMENDED_INDEX"
      fi
      REQUESTED_INDEX="$TARGET_CHOICE"
    elif [[ "${TARGET_COUNT:-0}" -eq 1 ]]; then
      REQUESTED_INDEX="1"
    fi
  elif [[ -n "$AUTO_SELECT" ]]; then
    echo "TARGET_AUTO_SELECT is set; using the recommended target." >&2
  fi

  SELECTED_JSON="$("$PYTHON_BIN" - "$TARGETS_FILE" "$REQUESTED_PART" "$REQUESTED_PACKAGE" "$REQUESTED_PIN_COUNT" "$REQUESTED_INDEX" "$AUTO_SELECT" <<'PY'
import json
import sys

targets_file = sys.argv[1]
if targets_file:
    with open(targets_file, encoding="utf-8") as handle:
        targets = json.load(handle)
else:
    targets = []
requested_part = sys.argv[2].strip().lower()
requested_package = sys.argv[3].strip().lower()
requested_pin_count = sys.argv[4].strip()
requested_index = sys.argv[5].strip()

def norm(value):
    return str(value or "").strip().lower()

def score(target):
    value = 0
    if requested_part and requested_part in norm(target.get("part_number")):
        value += 4
    if requested_package:
        package_text = " ".join([
            norm(target.get("package")),
            norm(target.get("package_family")),
            norm(target.get("package_code")),
        ])
        if requested_package in package_text:
            value += 4
    if requested_pin_count and str(target.get("pin_count") or "") == requested_pin_count:
        value += 3
    value += float(target.get("confidence") or 0.0)
    return value

def choose_by_index(index_text):
    try:
        index = int(index_text)
    except ValueError:
        raise SystemExit(f"ERROR invalid TARGET_INDEX: {index_text!r}")
    if not 1 <= index <= len(targets):
        raise SystemExit(f"ERROR TARGET_INDEX {index} is out of range 1..{len(targets)}")
    return targets[index - 1]

if targets:
    recommended = max(targets, key=score)
    if requested_index:
        selected = choose_by_index(requested_index)
    elif requested_package or requested_pin_count:
        selected = recommended
    elif len(targets) == 1:
        selected = targets[0]
    else:
        selected = recommended
else:
    selected = {
        "part_number": sys.argv[2],
        "package": sys.argv[3],
        "pin_count": int(sys.argv[4]) if sys.argv[4].isdigit() else None,
    }

print(json.dumps(selected, ensure_ascii=False))
PY
)"

  SELECTED_PART="$("$PYTHON_BIN" - "$SELECTED_JSON" "$REQUESTED_PART" <<'PY'
import json
import sys
target = json.loads(sys.argv[1])
print(target.get("part_number") or sys.argv[2])
PY
)"
  SELECTED_PACKAGE="$("$PYTHON_BIN" - "$SELECTED_JSON" "$REQUESTED_PACKAGE" <<'PY'
import json
import sys
target = json.loads(sys.argv[1])
print(target.get("package") or target.get("package_code") or sys.argv[2])
PY
)"
  SELECTED_PIN_COUNT="$("$PYTHON_BIN" - "$SELECTED_JSON" "$REQUESTED_PIN_COUNT" <<'PY'
import json
import sys
target = json.loads(sys.argv[1])
print(target.get("pin_count") or sys.argv[2])
PY
)"

  echo "Targets preview: $PREVIEW_DIR/targets.json" >&2
  echo "Selected target: part='${SELECTED_PART}' package='${SELECTED_PACKAGE:-<none>}' pin_count='${SELECTED_PIN_COUNT:-<none>}'" >&2
fi

if [[ -n "$SELECTED_PART" ]]; then
  TARGET_ARGS+=(--target "$SELECTED_PART")
fi
if [[ -n "$SELECTED_PACKAGE" ]]; then
  TARGET_ARGS+=(--package "$SELECTED_PACKAGE")
fi
if [[ -n "$SELECTED_PIN_COUNT" ]]; then
  TARGET_ARGS+=(--pin-count "$SELECTED_PIN_COUNT")
fi

OUT_LABEL="$SELECTED_PART"
if [[ -n "$SELECTED_PACKAGE" ]]; then
  OUT_LABEL="${OUT_LABEL}-${SELECTED_PACKAGE}"
elif [[ -n "$SELECTED_PIN_COUNT" ]]; then
  OUT_LABEL="${OUT_LABEL}-${SELECTED_PIN_COUNT}pin"
fi
OUT_DIR="output/$(sanitize "$OUT_LABEL")"

if [[ -n "$USE_LLM" ]]; then
  export DATASHEETREADER_PHASE_OFFSET=1
  export DATASHEETREADER_PHASE_TOTAL=7
else
  export DATASHEETREADER_PHASE_OFFSET=0
  export DATASHEETREADER_PHASE_TOTAL=6
fi

"$PYTHON_BIN" -m datasheetreader run "$PDF_PATH" \
  --config "$CONFIG_PATH" \
  --part "$SELECTED_PART" \
  --out "$OUT_DIR" \
  "${TARGET_ARGS[@]}" \
  "${LLM_ARGS[@]}"

echo "Generated bundle: $OUT_DIR"
