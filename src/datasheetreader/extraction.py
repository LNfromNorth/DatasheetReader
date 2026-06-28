from __future__ import annotations

from pathlib import Path

import csv
import json
import re

from .models import Pin, SourceRef, load_ir, save_ir
from .symbol_policy import infer_pin_type, infer_unit_and_side


PIN_ROW_RE = re.compile(
    r"^\s*(?P<number>[A-Z]?\d+[A-Z]?|[A-Z]{1,3}\d{1,3})\s+"
    r"(?P<name>[~/#!A-Za-z_][~/#!A-Za-z0-9_.+\-()/]*)"
    r"(?:\s+(?P<description>.*?))?\s*$"
)


def _read_page_index(work_dir: Path) -> list[dict]:
    path = work_dir / "page-index.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def extract_pin_rows(text: str, page: int) -> list[Pin]:
    pins: list[Pin] = []
    for raw_line in text.splitlines():
        line = " ".join(raw_line.split())
        if not line or len(line) > 220:
            continue
        lowered = line.lower()
        if any(header in lowered for header in ("pin name", "pin no", "terminal name", "table ")):
            continue
        match = PIN_ROW_RE.match(line)
        if not match:
            continue
        number = match.group("number")
        name = match.group("name").strip()
        description = (match.group("description") or "").strip()
        if name.lower() in {"pin", "no", "number", "name", "type"}:
            continue
        electrical_type, warnings = infer_pin_type(name, description)
        unit, side = infer_unit_and_side(name, electrical_type)
        pins.append(
            Pin(
                number=number,
                name=name,
                display_name=name.split("/")[0],
                functions=[part for part in re.split(r"[/,; ]+", name) if part],
                electrical_type=electrical_type,
                unit=unit,
                side=side,
                description=description,
                source=SourceRef(page=page, kind="text_line", text=line),
                confidence=0.55 if warnings else 0.7,
                warnings=warnings,
            )
        )
    return pins


def dedupe_pins(pins: list[Pin]) -> list[Pin]:
    chosen: dict[str, Pin] = {}
    for pin in pins:
        existing = chosen.get(pin.number)
        if existing is None or pin.confidence > existing.confidence:
            chosen[pin.number] = pin
    return [chosen[key] for key in sorted(chosen, key=_pin_sort_key)]


def _pin_sort_key(value: str) -> tuple[int, str]:
    match = re.search(r"\d+", value)
    return (int(match.group()) if match else 10**9, value)


def extract(work_dir: Path) -> list[Pin]:
    ir = load_ir(work_dir / "part.json")
    page_index = _read_page_index(work_dir)
    selected_pages = {page.page for page in ir.evidence_pages if "pin_table" in page.roles}
    pins: list[Pin] = []
    for item in page_index:
        if selected_pages and item["page"] not in selected_pages:
            continue
        pins.extend(extract_pin_rows(item.get("text", ""), item["page"]))
    ir.pins = dedupe_pins(pins)
    save_ir(ir, work_dir / "part.json")
    write_pins_csv(ir.pins, work_dir / "pins.csv")
    return ir.pins


def write_pins_csv(pins: list[Pin], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "pin_number",
                "pin_name",
                "display_name",
                "electrical_type",
                "unit",
                "side",
                "description",
                "source_page",
                "confidence",
                "warnings",
            ]
        )
        for pin in pins:
            writer.writerow(
                [
                    pin.number,
                    pin.name,
                    pin.display_name,
                    pin.electrical_type,
                    pin.unit,
                    pin.side,
                    pin.description,
                    pin.source.page or "",
                    f"{pin.confidence:.2f}",
                    "; ".join(pin.warnings),
                ]
            )

