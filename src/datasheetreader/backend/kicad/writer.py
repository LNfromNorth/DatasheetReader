from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from ...config import SymbolLayoutConfig
from ...models import PartIR, Pin


PIN_TYPE_MAP = {
    "input": "input",
    "output": "output",
    "bidirectional": "bidirectional",
    "power_in": "power_in",
    "power_out": "power_out",
    "passive": "passive",
    "no_connect": "no_connect",
    "unspecified": "unspecified",
}

PIN_ROTATION = {
    "left": 0,
    "right": 180,
    "top": 270,
    "bottom": 90,
}


def write_kicad_symbol(
    ir: PartIR,
    path: Path,
    footprint: str = "",
    layout: SymbolLayoutConfig | None = None,
) -> None:
    layout = layout or SymbolLayoutConfig()
    path.parent.mkdir(parents=True, exist_ok=True)
    symbol_name = _escape_atom(ir.part.mpn or "GeneratedPart")
    pins = sorted(ir.pins, key=_pin_sort_key)
    lines = [
        '(kicad_symbol_lib (version 20231120) (generator "datasheetreader")',
        f'  (symbol "{symbol_name}"',
        '    (pin_names (offset 1.016))',
        '    (exclude_from_sim no)',
        '    (in_bom yes)',
        '    (on_board yes)',
        f'    (property "Reference" "U" (at 0 -7.62 0)',
        '      (effects (font (size 1.27 1.27)))',
        "    )",
        f'    (property "Value" "{_escape_string(ir.part.mpn)}" (at 0 7.62 0)',
        '      (effects (font (size 1.27 1.27)))',
        "    )",
        f'    (property "Footprint" "{_escape_string(footprint)}" (at 0 0 0)',
        '      (effects (font (size 1.27 1.27)) hide)',
        "    )",
        f'    (property "Datasheet" "{_escape_string(ir.part.datasheet_url or ir.part.datasheet_file)}" (at 0 0 0)',
        '      (effects (font (size 1.27 1.27)) hide)',
        "    )",
    ]
    units = _split_units(pins, layout) if layout.split_units else [("Unit", pins)]
    for unit_index, (unit_name, unit_pins) in enumerate(units, start=1):
        lines.extend(_unit_symbol_lines(symbol_name, unit_index, unit_name, unit_pins, layout))
    lines.extend(["  )", ")"])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _split_units(pins: list[Pin], layout: SymbolLayoutConfig) -> list[tuple[str, list[Pin]]]:
    grouped: dict[str, list[Pin]] = {}
    for pin in pins:
        grouped.setdefault(pin.unit or "Unit", []).append(pin)
    units: list[tuple[str, list[Pin]]] = []
    for unit_name in sorted(grouped):
        unit_pins = sorted(grouped[unit_name], key=_pin_sort_key)
        unit_pins = _arrange_unit_pin_sides(unit_pins)
        if len(unit_pins) <= layout.max_pins_per_side and not _side_overflow(unit_pins, layout.max_pins_per_side):
            units.append((unit_name, unit_pins))
            continue
        for chunk_index, start in enumerate(range(0, len(unit_pins), layout.max_pins_per_side), start=1):
            units.append((f"{unit_name}{chunk_index}", unit_pins[start : start + layout.max_pins_per_side]))
    return units or [("Unit", pins)]


def _side_overflow(pins: list[Pin], max_pins_per_side: int) -> bool:
    for side in {"left", "right", "top", "bottom"}:
        if sum(1 for pin in pins if pin.side == side) > max_pins_per_side:
            return True
    return False


def _arrange_unit_pin_sides(pins: list[Pin]) -> list[Pin]:
    arranged = [replace(pin, side=_preferred_side(pin)) for pin in pins]
    return _balance_left_right(arranged)


def _preferred_side(pin: Pin) -> str:
    upper = pin.name.upper()
    if pin.electrical_type in {"power_in", "power_out"}:
        return "bottom" if upper.startswith(("GND", "VSS", "AGND", "DGND", "PGND")) else "top"
    if pin.electrical_type == "no_connect":
        return "bottom"
    if pin.electrical_type == "output":
        return "right"
    if pin.electrical_type == "input":
        return "left"
    if pin.side in {"left", "right"}:
        return pin.side
    return "left"


