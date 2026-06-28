from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path
import json
import re

from ...models import load_ir


@dataclass
class FootprintInfo:
    lib: str
    name: str
    path: str
    pad_count: int
    family: str
    pitch_mm: float | None = None
    body_size_mm: list[float] | None = None
    exposed_pad: bool = False

    @property
    def ref(self) -> str:
        return f"{self.lib}:{self.name}"


PAD_RE = re.compile(r"\(\s*pad\s+\"?([^\"\s)]+)\"?", re.I)
PITCH_RE = re.compile(r"[_-]P([0-9]+(?:\.[0-9]+)?)mm", re.I)
SIZE_RE = re.compile(r"[_-]([0-9]+(?:\.[0-9]+)?)x([0-9]+(?:\.[0-9]+)?)mm", re.I)


def index_footprints(root: Path) -> list[FootprintInfo]:
    infos: list[FootprintInfo] = []
    for mod in root.rglob("*.kicad_mod"):
        lib = mod.parent.name.removesuffix(".pretty")
        text = mod.read_text(encoding="utf-8", errors="replace")
        pads = PAD_RE.findall(text)
        unique_pads = {pad for pad in pads if pad and pad not in {"\"\""}}
        name = mod.stem
        pitch_match = PITCH_RE.search(name)
        size_match = SIZE_RE.search(name)
        infos.append(
            FootprintInfo(
                lib=lib,
                name=name,
                path=str(mod),
                pad_count=len(unique_pads),
                family=name.split("_", 1)[0],
                pitch_mm=float(pitch_match.group(1)) if pitch_match else None,
                body_size_mm=[float(size_match.group(1)), float(size_match.group(2))] if size_match else None,
                exposed_pad=bool(re.search(r"(EP|ExposedPad|Thermal)", name, re.I)),
            )
        )
    return infos


def match_footprints(work_dir: Path, library_root: Path, limit: int = 10) -> list[dict]:
    ir = load_ir(work_dir / "part.json")
    infos = index_footprints(library_root)
    expected_pins = len(ir.pins)
    expected_packages = ir.packages
    expected = expected_packages[0] if expected_packages else None
    candidates: list[dict] = []
    for info in infos:
        score = 0.0
        matches: list[str] = []
        warnings: list[str] = []
        if expected_pins and info.pad_count == expected_pins:
            score += 0.4
            matches.append("pin_count")
        elif expected_pins:
            warnings.append(f"pad count {info.pad_count} differs from pin count {expected_pins}")
        if expected and expected.package_family:
            if expected.package_family.upper() in info.family.upper() or info.family.upper() in expected.package_family.upper():
                score += 0.25
                matches.append("family")
            else:
                warnings.append(f"package family differs: {expected.package_family} vs {info.family}")
        if expected and expected.pitch_mm and info.pitch_mm:
            if abs(expected.pitch_mm - info.pitch_mm) < 0.001:
                score += 0.2
                matches.append("pitch")
            else:
                warnings.append(f"pitch differs: {expected.pitch_mm} vs {info.pitch_mm}")
        if expected and expected.body_size_mm and info.body_size_mm:
            if all(abs(a - b) < 0.05 for a, b in zip(expected.body_size_mm, info.body_size_mm)):
                score += 0.15
                matches.append("body_size")
            else:
                warnings.append(f"body size differs: {expected.body_size_mm} vs {info.body_size_mm}")
        if score > 0:
            candidates.append(
                {
                    "footprint": info.ref,
                    "score": round(score, 3),
                    "matches": matches,
                    "warnings": warnings,
                    "metadata": asdict(info),
                }
            )
    candidates.sort(key=lambda item: item["score"], reverse=True)
    output = candidates[:limit]
    (work_dir / "footprint_candidates.json").write_text(
        json.dumps(output, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return output

