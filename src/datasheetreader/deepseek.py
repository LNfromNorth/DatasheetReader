from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import json
import os
import re
import time
import urllib.error
import urllib.request

from .extraction import dedupe_pins, write_pins_csv
from .models import PackageCandidate, Pin, SourceRef, load_ir, save_ir
from .symbol_policy import infer_pin_type, infer_unit_and_side


DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"


class DeepSeekError(RuntimeError):
    pass


@dataclass
class DeepSeekConfig:
    api_key: str
    model: str = DEFAULT_MODEL
    base_url: str = DEFAULT_BASE_URL
    temperature: float = 0.0
    timeout: int = 120
    max_retries: int = 2

    @classmethod
    def from_env(
        cls,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
    ) -> "DeepSeekConfig":
        resolved_key = api_key or os.environ.get("DEEPSEEK_API_KEY", "")
        if not resolved_key:
            raise DeepSeekError("DeepSeek API key is required. Set DEEPSEEK_API_KEY or pass --deepseek-api-key.")
        return cls(
            api_key=resolved_key,
            model=model or os.environ.get("DEEPSEEK_MODEL", DEFAULT_MODEL),
            base_url=(base_url or os.environ.get("DEEPSEEK_BASE_URL", DEFAULT_BASE_URL)).rstrip("/"),
        )


