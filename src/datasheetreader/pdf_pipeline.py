from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

import json
import re
import shutil

from .models import CheckResult, DatasheetPart, EvidencePage, PartIR, save_ir


PIN_KEYWORDS = {
    "pin",
    "pinout",
    "pin configuration",
    "pin assignment",
    "terminal",
    "ball",
    "signal",
    "function",
    "description",
}
PACKAGE_KEYWORDS = {
    "package",
    "mechanical",
    "dimension",
    "outline",
    "land pattern",
    "recommended footprint",
    "solder",
    "thermal",
    "exposed pad",
    "courtyard",
    "pitch",
}
ORDERING_KEYWORDS = {
    "ordering information",
    "package code",
    "part number",
    "device summary",
    "available in",
}


@dataclass
class PageIndex:
    page: int
    text: str
    roles: list[str]
    score: float
    image: str | None = None
    pdf: str | None = None
    tables: list[str] = field(default_factory=list)


def _fitz_module():
    try:
        import fitz  # type: ignore
    except Exception:
        return None
    return fitz


def _score(text: str, keywords: Iterable[str]) -> float:
    lower = text.lower()
    hits = sum(1 for keyword in keywords if keyword in lower)
    return min(1.0, hits / 4.0)


def classify_page(text: str) -> tuple[list[str], float]:
    lower = text.lower()
    role_scores = {
        "table_of_contents": 0.0,
        "pin_assignment": 0.0,
        "pin_description": 0.0,
        "pinout_diagram": 0.0,
        "package_reference": 0.0,
        "mechanical_drawing": 0.0,
        "land_pattern": 0.0,
        "ordering": _score(text, ORDERING_KEYWORDS),
    }
    if _looks_like_table_of_contents(text):
        return ["table_of_contents"], 0.8
    if _looks_like_pin_assignment_text(text):
        role_scores["pin_assignment"] = 0.9
    elif re.search(r"\bpin no\.\b", lower) and re.search(r"\btype\b", lower):
        role_scores["pin_assignment"] = 0.45
    if re.search(r"\bpin descriptions?\b|pin name\s*\|?\s*pin no\.?\s*\|?\s*type\s*\|?\s*description", lower):
        role_scores["pin_description"] = 0.75
    elif _looks_like_pin_description_text(text):
        role_scores["pin_description"] = 0.65
    if re.search(r"\bfigure\b.{0,80}\bpin assignments?\b|lqfp[- ]?\d+|package size", lower, re.S):
        role_scores["pinout_diagram"] = 0.65
        role_scores["package_reference"] = max(role_scores["package_reference"], 0.55)
    package_score = _score(text, PACKAGE_KEYWORDS)
    if package_score >= 0.25:
        role_scores["mechanical_drawing"] = package_score
    if re.search(r"\bland pattern\b|recommended footprint|recommended land|solder paste", lower):
        role_scores["land_pattern"] = 0.85
    roles = [role for role, score in role_scores.items() if score >= 0.25]
    if "pin_assignment" in roles and "pin_table" not in roles:
        roles.append("pin_table")
    score = max(role_scores.values(), default=0.0)
    return roles, round(score, 3)


def _looks_like_table_of_contents(text: str) -> bool:
    lower = text.lower()
    if "contents" not in lower and "table of contents" not in lower:
        return False
    section_lines = re.findall(r"^\s*\d+(?:\.\d+)*\s+.+?\s+\d+\s*$", text, re.M)
    dotted_lines = re.findall(r"\.{4,}\s*\d+\s*$", text, re.M)
    return len(section_lines) + len(dotted_lines) >= 4


def _looks_like_pin_assignment_text(text: str) -> bool:
    if "description" in text.lower() and "pin assignments table" not in text.lower():
        return False
    if not re.search(r"name\s*\|?\s*pin no\.?\s*\|?\s*type", text, re.I):
        return False
    rows = re.findall(r"\b[A-Z0-9_/\-]+\s*\|\s*\d+\s*\|\s*[A-Z/ ]+\b", text)
    return len(rows) >= 3


