"""KiCad symbol generation via KiPart (with internal writer fallback)."""
from __future__ import annotations

from pathlib import Path
import csv
import shutil
import subprocess
import sys

from ...config import SymbolLayoutConfig
from ...models import PartIR
from .writer import write_kicad_symbol


def write_kipart_csv(
    ir: PartIR,
    path: Path,
    footprint: str = "",
    pin_name_mode: str = "full",
    split_units: bool = True,
) -> None:
    """Write a KiPart-compatible CSV pin table."""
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
            writer.writerow([
                pin.number,
                _pin_label(pin, pin_name_mode),
                pin.electrical_type,
                pin.side,
                pin.unit if split_units else "Unit",
                pin.style,
                "Y" if pin.hidden else "",
            ])


def generate_symbol(
    ir: PartIR,
    work_dir: Path,
    layout: SymbolLayoutConfig,
    footprint: str = "",
    run_kipart: bool = True,
) -> list[str]:
    """Generate a KiCad .kicad_sym file.

    Tries KiPart first; falls back to the internal S-expression writer.
    """
    warnings: list[str] = []
    kipart_csv = work_dir / "pins.kipart.csv"
    write_kipart_csv(ir, kipart_csv, footprint=footprint,
                     pin_name_mode=layout.pin_name_mode,
                     split_units=layout.split_units)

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
        text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    if result.returncode != 0 or not output.exists():
        if result.returncode != 0:
            warnings.append(f"KiPart failed: {result.stderr.strip() or result.stdout.strip()}")
        else:
            warnings.append("KiPart succeeded but no output file was produced.")
        write_kicad_symbol(ir, output, footprint=footprint, layout=layout)
        warnings.append("Wrote symbol.kicad_sym with the internal fallback writer.")
    return warnings


def generate_symbol_variants(
    ir: PartIR,
    work_dir: Path,
    layout: SymbolLayoutConfig,
    footprint: str = "",
    run_kipart: bool = True,
) -> list[str]:
    """Generate both split-unit and single-unit .kicad_sym variants."""
    warnings: list[str] = []
    primary_split = layout.split_units

    # Primary variant
    layout.split_units = primary_split
    warnings.extend(_generate_one(ir, work_dir, footprint, run_kipart, layout,
                                  kipart_csv=work_dir / "pins.kipart.csv",
                                  output_sym=work_dir / "symbol.kicad_sym",
                                  label="primary"))

    # Opposite variant
    opposite_split = not primary_split
    suffix = "split" if opposite_split else "single"
    layout.split_units = opposite_split
    warnings.extend(_generate_one(ir, work_dir, footprint, run_kipart, layout,
                                  kipart_csv=work_dir / f"pins.kipart.{suffix}.csv",
                                  output_sym=work_dir / f"symbol_{suffix}.kicad_sym",
                                  label=suffix))

    layout.split_units = primary_split
    return warnings


def _generate_one(
    ir: PartIR, work_dir: Path, footprint: str, run_kipart: bool,
    layout: SymbolLayoutConfig, kipart_csv: Path, output_sym: Path, label: str,
) -> list[str]:
    warnings: list[str] = []
    write_kipart_csv(ir, kipart_csv, footprint=footprint,
                     pin_name_mode=layout.pin_name_mode,
                     split_units=layout.split_units)
    if not run_kipart:
        write_kicad_symbol(ir, output_sym, footprint=footprint, layout=layout)
        return warnings
    kipart = _find_kipart()
    if kipart is None:
        write_kicad_symbol(ir, output_sym, footprint=footprint, layout=layout)
        warnings.append(f"KiPart not installed; wrote {label} symbol with fallback writer.")
        return warnings
    result = subprocess.run(
        [kipart, str(kipart_csv), "-o", str(output_sym), "-w"],
        text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    if result.returncode != 0 or not output_sym.exists():
        if result.returncode != 0:
            warnings.append(f"KiPart failed for {label}: {result.stderr.strip() or result.stdout.strip()}")
        else:
            warnings.append(f"KiPart succeeded for {label} but no output file was produced.")
        write_kicad_symbol(ir, output_sym, footprint=footprint, layout=layout)
        warnings.append(f"Wrote {label} symbol with fallback writer.")
    return warnings


def _find_kipart() -> str | None:
    kipart = shutil.which("kipart")
    if kipart:
        return kipart
    candidate = Path(sys.executable).parent / "kipart"
    if candidate.exists():
        return str(candidate)
    return None


def _footprint_filter(footprint: str) -> str:
    if not footprint or ":" not in footprint:
        return ""
    return footprint.split(":", 1)[1].replace("_", "*")


def _pin_label(pin, mode: str) -> str:
    if mode == "primary":
        return pin.display_name or pin.name
    return pin.name or pin.display_name


# Alias for backward compatibility
write_kipart_csv_with_options = write_kipart_csv
