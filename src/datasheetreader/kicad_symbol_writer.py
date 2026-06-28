from __future__ import annotations

from pathlib import Path

from .models import PartIR, Pin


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


def write_kicad_symbol(ir: PartIR, path: Path, footprint: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    symbol_name = _escape_atom(ir.part.mpn or "GeneratedPart")
    pins = sorted(ir.pins, key=_pin_sort_key)
    left = [pin for pin in pins if pin.side == "left"]
    right = [pin for pin in pins if pin.side == "right"]
    top = [pin for pin in pins if pin.side == "top"]
    bottom = [pin for pin in pins if pin.side == "bottom"]
    body_width = max(30.48, 2.54 * max(len(top), len(bottom), 8))
    body_height = max(30.48, 2.54 * max(len(left), len(right), 8))
    half_w = body_width / 2.0
    half_h = body_height / 2.0
    lines = [
        '(kicad_symbol_lib (version 20231120) (generator "datasheetreader")',
        f'  (symbol "{symbol_name}"',
        '    (pin_names (offset 1.016))',
        '    (exclude_from_sim no)',
        '    (in_bom yes)',
        '    (on_board yes)',
        f'    (property "Reference" "U" (at {-half_w:.2f} {-(half_h + 5.08):.2f} 0)',
        '      (effects (font (size 1.27 1.27)))',
        "    )",
        f'    (property "Value" "{_escape_string(ir.part.mpn)}" (at {-half_w:.2f} {half_h + 5.08:.2f} 0)',
        '      (effects (font (size 1.27 1.27)))',
        "    )",
        f'    (property "Footprint" "{_escape_string(footprint)}" (at 0 0 0)',
        '      (effects (font (size 1.27 1.27)) hide)',
        "    )",
        f'    (property "Datasheet" "{_escape_string(ir.part.datasheet_url or ir.part.datasheet_file)}" (at 0 0 0)',
        '      (effects (font (size 1.27 1.27)) hide)',
        "    )",
        '    (symbol "{}_0_1"'.format(symbol_name),
        f'      (rectangle (start {-half_w:.2f} {half_h:.2f}) (end {half_w:.2f} {-half_h:.2f})',
        '        (stroke (width 0.254) (type default))',
        '        (fill (type background))',
        "      )",
    ]
    lines.extend(_pin_lines(left, "left", -half_w, half_h))
    lines.extend(_pin_lines(right, "right", half_w, half_h))
    lines.extend(_pin_lines(top, "top", -half_w, half_h))
    lines.extend(_pin_lines(bottom, "bottom", -half_w, -half_h))
    lines.extend(["    )", "  )", ")"])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _pin_lines(pins: list[Pin], side: str, start_x: float, start_y: float) -> list[str]:
    lines: list[str] = []
    count = len(pins)
    if count == 0:
        return lines
    spacing = 2.54
    if side in {"left", "right"}:
        y0 = ((count - 1) * spacing) / 2.0
        x = start_x - 5.08 if side == "left" else start_x + 5.08
        for idx, pin in enumerate(pins):
            y = y0 - idx * spacing
            lines.extend(_single_pin(pin, x, y, side))
    else:
        x0 = -((count - 1) * spacing) / 2.0
        y = start_y + 5.08 if side == "top" else start_y - 5.08
        for idx, pin in enumerate(pins):
            x = x0 + idx * spacing
            lines.extend(_single_pin(pin, x, y, side))
    return lines


def _single_pin(pin: Pin, x: float, y: float, side: str) -> list[str]:
    pin_type = PIN_TYPE_MAP.get(pin.electrical_type, "unspecified")
    rotation = PIN_ROTATION[side]
    return [
        f'      (pin {pin_type} line (at {x:.2f} {y:.2f} {rotation}) (length 5.08)',
        f'        (name "{_escape_string(pin.display_name or pin.name)}" (effects (font (size 1.27 1.27))))',
        f'        (number "{_escape_string(pin.number)}" (effects (font (size 1.27 1.27))))',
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
