from __future__ import annotations

from pathlib import Path

import csv
import json
import re

from .models import PackageCandidate, Pin, SourceRef, load_ir, save_ir
from .symbol_policy import infer_pin_type, infer_unit_and_side, normalize_datasheet_pin_type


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


def extract_pin_rows_from_tables(tables: list[str], page: int) -> list[Pin]:
    pins: list[Pin] = []
    for table in tables:
        if not _looks_like_assignment_table(table):
            pins.extend(extract_pin_rows_from_pipe_text(table, page))
            continue
        for raw_line in table.splitlines():
            line = raw_line.strip()
            if not line or "|" not in line:
                continue
            cells = [cell.strip() for cell in line.split("|")]
            while cells and not cells[0]:
                cells.pop(0)
            while cells and not cells[-1]:
                cells.pop()
            cells = [cell for cell in cells if cell]
            if _is_header_row(cells):
                continue
            pins.extend(_pins_from_table_cells(cells, page, line))
    return pins


def extract_pin_rows_from_pipe_text(text: str, page: int) -> list[Pin]:
    pins: list[Pin] = []
    for raw_line in text.splitlines():
        if "|" not in raw_line:
            continue
        cells = [cell.strip() for cell in raw_line.split("|")]
        cells = [cell for cell in cells if cell]
        if len(cells) < 3 or _is_header_row(cells):
            continue
        name, number_text, raw_type = cells[:3]
        if not re.search(r"\d", number_text):
            continue
        if len(name) > 120:
            continue
        description = " | ".join(cells[3:]).strip()
        electrical_type, warnings = normalize_datasheet_pin_type(raw_type)
        if electrical_type == "unspecified":
            inferred_type, inferred_warnings = infer_pin_type(name, description)
            electrical_type = inferred_type
            warnings.extend(inferred_warnings)
        for number in re.findall(r"\d+", number_text):
            cleaned_name = _clean_pin_name(name)
            unit, side = infer_unit_and_side(cleaned_name, electrical_type)
            pins.append(
                Pin(
                    number=number,
                    name=cleaned_name,
                    display_name=cleaned_name.split("/")[0],
                    functions=[part for part in re.split(r"[/,; ]+", cleaned_name) if part],
                    electrical_type=electrical_type,
                    unit=unit,
                    side=side,
                    description=description or f"Datasheet type: {raw_type}",
                    source=SourceRef(page=page, kind="pipe_text", text=raw_line.strip()),
                    confidence=0.78 if not warnings else 0.68,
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


def _is_header_row(cells: list[str]) -> bool:
    joined = " ".join(cells).lower()
    return "pin no" in joined or ("name" in joined and "type" in joined)


def _looks_like_assignment_table(table: str) -> bool:
    lower = table.lower()
    if "description" in lower:
        return False
    if "name" not in lower or "pin no" not in lower or "type" not in lower:
        return False
    row_like = 0
    for line in table.splitlines():
        cells = [cell.strip() for cell in line.split("|")]
        cells = [cell for cell in cells if cell]
        if len(cells) >= 3 and re.fullmatch(r"\d+", cells[1] or ""):
            row_like += 1
        if len(cells) >= 6 and re.fullmatch(r"\d+", cells[4] or ""):
            row_like += 1
    return row_like >= 3


def _pins_from_table_cells(cells: list[str], page: int, line: str) -> list[Pin]:
    pins: list[Pin] = []
    groups: list[list[str]] = []
    if len(cells) >= 3:
        groups.append(cells[:3])
    if len(cells) >= 7:
        groups.append(cells[-3:])
    elif len(cells) >= 6:
        groups.append(cells[3:6])
    for group in groups:
        if len(group) < 3:
            continue
        name, number_text, raw_type = [value.strip() for value in group[:3]]
        if not name or not number_text or not raw_type:
            continue
        if not re.search(r"\d", number_text):
            continue
        if len(name) > 120:
            continue
        numbers = re.findall(r"\d+", number_text)
        if not numbers:
            continue
        electrical_type, warnings = normalize_datasheet_pin_type(raw_type)
        for number in numbers:
            cleaned_name = _clean_pin_name(name)
            unit, side = infer_unit_and_side(cleaned_name, electrical_type)
            pins.append(
                Pin(
                    number=number,
                    name=cleaned_name,
                    display_name=cleaned_name.split("/")[0],
                    functions=[part for part in re.split(r"[/,; ]+", cleaned_name) if part],
                    electrical_type=electrical_type,
                    unit=unit,
                    side=side,
                    description=f"Datasheet type: {raw_type}",
                    source=SourceRef(page=page, kind="table", text=line),
                    confidence=0.86 if not warnings else 0.74,
                    warnings=warnings,
                )
            )
    return pins


def _clean_pin_name(value: str) -> str:
    cleaned = " ".join(value.split())
    cleaned = cleaned.replace("GP O", "GPIO")
    cleaned = cleaned.replace(" ", "")
    cleaned = cleaned.replace("_/", "_")
    cleaned = cleaned.strip("_")
    cleaned = re.sub(r"_+", "_", cleaned)
    return "/".join(_normalize_signal_token(token) for token in cleaned.split("/"))


def _normalize_signal_token(token: str) -> str:
    token = token.strip("_")
    token = re.sub(r"_+", "_", token)
    token = re.sub(r"^(DVDDIO)(\d)$", r"\1_\2", token)
    token = re.sub(r"^(EN|GND|HV)SWR$", r"\1_SWR", token)
    token = re.sub(r"^(RG2)(TXD|RXD)(\d)$", r"\1_\2\3", token)
    token = re.sub(r"^(RG2)(TXCTL|TXCLK|RXCTL|RXCLK)$", r"\1_\2", token)
    token = re.sub(r"^(M2M|M2P)(TXD|RXD)(\d)$", r"\1_\2\3", token)
    token = re.sub(r"^(M2M|M2P)(TXCLK|RXCLK|TXEN|RXDV)$", r"\1_\2", token)
    token = token.replace("M2MTXE_N", "M2M_TXEN")
    token = token.replace("M2MTXC_LK", "M2M_TXCLK")
    token = token.replace("M2MRXC_LK", "M2M_RXCLK")
    token = token.replace("M2MRXD_V", "M2M_RXDV")
    token = token.replace("M2PRXC_LK", "M2P_RXCLK")
    token = token.replace("M2PTXC_LK", "M2P_TXCLK")
    token = token.replace("UARTTX", "UART_TX")
    token = token.replace("UARTRX", "UART_RX")
    token = re.sub(r"^SPIF(CLK|CS|D\d)$", r"SPIF_\1", token)
    token = token.replace("EEPROMMOD", "EEPROM_MOD")
    token = token.replace("ENPWRLIGHT", "EN_PWRLIGHT")
    token = token.replace("ENSPIF", "EN_SPIF")
    token = token.replace("DIS8051", "DIS_8051")
    token = token.replace("ENPHY", "EN_PHY")
    token = token.replace("LEDDA", "LED_DA")
    token = token.replace("LEDCK", "LED_CK")
    token = token.replace("SMISEL", "SMI_SEL")
    token = token.replace("ENEEE", "EN_EEE")
    return token


def extract(work_dir: Path) -> list[Pin]:
    ir = load_ir(work_dir / "part.json")
    page_index = _read_page_index(work_dir)
    pins: list[Pin] = []
    for item in page_index:
        roles = item.get("roles", [])
        if "pin_table" not in roles and "pin_description" not in roles and "pin_assignment" not in roles:
            continue
        table_pins = extract_pin_rows_from_tables(item.get("tables") or [], item["page"])
        pins.extend(table_pins)
        pins.extend(extract_pin_rows_from_pipe_text(item.get("text", ""), item["page"]))
        if not item.get("tables") or "pin_description" in roles:
            pins.extend(extract_pin_rows(item.get("text", ""), item["page"]))
    ir.pins = dedupe_pins(pins)
    if not ir.packages:
        ir.packages = infer_packages(page_index)
    save_ir(ir, work_dir / "part.json")
    write_pins_csv(ir.pins, work_dir / "pins.csv")
    return ir.pins


def infer_packages(page_index: list[dict]) -> list[PackageCandidate]:
    packages: dict[tuple[str, int], PackageCandidate] = {}
    for item in page_index:
        text = item.get("text", "")
        for match in re.finditer(r"\b(LQFP|TQFP|QFP|QFN|BGA|SOIC|SOP)[- ]?(\d+)\b", text, re.I):
            family = match.group(1).upper()
            pin_count = int(match.group(2))
            key = (family, pin_count)
            body_size = None
            size_match = re.search(r"Package Size\s+([0-9]+(?:\.[0-9]+)?)\s*mm\s*x\s*([0-9]+(?:\.[0-9]+)?)\s*mm", text, re.I)
            if size_match:
                body_size = [float(size_match.group(1)), float(size_match.group(2))]
            candidate = PackageCandidate(
                package_family=family,
                pin_count=pin_count,
                body_size_mm=body_size,
                manufacturer_package_code=f"{family}-{pin_count}",
                source=SourceRef(page=item.get("page"), kind="package_inference", text=match.group(0)),
                confidence=0.72 if body_size else 0.62,
            )
            existing = packages.get(key)
            if existing is None or (candidate.body_size_mm and not existing.body_size_mm):
                packages[key] = candidate
    return list(packages.values())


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
