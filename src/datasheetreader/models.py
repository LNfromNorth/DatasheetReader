from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import json


@dataclass
class SourceRef:
    page: int | None = None
    bbox: list[float] | None = None
    kind: str = "unknown"
    text: str = ""


@dataclass
class Pin:
    number: str
    name: str
    display_name: str = ""
    functions: list[str] = field(default_factory=list)
    electrical_type: str = "unspecified"
    unit: str = "Unit"
    side: str = "left"
    style: str = "line"
    hidden: bool = False
    description: str = ""
    source: SourceRef = field(default_factory=SourceRef)
    confidence: float = 0.0
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.display_name:
            self.display_name = self.name
        if not self.functions:
            self.functions = [self.name]


@dataclass
class PackageCandidate:
    package_family: str = ""
    pin_count: int | None = None
    pitch_mm: float | None = None
    body_size_mm: list[float] | None = None
    lead_span_mm: list[float] | None = None
    exposed_pad: bool | None = None
    manufacturer_package_code: str = ""
    source: SourceRef = field(default_factory=SourceRef)
    confidence: float = 0.0


@dataclass
class EvidencePage:
    page: int
    roles: list[str]
    score: float
    text_excerpt: str = ""
    image: str | None = None
    pdf: str | None = None


@dataclass
class CheckResult:
    level: str
    message: str
    context: dict[str, Any] = field(default_factory=dict)


@dataclass
class DatasheetPart:
    mpn: str = "UNKNOWN_PART"
    manufacturer: str = ""
    description: str = ""
    datasheet_file: str = ""
    datasheet_url: str | None = None
    datasheet_revision: str | None = None


@dataclass
class SymbolDecision:
    split_units: bool | None = None
    strategy: str = "auto"
    rationale: str = ""
    source: str = "none"
    confidence: float = 0.0
    indicators: dict[str, Any] = field(default_factory=dict)


@dataclass
class PartIR:
    part: DatasheetPart = field(default_factory=DatasheetPart)
    packages: list[PackageCandidate] = field(default_factory=list)
    pins: list[Pin] = field(default_factory=list)
    evidence_pages: list[EvidencePage] = field(default_factory=list)
    checks: list[CheckResult] = field(default_factory=list)
    symbol_decision: SymbolDecision = field(default_factory=SymbolDecision)


def _from_source(data: dict[str, Any] | None) -> SourceRef:
    return SourceRef(**(data or {}))


def pin_from_dict(data: dict[str, Any]) -> Pin:
    copied = dict(data)
    copied["source"] = _from_source(copied.get("source"))
    return Pin(**copied)


def package_from_dict(data: dict[str, Any]) -> PackageCandidate:
    copied = dict(data)
    copied["source"] = _from_source(copied.get("source"))
    return PackageCandidate(**copied)


def ir_to_dict(ir: PartIR) -> dict[str, Any]:
    return asdict(ir)


def ir_from_dict(data: dict[str, Any]) -> PartIR:
    part_data = data.get("part", {})
    if "datasheet" in part_data:
        datasheet = part_data.get("datasheet") or {}
        part_data = {
            "mpn": part_data.get("mpn", "UNKNOWN_PART"),
            "manufacturer": part_data.get("manufacturer", ""),
            "description": part_data.get("description", ""),
            "datasheet_file": datasheet.get("file", ""),
            "datasheet_url": datasheet.get("url"),
            "datasheet_revision": datasheet.get("revision"),
        }
    return PartIR(
        part=DatasheetPart(**part_data),
        packages=[package_from_dict(item) for item in data.get("packages", [])],
        pins=[pin_from_dict(item) for item in data.get("pins", [])],
        evidence_pages=[EvidencePage(**item) for item in data.get("evidence_pages", [])],
        checks=[CheckResult(**item) for item in data.get("checks", [])],
        symbol_decision=SymbolDecision(**(data.get("symbol_decision") or {})),
    )


def load_ir(path: Path) -> PartIR:
    return ir_from_dict(json.loads(path.read_text(encoding="utf-8")))


def save_ir(ir: PartIR, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ir_to_dict(ir), ensure_ascii=False, indent=2), encoding="utf-8")
