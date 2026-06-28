"""Abstract base class for EDA tool backends.

A backend encapsulates all EDA-tool-specific operations:
  - Pin table generation (backend-specific CSV/table format)
  - Symbol generation
  - Footprint matching
  - Review checks

To add a new EDA tool (e.g. Altium, Eagle, EasyEDA), subclass Backend
and implement these methods. See backend/kicad/ for the reference
implementation.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from ..config import SymbolLayoutConfig
from ..models import CheckResult, PartIR


class Backend(ABC):
    """Abstract backend for EDA tool symbol/footprint generation."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique backend identifier (e.g. 'kicad', 'altium')."""
        ...

    # -- Phase 2 (optional): backend-specific pin table ------------------------

    def generate_pin_table(self, ir: PartIR, work_dir: Path) -> Path | None:
        """Generate a backend-specific pin description table.

        The default implementation does nothing. Override to produce a
        backend-native pin table (e.g. KiPart CSV for KiCad).

        Returns the path to the generated file, or None if not applicable.
        """
        return None

    # -- Phase 4: symbol generation ---------------------------------------------

    @abstractmethod
    def generate_symbol(
        self,
        ir: PartIR,
        work_dir: Path,
        layout: SymbolLayoutConfig,
        footprint: str = "",
    ) -> list[str]:
        """Generate the EDA symbol file(s).

        Must write at least one symbol file to work_dir. Returns a list of
        warning strings (empty if successful).

        The default location is work_dir / 'symbol.<ext>' where <ext> is
        backend-specific.
        """
        ...

    def generate_symbol_variants(
        self,
        ir: PartIR,
        work_dir: Path,
        layout: SymbolLayoutConfig,
        footprint: str = "",
    ) -> list[str]:
        """Generate both split-unit and single-unit symbol variants.

        Default implementation generates only the primary variant. Override
        to produce alternative layouts.
        """
        return self.generate_symbol(ir, work_dir, layout, footprint=footprint)

    # -- Phase 5: footprint matching -------------------------------------------

    def match_footprints(
        self,
        ir: PartIR,
        work_dir: Path,
        library_paths: list[str],
    ) -> list[dict]:
        """Match the extracted part against available footprint libraries.

        Default implementation does nothing. Override to search
        backend-specific footprint libraries.

        Returns a list of candidate dicts with at least 'footprint' and
        'score' keys.
        """
        return []

    # -- Phase 6: review -------------------------------------------------------

    def run_review(self, ir: PartIR, work_dir: Path) -> list[CheckResult]:
        """Run consistency checks and generate a review report.

        Default implementation runs basic data checks. Override to add
        backend-specific validation (e.g. KiCad CLI SVG export, DRC).
        """
        checks: list[CheckResult] = []
        if ir.pins:
            checks.append(CheckResult("PASS", f"Extracted {len(ir.pins)} pins"))
        else:
            checks.append(CheckResult("FAIL", "No pins extracted"))
        numbers = [pin.number for pin in ir.pins]
        duplicates = sorted({n for n in numbers if numbers.count(n) > 1})
        if duplicates:
            checks.append(CheckResult("FAIL", "Duplicate pin numbers", {"pins": duplicates}))
        elif ir.pins:
            checks.append(CheckResult("PASS", "Pin numbers are unique"))
        return checks
