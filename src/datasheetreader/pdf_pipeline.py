from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

import json
import re
import shutil

from .models import CheckResult, DatasheetPart, EvidencePage, PartIR, save_ir


PIN_KEYWORDS = {
    # English
    "pin",
    "pinout",
    "pin configuration",
    "pin assignment",
    "terminal",
    "ball",
    "signal",
    "function",
    "description",
    # Chinese (引脚/管脚/信号/功能)
    "引脚", "管脚", "信号", "功能",
    "引脚定义", "引脚分配", "引脚说明", "引脚描述",
    "管脚定义", "管脚分配",
    "引脚排列", "引脚配置",
    "端子", "焊球",
}
PACKAGE_KEYWORDS = {
    # English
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
    # Chinese (封装/尺寸/机械/焊盘)
    "封装", "尺寸", "外形", "机械",
    "焊盘", "焊接", "散热", "间距",
    "推荐封装", "推荐焊盘", "封装尺寸",
    "外形尺寸", "封装外形",
    "暴露焊盘", "热焊盘",
}
ORDERING_KEYWORDS = {
    # English
    "ordering information",
    "package code",
    "part number",
    "device summary",
    "available in",
    # Chinese (订购/订货/型号/选型)
    "订购", "订货", "型号", "选型",
    "订购信息", "订货信息",
    "封装代码", "产品型号",
    "器件概览", "可选封装",
}


def _looks_like_chinese_datasheet(text: str) -> bool:
    """Quick check: does the page contain significant Chinese content?"""
    cn_chars = sum(1 for c in text if '\u4e00' <= c <= '\u9fff')
    return cn_chars > 20


def _looks_like_table_of_contents_cn(text: str) -> bool:
    """Detect Chinese table of contents (目录)."""
    if "目录" not in text and "目 录" not in text:
        return False
    section_lines = re.findall(r"^\s*\d+(?:\.\d+)*\s+.+?\s+\d+\s*$", text, re.M)
    dotted_lines = re.findall(r"\.{4,}\s*\d+\s*$", text, re.M)
    return len(section_lines) + len(dotted_lines) >= 3


def _looks_like_pin_assignment_text_cn(text: str) -> bool:
    """Detect Chinese pin assignment table (引脚定义/引脚分配)."""
    # Chinese pin table headers
    headers = re.findall(
        r"引脚(?:序号|编号|号|名称|定义|说明|描述|功能|类型)|"
        r"管脚(?:序号|编号|号|名称|定义|说明|描述|功能|类型)|"
        r"信号(?:名称|说明|描述|功能)",
        text
    )
    if len(headers) < 2:
        return False
    # Must also have pin numbers (digits)
    pin_numbers = len(re.findall(r"\b\d{1,3}\b", text))
    return pin_numbers >= 5


def _looks_like_pin_description_text_cn(text: str) -> bool:
    """Detect Chinese pin description table (引脚功能描述)."""
    has_pin_header = bool(re.search(r"引脚|管脚|信号", text))
    has_desc_header = bool(re.search(r"功能|描述|说明|定义|特性|用途", text))
    if not (has_pin_header and has_desc_header):
        return False
    # Count pin-like rows (digit + Chinese name)
    pin_rows = len(re.findall(r"\b\d{1,3}\b", text))
    table_bars = text.count("|")
    return pin_rows >= 4 and table_bars >= 6


def _has_cn_pinout_or_package(text: str) -> bool:
    """Detect if page contains Chinese pinout diagram or package reference."""
    patterns = [
        r"引脚(?:排列|分布|示意|顶视|底视)",
        r"封装(?:尺寸|外形|示意|图|信息|说明)",
        r"(?:lqfp|tqfp|qfp|qfn|bga|sop|soic)[- ]?\d+",
        r"外形尺寸",
        r"机械(?:尺寸|图纸|图)",
    ]
    text_lower = text.lower()
    for pat in patterns:
        if re.search(pat, text_lower, re.I) or re.search(pat, text):
            return True
    return False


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
    elif _looks_like_pin_assignment_text_cn(text):
        role_scores["pin_assignment"] = 0.85
    elif re.search(r"\bpin no\.\b", lower) and re.search(r"\btype\b", lower):
        role_scores["pin_assignment"] = 0.45
    if _looks_like_pin_description_text(text):
        role_scores["pin_description"] = 0.75
    elif _looks_like_pin_description_text_cn(text):
        role_scores["pin_description"] = 0.70
    elif re.search(r"\bpin descriptions?\b|pin name\s*\|?\s*pin no\.?\s*\|?\s*type\s*\|?\s*description", lower):
        role_scores["pin_description"] = 0.65
    # Pinout diagram / package reference
    if _has_cn_pinout_or_package(text):
        role_scores["pinout_diagram"] = max(role_scores["pinout_diagram"], 0.60)
        role_scores["package_reference"] = max(role_scores["package_reference"], 0.55)
    elif re.search(r"\bfigure\b.{0,80}\bpin assignments?\b|lqfp[- ]?\d+|package size", lower, re.S):
        role_scores["pinout_diagram"] = 0.65
        role_scores["package_reference"] = max(role_scores["package_reference"], 0.55)
    # Mechanical drawing
    package_score = _score(text, PACKAGE_KEYWORDS)
    if package_score >= 0.25:
        role_scores["mechanical_drawing"] = package_score
    # Land pattern
    if re.search(r"\bland pattern\b|recommended footprint|recommended land|solder paste", lower):
        role_scores["land_pattern"] = 0.85
    elif re.search(r"推荐焊盘|推荐封装|焊盘图形|焊接建议", text):
        role_scores["land_pattern"] = 0.80
    roles = [role for role, score in role_scores.items() if score >= 0.25]
    if "pin_assignment" in roles and "pin_table" not in roles:
        roles.append("pin_table")
    score = max(role_scores.values(), default=0.0)
    return roles, round(score, 3)


