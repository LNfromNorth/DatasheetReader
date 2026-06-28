from __future__ import annotations

from pathlib import Path
import csv
import sys
import shutil
import subprocess

from .config import SymbolLayoutConfig
from .kicad_symbol_writer import write_kicad_symbol
from .models import PartIR, load_ir


def write_kipart_csv(ir: PartIR, path: Path, footprint: str = "") -> None:
    write_kipart_csv_with_options(ir, path, footprint=footprint)


def write_kipart_csv_with_options(
    ir: PartIR,
    path: Path,
    footprint: str = "",
    pin_name_mode: str = "full",
    split_units: bool = True,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([ir.part.mpn])
        writer.writerow(["Reference:", "U"])
        writer.writerow(["Value:", ir.part.mpn])
        writer.writerow(["Footprint:", footprint])
        writer.writerow(["Datasheet:", ir.part.datasheet_url or ir.part.datasheet_file])
        writer.writerow(["Description:", ir.part.description])
        writer.writerow(["Filters:", _footprint_filter(footprint)])
        writer.writerow(["Pin", "Name", "Type", "Side", "Unit", "Style", "Hidden"])
        for pin in ir.pins:
            writer.writerow(
                [
                    pin.number,
                    _pin_label(pin, pin_name_mode),
                    pin.electrical_type,
                    pin.side,
                    pin.unit if split_units else "Unit",
                    pin.style,
                    "Y" if pin.hidden else "",
                ]
            )


def _footprint_filter(footprint: str) -> str:
    if not footprint or ":" not in footprint:
        return ""
    return footprint.split(":", 1)[1].replace("_", "*")


def generate_symbol(
    work_dir: Path,
    footprint: str = "",
    run_kipart: bool = True,
    layout: SymbolLayoutConfig | None = None,
) -> list[str]:
    ir = load_ir(work_dir / "part.json")
    warnings: list[str] = []
    kipart_csv = work_dir / "pins.kipart.csv"
    layout = layout or SymbolLayoutConfig()
    write_kipart_csv_with_options(
        ir,
        kipart_csv,
        footprint=footprint,
        pin_name_mode=layout.pin_name_mode,
        split_units=layout.split_units,
    )
    if not run_kipart:
        write_kicad_symbol(ir, work_dir / "symbol.kicad_sym", footprint=footprint, layout=layout)
        return warnings
    kipart = _find_kipart()
    if kipart is None:
        write_kicad_symbol(ir, work_dir / "symbol.kicad_sym", footprint=footprint, layout=layout)
        return ["KiPart is not installed; wrote symbol.kicad_sym with the internal fallback writer."]
    output = work_dir / "symbol.kicad_sym"
    result = subprocess.run(
        [kipart, str(kipart_csv), "-o", str(output), "-w"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode != 0:
        warnings.append(f"KiPart failed: {result.stderr.strip() or result.stdout.strip()}")
        write_kicad_symbol(ir, output, footprint=footprint, layout=layout)
        warnings.append("Wrote symbol.kicad_sym with the internal fallback writer.")
    return warnings


def _find_kipart() -> str | None:
    kipart = shutil.which("kipart")
    if kipart:
        return kipart
    candidate = Path(sys.executable).parent / "kipart"
    if candidate.exists():
        return str(candidate)
    return None


def _pin_label(pin, mode: str) -> str:
    if mode == "primary":
        return pin.display_name or pin.name
    return pin.name or pin.display_name