def _balance_left_right(pins: list[Pin]) -> list[Pin]:
    left = [idx for idx, pin in enumerate(pins) if pin.side == "left" and _can_balance(pin)]
    right = [idx for idx, pin in enumerate(pins) if pin.side == "right" and _can_balance(pin)]
    arranged = list(pins)
    while abs(len(left) - len(right)) > 1:
        if len(left) > len(right):
            idx = left.pop()
            right.append(idx)
            arranged[idx] = replace(arranged[idx], side="right")
        else:
            idx = right.pop()
            left.append(idx)
            arranged[idx] = replace(arranged[idx], side="left")
    return arranged


def _can_balance(pin: Pin) -> bool:
    return pin.electrical_type in {"bidirectional", "passive", "unspecified"}


def _unit_symbol_lines(
    symbol_name: str,
    unit_index: int,
    unit_name: str,
    pins: list[Pin],
    layout: SymbolLayoutConfig,
) -> list[str]:
    left = [pin for pin in pins if pin.side == "left"]
    right = [pin for pin in pins if pin.side == "right"]
    top = [pin for pin in pins if pin.side == "top"]
    bottom = [pin for pin in pins if pin.side == "bottom"]
    body_width = max(30.48, layout.pin_spacing_mm * max(len(top), len(bottom), 8))
    body_height = max(20.32, layout.pin_spacing_mm * max(len(left), len(right), 5))
    half_w = body_width / 2.0
    half_h = body_height / 2.0
    lines = [
        f'    (symbol "{symbol_name}_{unit_index}_1"',
        f'      (text "{_escape_string(unit_name)}" (at 0 {half_h + 2.54:.2f} 0)',
        f'        (effects (font (size {layout.font_size_mm:.2f} {layout.font_size_mm:.2f})))',
        "      )",
        f'      (rectangle (start {-half_w:.2f} {half_h:.2f}) (end {half_w:.2f} {-half_h:.2f})',
        '        (stroke (width 0.254) (type default))',
        '        (fill (type background))',
        "      )",
    ]
    lines.extend(_pin_lines(left, "left", -half_w, half_h, layout))
    lines.extend(_pin_lines(right, "right", half_w, half_h, layout))
    lines.extend(_pin_lines(top, "top", -half_w, half_h, layout))
    lines.extend(_pin_lines(bottom, "bottom", -half_w, -half_h, layout))
    lines.append("    )")
    return lines


def _pin_lines(
    pins: list[Pin],
    side: str,
    start_x: float,
    start_y: float,
    layout: SymbolLayoutConfig,
) -> list[str]:
    lines: list[str] = []
    count = len(pins)
    if count == 0:
        return lines
    spacing = layout.pin_spacing_mm
    if side in {"left", "right"}:
        y0 = ((count - 1) * spacing) / 2.0
        x = start_x - layout.pin_length_mm if side == "left" else start_x + layout.pin_length_mm
        for idx, pin in enumerate(pins):
            y = y0 - idx * spacing
            lines.extend(_single_pin(pin, x, y, side, layout))
    else:
        x0 = -((count - 1) * spacing) / 2.0
        y = start_y + layout.pin_length_mm if side == "top" else start_y - layout.pin_length_mm
        for idx, pin in enumerate(pins):
            x = x0 + idx * spacing
            lines.extend(_single_pin(pin, x, y, side, layout))
    return lines


def _single_pin(pin: Pin, x: float, y: float, side: str, layout: SymbolLayoutConfig) -> list[str]:
    pin_type = PIN_TYPE_MAP.get(pin.electrical_type, "unspecified")
    rotation = PIN_ROTATION[side]
    font = layout.font_size_mm
    pin_name = pin.display_name if layout.pin_name_mode == "primary" else pin.name
    return [
        f'      (pin {pin_type} line (at {x:.2f} {y:.2f} {rotation}) (length {layout.pin_length_mm:.2f})',
        f'        (name "{_escape_string(pin_name or pin.display_name)}" (effects (font (size {font:.2f} {font:.2f}))))',
        f'        (number "{_escape_string(pin.number)}" (effects (font (size {font:.2f} {font:.2f}))))',
        "      )",
    ]


def _pin_sort_key(pin: Pin) -> tuple[int, str]:
    try:
        return (int(pin.number), pin.number)
    except ValueError:
        return (10**9, pin.number)


def _escape_atom(value: str) -> str:
    return value.replace("\\", "_").replace('"', "_")


def _escape_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')