class DeepSeekClient:
    def __init__(self, config: DeepSeekConfig):
        self.config = config

    def chat_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        payload = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": self.config.temperature,
            "response_format": {"type": "json_object"},
        }
        url = f"{self.config.base_url}/chat/completions"
        body = json.dumps(payload).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
        }
        last_error: Exception | None = None
        for attempt in range(self.config.max_retries + 1):
            request = urllib.request.Request(url, data=body, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(request, timeout=self.config.timeout) as response:
                    raw = response.read().decode("utf-8")
                data = json.loads(raw)
                content = data["choices"][0]["message"]["content"]
                return parse_json_content(content)
            except urllib.error.HTTPError as exc:
                last_error = exc
                if exc.code in {401, 403}:
                    raise DeepSeekError(
                        f"DeepSeek authorization failed with HTTP {exc.code}. "
                        "Check that DEEPSEEK_API_KEY is valid and belongs to DeepSeek."
                    ) from exc
                if attempt < self.config.max_retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
            except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as exc:
                last_error = exc
                if attempt < self.config.max_retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
        raise DeepSeekError(f"DeepSeek request failed: {last_error}")


def parse_json_content(content: str) -> dict[str, Any]:
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        pass
    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", content, re.S)
    if match:
        return json.loads(match.group(1))
    start = content.find("{")
    end = content.rfind("}")
    if start >= 0 and end > start:
        return json.loads(content[start : end + 1])
    raise DeepSeekError("DeepSeek response did not contain a JSON object.")


def extract_with_deepseek(
    work_dir: Path,
    config: DeepSeekConfig,
    max_pages: int = 12,
    max_chars: int = 45000,
) -> dict[str, Any]:
    ir = load_ir(work_dir / "part.json")
    pages = _load_relevant_pages(work_dir, max_pages=max_pages, max_chars=max_chars)
    if not pages:
        raise DeepSeekError("No page-index.jsonl content is available. Run ingest before DeepSeek extraction.")
    client = DeepSeekClient(config)
    result = client.chat_json(_system_prompt(), _user_prompt(ir.part.mpn, pages))
    raw_path = work_dir / "deepseek-extraction.json"
    raw_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    part = result.get("part") or {}
    if part.get("mpn") and ir.part.mpn in {"UNKNOWN_PART", work_dir.name, Path(ir.part.datasheet_file).stem}:
        ir.part.mpn = str(part["mpn"])
    if part.get("manufacturer"):
        ir.part.manufacturer = str(part["manufacturer"])
    if part.get("description"):
        ir.part.description = str(part["description"])

    pins = [_pin_from_llm(item) for item in result.get("pins", []) if isinstance(item, dict)]
    ir.pins = dedupe_pins([pin for pin in pins if pin.number and pin.name])
    packages = [_package_from_llm(item) for item in result.get("packages", []) if isinstance(item, dict)]
    ir.packages = [package for package in packages if package.package_family or package.pin_count]
    save_ir(ir, work_dir / "part.json")
    write_pins_csv(ir.pins, work_dir / "pins.csv")
    return result


def _load_relevant_pages(work_dir: Path, max_pages: int, max_chars: int) -> list[dict[str, Any]]:
    index_path = work_dir / "page-index.jsonl"
    if not index_path.exists():
        return []
    records = [json.loads(line) for line in index_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    records.sort(key=lambda item: item.get("score", 0.0), reverse=True)
    chosen = [item for item in records if item.get("roles")][:max_pages]
    if not chosen:
        chosen = records[:max_pages]
    pages: list[dict[str, Any]] = []
    budget = max_chars
    for item in chosen:
        tables = item.get("tables") or []
        text = item.get("text", "")
        combined = ""
        if tables:
            combined += "TABLES:\n" + "\n\n".join(str(table) for table in tables) + "\n\n"
        combined += "TEXT:\n" + text
        combined = " ".join(combined.split())
        if not combined:
            continue
        clipped = combined[: min(len(combined), max(1000, budget))]
        budget -= len(clipped)
        pages.append(
            {
                "page": item.get("page"),
                "roles": item.get("roles", []),
                "score": item.get("score", 0.0),
                "content": clipped,
            }
        )
        if budget <= 0:
            break
    return pages


def _pin_from_llm(item: dict[str, Any]) -> Pin:
    number = str(item.get("number") or item.get("pin_number") or "").strip()
    name = str(item.get("name") or item.get("pin_name") or "").strip()
    description = str(item.get("description") or "").strip()
    raw_type = str(item.get("electrical_type") or item.get("type") or "").strip().lower()
    electrical_type = normalize_electrical_type(raw_type)
    warnings = list(item.get("warnings") or [])
    if not electrical_type:
        electrical_type, inferred = infer_pin_type(name, description)
        warnings.extend(inferred)
    unit = str(item.get("unit") or "").strip()
    side = str(item.get("side") or "").strip().lower()
    if not unit or side not in {"left", "right", "top", "bottom"}:
        inferred_unit, inferred_side = infer_unit_and_side(name, electrical_type)
        unit = unit or inferred_unit
        side = side if side in {"left", "right", "top", "bottom"} else inferred_side
    functions = item.get("functions")
    if not isinstance(functions, list):
        functions = [part for part in re.split(r"[/,; ]+", name) if part]
    source = item.get("source") or {}
    confidence = _clamp_float(item.get("confidence"), default=0.75)
    return Pin(
        number=number,
        name=name,
        display_name=str(item.get("display_name") or name.split("/")[0]),
        functions=[str(value) for value in functions if str(value).strip()],
        electrical_type=electrical_type,
        unit=unit,
        side=side,
        style=str(item.get("style") or "line"),
        hidden=bool(item.get("hidden", False)),
        description=description,
        source=SourceRef(
            page=_optional_int(source.get("page") or item.get("source_page")),
            bbox=source.get("bbox") if isinstance(source.get("bbox"), list) else None,
            kind=str(source.get("kind") or "deepseek"),
            text=str(source.get("text") or item.get("source_text") or ""),
        ),
        confidence=confidence,
        warnings=[str(warning) for warning in warnings],
    )


def _package_from_llm(item: dict[str, Any]) -> PackageCandidate:
    source = item.get("source") or {}
    return PackageCandidate(
        package_family=str(item.get("package_family") or item.get("family") or ""),
        pin_count=_optional_int(item.get("pin_count")),
        pitch_mm=_optional_float(item.get("pitch_mm")),
        body_size_mm=_float_list(item.get("body_size_mm")),
        lead_span_mm=_float_list(item.get("lead_span_mm")),
        exposed_pad=_optional_bool(item.get("exposed_pad")),
        manufacturer_package_code=str(item.get("manufacturer_package_code") or item.get("package_code") or ""),
        source=SourceRef(
            page=_optional_int(source.get("page") or item.get("source_page")),
            bbox=source.get("bbox") if isinstance(source.get("bbox"), list) else None,
            kind=str(source.get("kind") or "deepseek"),
            text=str(source.get("text") or ""),
        ),
        confidence=_clamp_float(item.get("confidence"), default=0.7),
    )


def normalize_electrical_type(value: str) -> str:
    normalized = value.strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "i": "input",
        "input": "input",
        "o": "output",
        "output": "output",
        "io": "bidirectional",
        "i/o": "bidirectional",
        "bidirectional": "bidirectional",
        "bidir": "bidirectional",
        "power": "power_in",
        "power_in": "power_in",
        "power_input": "power_in",
        "power_out": "power_out",
        "power_output": "power_out",
        "passive": "passive",
        "nc": "no_connect",
        "no_connect": "no_connect",
        "not_connected": "no_connect",
        "unspecified": "unspecified",
    }
    return aliases.get(normalized, "")


def _system_prompt() -> str:
    return (
        "You extract KiCad symbol data from electronic component datasheets. "
        "Return only one valid JSON object. Do not include markdown. "
        "Every pin must include evidence page when possible. "
        "Do not invent missing pins; use warnings and confidence for uncertainty."
    )


def _user_prompt(part_name: str, pages: list[dict[str, Any]]) -> str:
    schema = {
        "part": {"mpn": part_name, "manufacturer": "", "description": ""},
        "packages": [
            {
                "package_family": "SOIC",
                "pin_count": 8,
                "pitch_mm": 1.27,
                "body_size_mm": [3.9, 4.9],
                "lead_span_mm": None,
                "exposed_pad": False,
                "manufacturer_package_code": "SOIC-8",
                "source": {"page": 10, "kind": "mechanical_drawing", "text": "source excerpt"},
                "confidence": 0.9,
            }
        ],
        "pins": [
            {
                "number": "1",
                "name": "VDD",
                "display_name": "VDD",
                "functions": ["VDD"],
                "electrical_type": "power_in",
                "unit": "Power",
                "side": "top",
                "description": "Supply voltage",
                "source": {"page": 3, "kind": "pin_table", "text": "1 VDD Supply voltage"},
                "confidence": 0.95,
                "warnings": [],
            }
        ],
    }
    return (
        "Extract KiCad schematic symbol data from these datasheet pages.\n"
        "Use these electrical_type values only: input, output, bidirectional, power_in, "
        "power_out, passive, no_connect, unspecified.\n"
        "Choose unit/side for readable KiCad symbols: power pins in Power/top or bottom, "
        "GPIO/bus pins grouped by port on left, outputs on right, NC in NC.\n"
        "For MCU alternate functions, keep the physical pin name in name/display_name and put "
        "alternate functions in functions/description.\n"
        "Return JSON exactly matching this example shape, with all extracted pins:\n"
        f"{json.dumps(schema, ensure_ascii=False)}\n\n"
        "DATASHEET PAGES:\n"
        f"{json.dumps(pages, ensure_ascii=False)}"
    )


def _optional_int(value: Any) -> int | None:
    try:
        if value is None or value == "":
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


def _optional_float(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _float_list(value: Any) -> list[float] | None:
    if not isinstance(value, list):
        return None
    numbers = []
    for item in value:
        number = _optional_float(item)
        if number is None:
            return None
        numbers.append(number)
    return numbers if numbers else None


def _optional_bool(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"true", "yes", "y", "1"}:
        return True
    if text in {"false", "no", "n", "0"}:
        return False
    return None


def _clamp_float(value: Any, default: float) -> float:
    number = _optional_float(value)
    if number is None:
        return default
    return max(0.0, min(1.0, number))
