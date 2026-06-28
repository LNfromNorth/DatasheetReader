"""KiCad backend — reference implementation of the Backend interface.

Uses KiPart for symbol generation (with internal S-expression writer as
fallback), KiCad footprint libraries for package matching, and kicad-cli
for SVG export.
"""
from __future__ import annotations

from pathlib import Path
import json
import shutil
import subprocess

from ..base import Backend
from ...config import SymbolLayoutConfig
from ...models import CheckResult, PartIR

from . import footprint as _footprint
from . import review as _review
from . import symbol as _symbol


class KiCadBackend(Backend):
    """KiCad EDA tool backend."""

    name = "kicad"

    # -- Phase 2: Pin table ----------------------------------------------------

    def generate_pin_table(self, ir: PartIR, work_dir: Path) -> Path | None:
        path = work_dir / "pins.kipart.csv"
        _symbol.write_kipart_csv(ir, path)
        return path

    # -- Phase 4: Symbol generation --------------------------------------------

    def generate_symbol(
        self,
        ir: PartIR,
        work_dir: Path,
        layout: SymbolLayoutConfig,
        footprint: str = "",
    ) -> list[str]:
        return _symbol.generate_symbol(ir, work_dir, layout, footprint=footprint)

    def generate_symbol_variants(
        self,
        ir: PartIR,
        work_dir: Path,
        layout: SymbolLayoutConfig,
        footprint: str = "",
    ) -> list[str]:
        return _symbol.generate_symbol_variants(ir, work_dir, layout, footprint=footprint)

    # -- Phase 5: Footprint matching -------------------------------------------

    def match_footprints(
        self,
        ir: PartIR,
        work_dir: Path,
        library_paths: list[str],
    ) -> list[dict]:
        candidates: list[dict] = []
        for lib_root in library_paths:
            if not lib_root:
                continue
            root = Path(lib_root).expanduser()
            if root.exists():
                candidates = _footprint.match_footprints(work_dir, root)
                if candidates:
                    break
        return candidates

    # -- Phase 6: Review -------------------------------------------------------

    def run_review(self, ir: PartIR, work_dir: Path) -> list[CheckResult]:
        # Data integrity checks (provider-agnostic)
        checks: list[CheckResult] = []
        checks.extend(super().run_review(ir, work_dir))

        # Low confidence / missing evidence warnings
        missing_evidence = [pin.number for pin in ir.pins if pin.source.page is None]
        if missing_evidence:
            checks.append(CheckResult("WARN", "Some pins have no page evidence", {"pins": missing_evidence}))
        low_confidence = [pin.number for pin in ir.pins if pin.confidence < 0.7]
        if low_confidence:
            checks.append(CheckResult("WARN", "Some pins need human confirmation", {"pins": low_confidence}))
        if ir.evidence_pages:
            checks.append(CheckResult("PASS", f"Selected {len(ir.evidence_pages)} evidence pages"))
        else:
            checks.append(CheckResult("WARN", "No evidence pages selected"))

        # Artifact checks
        kipart_csv = work_dir / "pins.kipart.csv"
        symbol = work_dir / "symbol.kicad_sym"
        if kipart_csv.exists():
            checks.append(CheckResult("PASS", "Generated pins.kipart.csv"))
        else:
            checks.append(CheckResult("WARN", "pins.kipart.csv was not generated"))
        if symbol.exists():
            checks.append(CheckResult("PASS", "Generated symbol.kicad_sym"))
            svg_result = _export_svg(work_dir, symbol, subdir="")
            checks.append(svg_result)
            # Also export variant SVGs if they exist
            for variant_name in ["symbol_single.kicad_sym", "symbol_split.kicad_sym"]:
                variant_path = work_dir / variant_name
                if variant_path.exists():
                    variant_svg = _export_svg(work_dir, variant_path,
                                              subdir=variant_name.replace(".kicad_sym", ""))
                    checks.append(variant_svg)
        else:
            checks.append(CheckResult("WARN", "symbol.kicad_sym was not generated"))

        # Footprint candidates
        candidates = work_dir / "footprint_candidates.json"
        if candidates.exists():
            data = json.loads(candidates.read_text(encoding="utf-8"))
            if data:
                checks.append(CheckResult("PASS", f"Found {len(data)} footprint candidates"))
            else:
                checks.append(CheckResult("WARN", "No footprint candidates found"))

        # Write report
        ir.checks = checks
        _write_report(work_dir, checks)
        return checks


def _export_svg(work_dir: Path, symbol: Path, subdir: str = "") -> CheckResult:
    kicad_cli = shutil.which("kicad-cli")
    if kicad_cli is None:
        return CheckResult("WARN", "KiCad CLI is not installed; skipped SVG export")
    out_dir = work_dir / "symbol-svg" / subdir if subdir else work_dir / "symbol-svg"
    out_dir.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [kicad_cli, "sym", "export", "svg", "-o", str(out_dir), str(symbol)],
        text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    if result.returncode != 0:
        return CheckResult("WARN", f"KiCad CLI SVG export failed for {subdir or 'primary'}",
                           {"stderr": result.stderr.strip()})
    return CheckResult("PASS", f"KiCad CLI exported {subdir or 'primary'} symbol SVG",
                       {"output": str(out_dir)})


def _write_report(work_dir: Path, checks: list[CheckResult]) -> None:
    lines = ["# Review Report", "", "## Summary", ""]
    for check in checks:
        lines.append(f"{check.level} {check.message}")
        if check.context:
            lines.append(f"  Context: `{json.dumps(check.context, ensure_ascii=False)}`")
    lines.extend(["", "## Artifacts", ""])
    for name in [
        "part.json", "pins.csv", "pins.kipart.csv", "symbol-decision.json",
        "symbol.kicad_sym", "footprint_candidates.json",
        "pipeline-log.jsonl", "pipeline-report.md",
    ]:
        if (work_dir / name).exists():
            lines.append(f"- {name}")
    for extraction in sorted(work_dir.glob("*-extraction.json")):
        lines.append(f"- {extraction.name}")
    evidence_dir = work_dir / "evidence"
    if evidence_dir.exists():
        lines.append("- evidence/")
    (work_dir / "review-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
