from __future__ import annotations

from pathlib import Path
import csv
import shutil
import subprocess

from .models import PartIR, load_ir


def write_kipart_csv(ir: PartIR, path: Path, footprint: str = "") -> None:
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
        writer.writerow([])
        writer.writerow(["Pin", "Unit", "Type", "Name", "Side", "Style", "Hidden"])
        for pin in ir.pins:
            writer.writerow(
                [
                    pin.number,
                    pin.unit,
                    pin.electrical_type,
                    pin.display_name or pin.name,
                    pin.side,
                    pin.style,
                    "Y" if pin.hidden else "",
                ]
            )


def _footprint_filter(footprint: str) -> str:
    if not footprint or ":" not in footprint:
        return ""
    return footprint.split(":", 1)[1].replace("_", "*")


def generate_symbol(work_dir: Path, footprint: str = "", run_kipart: bool = True) -> list[str]:
    ir = load_ir(work_dir / "part.json")
    warnings: list[str] = []
    kipart_csv = work_dir / "pins.kipart.csv"
    write_kipart_csv(ir, kipart_csv, footprint=footprint)
    if not run_kipart:
        return warnings
    kipart = shutil.which("kipart")
    if kipart is None:
        return ["KiPart is not installed; wrote pins.kipart.csv but skipped .kicad_sym generation."]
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
    return warnings