def _looks_like_table_of_contents(text: str) -> bool:
    lower = text.lower()
    if "contents" not in lower and "table of contents" not in lower:
        # Also check for Chinese TOC (目录)
        if not _looks_like_table_of_contents_cn(text):
            return False
    section_lines = re.findall(r"^\s*\d+(?:\.\d+)*\s+.+?\s+\d+\s*$", text, re.M)
    dotted_lines = re.findall(r"\.{4,}\s*\d+\s*$", text, re.M)
    return len(section_lines) + len(dotted_lines) >= 4


def _looks_like_pin_assignment_text(text: str) -> bool:
    if "description" in text.lower() and "pin assignments table" not in text.lower():
        return False
    # Try English pattern
    if re.search(r"name\s*\|?\s*pin no\.?\s*\|?\s*type", text, re.I):
        rows = re.findall(r"\b[A-Z0-9_/\-]+\s*\|\s*\d+\s*\|\s*[A-Z/ ]+\b", text)
        if len(rows) >= 3:
            return True
    # Try Chinese pattern (引脚序号 | 引脚名称 | 引脚类型)
    if re.search(r"引脚(?:序号|编号|号).*引脚(?:名称|定义|说明)", text):
        rows = re.findall(r"\b\d{1,3}\b", text)
        return len(rows) >= 5
    return False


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


def export_filtered_evidence(
    pdf_path: Path,
    out_dir: Path,
    selected_pages: list[int],
    review_roles: list[str] | None = None,
) -> list[EvidencePage]:
    """Re-export evidence images/PDFs for only the LLM-selected pages.

    Called after filter_review_pages_with_llm() has narrowed down the pages.
    Clears old evidence and re-exports only the selected pages.
    """
    review_role_set = set(
        review_roles or [
            "pin_assignment", "pin_description", "pinout_diagram",
            "package_reference", "mechanical_drawing", "land_pattern",
        ]
    )
    evidence_dir = out_dir / "evidence"
    # Remove old evidence files from keyword-based pass (keep only filtered)
    if evidence_dir.exists():
        import shutil as _shutil
        for old_file in evidence_dir.iterdir():
            if old_file.is_file():
                old_file.unlink()
            elif old_file.is_dir() and old_file.name != "by-role":
                _shutil.rmtree(old_file)
        by_role = evidence_dir / "by-role"
        if by_role.exists():
            _shutil.rmtree(by_role)
    evidence_dir.mkdir(parents=True, exist_ok=True)

    # Load page index to get text/roles for each page
    index_path = out_dir / "page-index.jsonl"
    page_by_num: dict[int, dict] = {}
    if index_path.exists():
        for line in index_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            page = item.get("page")
            if page is not None:
                page_by_num[int(page)] = item

    evidence_pages: list[EvidencePage] = []
    fitz = _fitz_module()
    if fitz is None:
        return evidence_pages

    doc = fitz.open(pdf_path)
    selected_set = set(selected_pages)
    for idx, page in enumerate(doc, start=1):
        if idx not in selected_set:
            continue
        indexed = page_by_num.get(idx, {})
        roles = [r for r in indexed.get("roles", []) if r in review_role_set]
        if not roles:
            # Use a default role if none matched
            default_roles = [r for r in ["pin_assignment", "pin_description", "mechanical_drawing"]
                           if r in review_role_set]
            if not default_roles:
                continue
            roles = default_roles[:1]

        image_name = f"evidence/page-{idx:03d}.png"
        pdf_name = f"evidence/page-{idx:03d}.pdf"

        # Re-export image
        pix = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
        (out_dir / image_name).parent.mkdir(parents=True, exist_ok=True)
        pix.save(out_dir / image_name)

        # Re-export single-page PDF
        one_page = fitz.open()
        one_page.insert_pdf(doc, from_page=idx - 1, to_page=idx - 1)
        (out_dir / pdf_name).parent.mkdir(parents=True, exist_ok=True)
        one_page.save(out_dir / pdf_name)
        one_page.close()

        _copy_role_evidence(out_dir, out_dir / image_name, out_dir / pdf_name, roles)

        text_excerpt = " ".join((indexed.get("text", "")).split())[:500]
        evidence_pages.append(EvidencePage(
            page=idx,
            roles=roles,
            score=indexed.get("score", 0.7) or 0.7,
            text_excerpt=text_excerpt,
            image=image_name,
            pdf=pdf_name,
        ))

    doc.close()
    return evidence_pages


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