def _looks_like_pin_description_text(text: str) -> bool:
    lower = text.lower()
    has_pin_header = bool(re.search(r"\b(pin|pad)\s*(name|no\.?|number)?\b", lower))
    has_function_header = bool(re.search(r"\b(function|description|signal|type|reset|analog|rtc)\b", lower))
    gpio_hits = len(re.findall(r"\b(?:gpio|io)\s*\d+\b", lower))
    table_rows = len(re.findall(r"\|", text))
    return (has_pin_header and has_function_header and gpio_hits >= 2) or (gpio_hits >= 6 and table_rows >= 8)


def ingest_pdf(
    pdf_path: Path,
    out_dir: Path,
    part_name: str | None = None,
    top_pages: int = 12,
    review_roles: list[str] | None = None,
) -> PartIR:
    source_pdf_path = pdf_path
    review_role_set = set(
        review_roles
        or [
            "pin_assignment",
            "pin_description",
            "pinout_diagram",
            "package_reference",
            "mechanical_drawing",
            "land_pattern",
        ]
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    evidence_dir = out_dir / "evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    page_indexes: list[PageIndex] = []
    fitz = _fitz_module()
    if fitz is None:
        ir = PartIR(part=DatasheetPart(mpn=part_name or pdf_path.stem, datasheet_file=str(pdf_path)))
        ir.checks.append(
            CheckResult(
                "WARN",
                "PyMuPDF is not installed; PDF pages were not indexed.",
                {"dependency": "PyMuPDF"},
            )
        )
        save_ir(ir, out_dir / "part.json")
        return ir

    doc = fitz.open(pdf_path)
    for idx, page in enumerate(doc, start=1):
        text = page.get_text("text") or ""
        tables = _extract_table_texts(page)
        classifier_text = text + "\n" + "\n".join(tables)
        roles, score = classify_page(classifier_text)
        image_name = None
        pdf_name = None
        if any(role in review_role_set for role in roles):
            image_name = f"evidence/page-{idx:03d}.png"
            pdf_name = f"evidence/page-{idx:03d}.pdf"
            pix = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
            image_path = out_dir / image_name
            pix.save(image_path)
            one_page = fitz.open()
            one_page.insert_pdf(doc, from_page=idx - 1, to_page=idx - 1)
            evidence_pdf_path = out_dir / pdf_name
            one_page.save(evidence_pdf_path)
            one_page.close()
            _copy_role_evidence(out_dir, image_path, evidence_pdf_path, [role for role in roles if role in review_role_set])
        page_indexes.append(PageIndex(idx, text, roles, score, image_name, pdf_name, tables))
    doc.close()

    page_indexes.sort(key=lambda item: item.score, reverse=True)
    selected = [
        item
        for item in page_indexes
        if any(role in review_role_set for role in item.roles)
    ][:top_pages]
    evidence_pages = [
        EvidencePage(
            page=item.page,
            roles=[role for role in item.roles if role in review_role_set],
            score=item.score,
            text_excerpt=" ".join((item.text + "\n" + "\n".join(item.tables)).split())[:500],
            image=item.image,
            pdf=item.pdf,
        )
        for item in selected
    ]
    (out_dir / "page-index.jsonl").write_text(
        "\n".join(json.dumps(item.__dict__, ensure_ascii=False) for item in page_indexes) + "\n",
        encoding="utf-8",
    )
    ir = PartIR(
        part=DatasheetPart(mpn=part_name or source_pdf_path.stem, datasheet_file=str(source_pdf_path)),
        evidence_pages=evidence_pages,
    )
    save_ir(ir, out_dir / "part.json")
    return ir


def _copy_role_evidence(out_dir: Path, image_path: Path, pdf_path: Path, roles: list[str]) -> None:
    for role in roles:
        if role == "pin_table":
            continue
        role_dir = out_dir / "evidence" / "by-role" / role
        role_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(image_path, role_dir / image_path.name)
        shutil.copy2(pdf_path, role_dir / pdf_path.name)


def _extract_table_texts(page) -> list[str]:
    try:
        finder = page.find_tables()
    except Exception:
        return []
    tables: list[str] = []
    for table in getattr(finder, "tables", []) or []:
        try:
            rows = table.extract()
        except Exception:
            continue
        normalized_rows = []
        for row in rows or []:
            cells = [str(cell or "").replace("\n", " ").strip() for cell in row]
            if any(cells):
                normalized_rows.append(" | ".join(cells))
        if normalized_rows:
            tables.append("\n".join(normalized_rows))
    return tables
