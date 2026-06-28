from __future__ import annotations

from pathlib import Path
import json
import shutil
import subprocess

from ...models import CheckResult, load_ir, save_ir


def run_review(work_dir: Path) -> list[CheckResult]:
    ir = load_ir(work_dir / "part.json")
    checks: list[CheckResult] = []
    checks.extend(_data_checks(ir))
    checks.extend(_artifact_checks(work_dir))
    ir.checks = checks
    save_ir(ir, work_dir / "part.json")
    write_report(work_dir, checks)
    return checks


def _data_checks(ir) -> list[CheckResult]:
    checks: list[CheckResult] = []
    if ir.pins:
        checks.append(CheckResult("PASS", f"Extracted {len(ir.pins)} pins"))
    else:
        checks.append(CheckResult("FAIL", "No pins extracted"))
    numbers = [pin.number for pin in ir.pins]
    duplicates = sorted({number for number in numbers if numbers.count(number) > 1})
    if duplicates:
        checks.append(CheckResult("FAIL", "Duplicate pin numbers", {"pins": duplicates}))
    elif ir.pins:
        checks.append(CheckResult("PASS", "Pin numbers are unique"))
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
    return checks


def _artifact_checks(work_dir: Path) -> list[CheckResult]:
    checks: list[CheckResult] = []
    kipart_csv = work_dir / "pins.kipart.csv"
    symbol = work_dir / "symbol.kicad_sym"
    if kipart_csv.exists():
        checks.append(CheckResult("PASS", "Generated pins.kipart.csv"))
    else:
        checks.append(CheckResult("WARN", "pins.kipart.csv was not generated"))
    if symbol.exists():
        checks.append(CheckResult("PASS", "Generated symbol.kicad_sym"))
        svg_result = export_symbol_svg(work_dir, symbol)
        checks.append(svg_result)
    else:
        checks.append(CheckResult("WARN", "symbol.kicad_sym was not generated"))
    candidates = work_dir / "footprint_candidates.json"
    if candidates.exists():
        data = json.loads(candidates.read_text(encoding="utf-8"))
        if data:
            checks.append(CheckResult("PASS", f"Found {len(data)} footprint candidates"))
        else:
            checks.append(CheckResult("WARN", "No footprint candidates found"))
    return checks


def export_symbol_svg(work_dir: Path, symbol: Path) -> CheckResult:
    kicad_cli = shutil.which("kicad-cli")
    if kicad_cli is None:
        return CheckResult("WARN", "KiCad CLI is not installed; skipped SVG export")
    out_dir = work_dir / "symbol-svg"
    out_dir.mkdir(exist_ok=True)
    result = subprocess.run(
        [kicad_cli, "sym", "export", "svg", "-o", str(out_dir), str(symbol)],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode != 0:
        return CheckResult("WARN", "KiCad CLI SVG export failed", {"stderr": result.stderr.strip()})
    return CheckResult("PASS", "KiCad CLI exported symbol SVG", {"output": str(out_dir)})


def write_report(work_dir: Path, checks: list[CheckResult]) -> None:
    lines = ["# Review Report", "", "## Summary", ""]
    for check in checks:
        lines.append(f"{check.level} {check.message}")
        if check.context:
            lines.append(f"  Context: `{json.dumps(check.context, ensure_ascii=False)}`")
    lines.extend(["", "## Artifacts", ""])
    for name in [
        "part.json",
        "pins.csv",
        "pins.kipart.csv",
        "symbol-decision.json",
        "symbol.kicad_sym",
        "footprint_candidates.json",
        "pipeline-log.jsonl",
        "pipeline-report.md",
    ]:
        if (work_dir / name).exists():
            lines.append(f"- {name}")
    for extraction in sorted(work_dir.glob("*-extraction.json")):
        lines.append(f"- {extraction.name}")
    evidence_dir = work_dir / "evidence"
    if evidence_dir.exists():
        lines.append("- evidence/")
    (work_dir / "review-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
