from __future__ import annotations

from pathlib import Path
from typing import Any

import json
import re

from ...config import LLMProviderConfig
from ...extraction import dedupe_pins, write_pins_csv
from ..client import make_llm_client
from ..errors import LLMError
from ...models import (
    ComponentTarget,
    EvidencePage,
    PackageCandidate,
    Pin,
    SourceRef,
    SymbolDecision,
    load_ir,
    save_ir,
)
from ...symbol_policy import infer_pin_type, infer_unit_and_side


DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"


DeepSeekError = LLMError


class DeepSeekConfig(LLMProviderConfig):
    def __init__(
        self,
        api_key: str = "",
        model: str = DEFAULT_MODEL,
        base_url: str = DEFAULT_BASE_URL,
        temperature: float = 0.0,
        timeout: int = 120,
        max_retries: int = 2,
    ):
        super().__init__(
            name="deepseek",
            provider_type="openai_compatible",
            base_url=base_url,
            api_key_env="DEEPSEEK_API_KEY",
            api_key=api_key,
            model=model,
            temperature=temperature,
            timeout=timeout,
            max_retries=max_retries,
        )

    @classmethod
    def from_env(
        cls,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
    ) -> "DeepSeekConfig":
        import os

        return cls(
            api_key=api_key or os.environ.get("DEEPSEEK_API_KEY", ""),
            model=model or os.environ.get("DEEPSEEK_MODEL", DEFAULT_MODEL),
            base_url=(base_url or os.environ.get("DEEPSEEK_BASE_URL", DEFAULT_BASE_URL)).rstrip("/"),
        )


def extract_with_deepseek(
    work_dir: Path,
    config: LLMProviderConfig,
    api_key: str | None = None,
    max_pages: int = 12,
    max_chars: int = 45000,
) -> dict[str, Any]:
    return extract_with_llm(work_dir, config, api_key=api_key, max_pages=max_pages, max_chars=max_chars)


def extract_with_llm(
    work_dir: Path,
    config: LLMProviderConfig,
    api_key: str | None = None,
    max_pages: int = 12,
    max_chars: int = 45000,
    context_roles: list[str] | None = None,
    review_roles: list[str] | None = None,
) -> dict[str, Any]:
    ir = load_ir(work_dir / "part.json")
    pages = _load_relevant_pages(work_dir, max_pages=max_pages, max_chars=max_chars, context_roles=context_roles)
    if not pages:
        raise LLMError("No page-index.jsonl content is available. Run ingest before LLM extraction.")
    client = make_llm_client(config, api_key=api_key)
    result = client.chat_json(_system_prompt(), _user_prompt(ir.part.mpn, pages, ir.selected_target))
    raw_path = work_dir / f"{config.name}-extraction.json"
    raw_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    part = result.get("part") or {}
    if part.get("mpn") and ir.part.mpn in {"UNKNOWN_PART", work_dir.name, Path(ir.part.datasheet_file).stem}:
        ir.part.mpn = str(part["mpn"])
    if part.get("manufacturer"):
        ir.part.manufacturer = str(part["manufacturer"])
    if part.get("description"):
        ir.part.description = str(part["description"])
    targets = [_target_from_llm(item) for item in result.get("targets", []) if isinstance(item, dict)]
    if targets:
        ir.targets = targets
        if ir.selected_target is None and len(targets) == 1:
            ir.selected_target = targets[0]

    pins = [_pin_from_llm(item) for item in result.get("pins", []) if isinstance(item, dict)]
    ir.pins = dedupe_pins([pin for pin in pins if pin.number and pin.name])
    packages = [_package_from_llm(item) for item in result.get("packages", []) if isinstance(item, dict)]
    ir.packages = [package for package in packages if package.package_family or package.pin_count]
    _apply_llm_review_pages(ir, work_dir, result, review_roles=review_roles)
    _apply_llm_symbol_decision(ir, result)
    save_ir(ir, work_dir / "part.json")
    write_pins_csv(ir.pins, work_dir / "pins.csv")
    return result


def identify_targets_with_llm(
    work_dir: Path,
    config: LLMProviderConfig,
    api_key: str | None = None,
    max_pages: int = 12,
    max_chars: int = 30000,
) -> list[ComponentTarget]:
    """Identify selectable part/package targets in a multi-variant datasheet."""
    pages = _load_relevant_pages(
        work_dir,
        max_pages=max_pages,
        max_chars=max_chars,
        context_roles=["ordering", "table_of_contents", "package_reference", "pin_assignment", "pin_description"],
    )
    if not pages:
        raise LLMError("No page-index.jsonl content is available. Run ingest before target analysis.")
    ir = load_ir(work_dir / "part.json")
    client = make_llm_client(config, api_key=api_key)
    result = client.chat_json(_target_system_prompt(), _target_user_prompt(ir.part.mpn, pages))
    raw_path = work_dir / f"{config.name}-targets.json"
    raw_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    targets = [_target_from_llm(item) for item in result.get("targets", []) if isinstance(item, dict)]
    ir.targets = targets
    if targets and ir.selected_target is None:
        ir.selected_target = targets[0]
    save_ir(ir, work_dir / "part.json")
    (work_dir / "targets.json").write_text(
        json.dumps([target.__dict__ for target in targets], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return targets


def _load_relevant_pages(
    work_dir: Path,
    max_pages: int,
    max_chars: int,
    context_roles: list[str] | None = None,
) -> list[dict[str, Any]]:
    index_path = work_dir / "page-index.jsonl"
    if not index_path.exists():
        return []
    records = [json.loads(line) for line in index_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    records.sort(key=lambda item: item.get("score", 0.0), reverse=True)
    context_role_set = set(context_roles or [])
    if context_role_set:
        chosen = [item for item in records if context_role_set.intersection(item.get("roles") or [])][:max_pages]
    else:
        chosen = [item for item in records if item.get("roles")][:max_pages]
    if not chosen:
        chosen = records[:max_pages]
    pages: list[dict[str, Any]] = []
    budget = max_chars
    for item in chosen:
        tables = item.get("tables") or []
        text = item.get("text", "")
        combined = ""
        if tables:
            combined += "TABLES:\n" + "\n\n".join(str(table) for table in tables) + "\n\n"
        combined += "TEXT:\n" + text
        combined = " ".join(combined.split())
        if not combined:
            continue
        clipped = combined[: min(len(combined), max(1000, budget))]
        budget -= len(clipped)
        pages.append(
            {
                "page": item.get("page"),
                "roles": item.get("roles", []),
                "score": item.get("score", 0.0),
                "content": clipped,
            }
        )
        if budget <= 0:
            break
    return pages


def _apply_llm_review_pages(
    ir,
    work_dir: Path,
    result: dict[str, Any],
    review_roles: list[str] | None = None,
) -> None:
    items = result.get("review_pages") or result.get("evidence_pages") or []
    if not isinstance(items, list):
        return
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
    index_by_page = _page_index_by_page(work_dir)
    pages: list[EvidencePage] = []
    seen: set[int] = set()
    for item in items:
        if not isinstance(item, dict) or item.get("include_for_review") is False:
            continue
        page = _optional_int(item.get("page"))
        if page is None or page in seen:
            continue
        roles = [str(role) for role in item.get("roles", []) if str(role) in review_role_set]
        if not roles:
            continue
        indexed = index_by_page.get(page, {})
        pages.append(
            EvidencePage(
                page=page,
                roles=roles,
                score=_clamp_float(item.get("confidence"), default=float(indexed.get("score", 0.7) or 0.7)),
                text_excerpt=str(item.get("rationale") or indexed.get("text", ""))[:500],
                image=indexed.get("image"),
                pdf=indexed.get("pdf"),
            )
        )
        seen.add(page)
    if pages:
        ir.evidence_pages = sorted(pages, key=lambda page: page.page)


def _apply_llm_symbol_decision(ir, result: dict[str, Any]) -> None:
    symbol = result.get("symbol_decision") or result.get("symbol") or {}
    if not isinstance(symbol, dict):
        return
    split = symbol.get("split_units")
    if split is not None:
        split = bool(split)
    ir.symbol_decision = SymbolDecision(
        split_units=split,
        strategy=str(symbol.get("strategy") or ("functional_units" if split else "single_unit")),
        rationale=str(symbol.get("rationale") or ""),
        source="ai",
        confidence=_clamp_float(symbol.get("confidence"), default=0.75),
        indicators=dict(symbol.get("indicators") or {}),
    )
    assignments = symbol.get("unit_assignments") or []
    pin_by_number = {pin.number: pin for pin in ir.pins}
    if isinstance(assignments, list):
        for assignment in assignments:
            if not isinstance(assignment, dict):
                continue
            unit = str(assignment.get("unit") or "").strip()
            pins = assignment.get("pins") or []
            if not unit or not isinstance(pins, list):
                continue
            for pin_number in pins:
                pin = pin_by_number.get(str(pin_number))
                if pin:
                    pin.unit = unit


def _page_index_by_page(work_dir: Path) -> dict[int, dict[str, Any]]:
    index_path = work_dir / "page-index.jsonl"
    if not index_path.exists():
        return {}
    by_page: dict[int, dict[str, Any]] = {}
    for line in index_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        page = _optional_int(item.get("page"))
        if page is not None:
            by_page[page] = item
    return by_page


def _pin_from_llm(item: dict[str, Any]) -> Pin:
    number = str(item.get("number") or item.get("pin_number") or "").strip()
    name = str(item.get("name") or item.get("pin_name") or "").strip()
    description = str(item.get("description") or "").strip()
    raw_type = str(item.get("electrical_type") or item.get("type") or "").strip().lower()
    electrical_type = normalize_electrical_type(raw_type)
    warnings = list(item.get("warnings") or [])
    if not electrical_type:
        electrical_type, inferred = infer_pin_type(name, description)
        warnings.extend(inferred)
    unit = str(item.get("unit") or "").strip()
    side = str(item.get("side") or "").strip().lower()
    if not unit or side not in {"left", "right", "top", "bottom"}:
        inferred_unit, inferred_side = infer_unit_and_side(name, electrical_type)
        unit = unit or inferred_unit
        side = side if side in {"left", "right", "top", "bottom"} else inferred_side
    functions = item.get("functions")
    if not isinstance(functions, list):
        functions = [part for part in re.split(r"[/,; ]+", name) if part]
    source = item.get("source") or {}
    confidence = _clamp_float(item.get("confidence"), default=0.75)
    return Pin(
        number=number,
        name=name,
        display_name=str(item.get("display_name") or name.split("/")[0]),
        functions=[str(value) for value in functions if str(value).strip()],
        electrical_type=electrical_type,
        unit=unit,
        side=side,
        style=str(item.get("style") or "line"),
        hidden=bool(item.get("hidden", False)),
        description=description,
        source=SourceRef(
            page=_optional_int(source.get("page") or item.get("source_page")),
            bbox=source.get("bbox") if isinstance(source.get("bbox"), list) else None,
            kind=str(source.get("kind") or "deepseek"),
            text=str(source.get("text") or item.get("source_text") or ""),
        ),
        confidence=confidence,
        warnings=[str(warning) for warning in warnings],
    )


def _package_from_llm(item: dict[str, Any]) -> PackageCandidate:
    source = item.get("source") or {}
    return PackageCandidate(
        package_family=str(item.get("package_family") or item.get("family") or ""),
        pin_count=_optional_int(item.get("pin_count")),
        pitch_mm=_optional_float(item.get("pitch_mm")),
        body_size_mm=_float_list(item.get("body_size_mm")),
        lead_span_mm=_float_list(item.get("lead_span_mm")),
        exposed_pad=_optional_bool(item.get("exposed_pad")),
        manufacturer_package_code=str(item.get("manufacturer_package_code") or item.get("package_code") or ""),
        source=SourceRef(
            page=_optional_int(source.get("page") or item.get("source_page")),
            bbox=source.get("bbox") if isinstance(source.get("bbox"), list) else None,
            kind=str(source.get("kind") or "deepseek"),
            text=str(source.get("text") or ""),
        ),
        confidence=_clamp_float(item.get("confidence"), default=0.7),
    )


def normalize_electrical_type(value: str) -> str:
    normalized = value.strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "i": "input",
        "input": "input",
        "o": "output",
        "output": "output",
        "io": "bidirectional",
        "i/o": "bidirectional",
        "bidirectional": "bidirectional",
        "bidir": "bidirectional",
        "power": "power_in",
        "power_in": "power_in",
        "power_input": "power_in",
        "power_out": "power_out",
        "power_output": "power_out",
        "passive": "passive",
        "nc": "no_connect",
        "no_connect": "no_connect",
        "not_connected": "no_connect",
        "unspecified": "unspecified",
    }
    return aliases.get(normalized, "")


def _system_prompt() -> str:
    return (
        "You extract KiCad symbol data from electronic component datasheets. "
        "Return only one valid JSON object. Do not include markdown. "
        "Every pin must include evidence page when possible. "
        "Do not invent missing pins; use warnings and confidence for uncertainty. "
        "For symbol splitting: group pins by their function as described in the datasheet "
        "(e.g. 'Power Management', 'Ethernet Interface', 'GPIO'), NOT by individual signal names. "
        "Aim for 2-5 units maximum — over-splitting makes schematics harder to use. "
        "Only split when pins naturally belong to independent functional blocks "
        "that are clearly separated in the datasheet's pin description table."
    )


def _user_prompt(part_name: str, pages: list[dict[str, Any]], target: ComponentTarget | None = None) -> str:
    schema = {
        "part": {"mpn": part_name, "manufacturer": "", "description": ""},
        "targets": [
            {"part_number": part_name, "package": "LQFP-64", "package_family": "LQFP",
             "pin_count": 64, "package_code": "", "pages": [43, 49], "confidence": 0.9,
             "rationale": "Selected package/pinout target."}
        ],
        "packages": [
            {"package_family": "SOIC", "pin_count": 8, "pitch_mm": 1.27, "body_size_mm": [3.9, 4.9],
             "manufacturer_package_code": "SOIC-8", "source": {"page": 10, "kind": "mechanical_drawing"},
             "confidence": 0.9}
        ],
        "review_pages": [
            {"page": 3, "roles": ["pin_assignment"], "include_for_review": True,
             "rationale": "Contains pin definition.", "confidence": 0.9}
        ],
        "symbol_decision": {
            "split_units": False, "strategy": "single_unit",
            "rationale": "48 pins fit one readable symbol; splitting would add complexity without benefit.",
            "confidence": 0.85,
            "indicators": {"pin_count": 48, "functional_blocks": ["Power", "GPIO", "Analog"],
                           "largest_side_pin_count": 24, "recommended_units": 1},
            "unit_assignments": []
        },
        "pins": [
            {"number": "1", "name": "VDD", "electrical_type": "power_in",
             "unit": "Power", "side": "top", "description": "Supply voltage",
             "source": {"page": 3}, "confidence": 0.95}
        ],
    }
    return (
        "Extract KiCad symbol data from these datasheet pages. "
        f"{_target_instruction(target)}"
        "electrical_type: input/output/bidirectional/power_in/power_out/passive/no_connect/unspecified. "
        "Side: power=top/bottom, GPIO/bus=left, outputs=right, NC=NC. "
        "Keep physical pin name; put alt functions in functions/description. "
        "SYMBOL SPLITTING RULES:\n"
        "- Single unit for <=64 pins (MCU/SoC/WiFi preferred).\n"
        "- Split only when the datasheet clearly separates pins into independent functional blocks\n"
        "  (e.g. 'Ethernet', 'SerDes', 'Power', 'GPIO', 'LED').\n"
        "- Group POWER pins together (VDD, GND, AVDD) in one 'Power' unit.\n"
        "- Group NC pins together in one 'NC' unit.\n"
        "- Do NOT create a unit per signal group — merge related groups.\n"
        "- Maximum 5 units; prefer fewer. Over-splitting hurts schematic readability.\n"
        "- unit_assignments: list each unit with its pin numbers.\n"
        "- strategy: 'single_unit' | 'functional_blocks' (NOT 'functional_units').\n"
        "review_pages: only pin_assignment/pin_description/pinout_diagram/package_reference/"
        "mechanical_drawing/land_pattern (no TOC/ordering). "
        "Return JSON matching this shape with all extracted pins:\n"
        f"{json.dumps(schema, ensure_ascii=False)}\n\n"
        "DATASHEET PAGES:\n"
        f"{json.dumps(pages, ensure_ascii=False)}"
    )


def _target_system_prompt() -> str:
    return (
        "You identify selectable component targets inside electronic component datasheets. "
        "Return only one valid JSON object. Do not include markdown. "
        "A target is a concrete part-number/package/pin-count combination that may need its own KiCad symbol."
    )


def _target_user_prompt(part_name: str, pages: list[dict[str, Any]]) -> str:
    schema = {
        "targets": [
            {
                "part_number": part_name,
                "package": "LQFP-64",
                "package_family": "LQFP",
                "pin_count": 64,
                "package_code": "",
                "description": "Target-specific description",
                "pages": [43, 49, 50],
                "confidence": 0.9,
                "rationale": "Ordering and pinout pages identify this concrete variant.",
            }
        ]
    }
    return (
        "Find all concrete selectable part/package targets in these datasheet pages. "
        "Do not collapse package variants with different pin counts or different pinouts. "
        "For STM32-style family datasheets, each package/pin-count target should be separate. "
        "For USB hub or bridge datasheets with multiple IC variants, each part-number/package target should be separate. "
        "Prefer targets that have enough information to generate a KiCad symbol. "
        "Return JSON matching this shape:\n"
        f"{json.dumps(schema, ensure_ascii=False)}\n\n"
        "DATASHEET PAGES:\n"
        f"{json.dumps(pages, ensure_ascii=False)}"
    )



def filter_review_pages_with_llm(
    work_dir: Path,
    config: LLMProviderConfig,
    api_key: str | None = None,
    review_roles: list[str] | None = None,
    top_pages: int = 16,
    target: ComponentTarget | None = None,
) -> list[int]:
    """Use LLM to filter keyword-matched candidate pages to only those with real content."""
    review_role_set = set(
        review_roles or [
            "pin_assignment", "pin_description", "pinout_diagram",
            "package_reference", "mechanical_drawing", "land_pattern",
        ]
    )
    index_path = work_dir / "page-index.jsonl"
    if not index_path.exists():
        return []

    records = [
        json.loads(line) for line in index_path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    candidates = [
        item for item in records
        if any(role in review_role_set for role in item.get("roles", []))
    ]
    toc_pages = [
        item for item in records
        if "table_of_contents" in item.get("roles", [])
    ]
    if not candidates:
        return []

    page_summaries = []
    for item in candidates[:max(top_pages * 3, 48)]:
        text = item.get("text", "")
        tables = item.get("tables") or []
        combined = " ".join((text + " " + " ".join(str(t) for t in tables)).split())
        excerpt = combined[:300]
        page_num = item.get("page", "?")
        keyword_roles = [r for r in item.get("roles", []) if r in review_role_set]
        page_summaries.append(
            f"Page {page_num} [keywords: {', '.join(keyword_roles)}]: {excerpt}"
        )

    # Build TOC section if available
    toc_lines = []
    if toc_pages:
        toc_lines = [
            "TABLE OF CONTENTS (use this to identify which pages contain pin/package info):",
        ]
        for toc in toc_pages[:3]:  # Use up to 3 TOC pages
            toc_text = toc.get("text", "")[:2000]
            if toc_text.strip():
                toc_lines.append(toc_text)
        toc_lines.append("")

    prompt_lines = [
        "You are reviewing pages from a component datasheet to select only those that ",
        "contain genuinely useful information for creating a KiCad schematic symbol. ",
    ]
    if target is not None:
        target_text = _target_instruction(target)
        prompt_lines.extend([
            target_text,
            "Only select pages relevant to that selected target. Exclude pages for other packages, "
            "other pin counts, or other IC variants unless the page also contains shared pin data for the target.",
            "",
        ])
    if toc_pages:
        prompt_lines.extend([
            "A TABLE OF CONTENTS was detected. Use it to identify exactly which pages "
            "have pin definitions, package drawings, and mechanical data. Cross-reference "
            "the TOC section numbers with the candidate pages below.",
        ])
    prompt_lines.extend([
        "The keyword-based classifier already pre-selected candidate pages, but many ",
        "are false positives (pages that mention keywords but don't have real content).",
        "",
        "For each page below, decide whether it ACTUALLY contains:",
        "- pin assignment tables or pin function descriptions",
        "- package mechanical drawings with dimensions (body size, pitch, land pattern)",
        "- pinout diagrams with pin numbers",
        "- recommended footprint / land pattern specifications",
        "",
        "EXCLUDE pages that:",
        "- only mention pins/packages in passing (e.g. 'see pin description table')",
        "- are ordering information or part number listings",
        "- are electrical characteristics tables (V/I/timing parameters)",
        "- are register maps or functional block descriptions without pin details",
        "- are table-of-contents or document-structure pages",
        "",
        "This datasheet may be in English or Chinese. ",
        "Evaluate based on content meaning, not just keyword presence.",
        "",
        "Return a JSON object with a single key 'review_pages' containing an array of objects: ",
        '{"page": <int>, "roles": ["pin_assignment"|"pin_description"|"mechanical_drawing"|',
        '"land_pattern"|"pinout_diagram"|"package_reference"], ',
        '"rationale": "<one sentence why this page is selected>"}',
        "",
        "Only include pages you would actually show a human for review. ",
        "Be strict: prefer precision over recall. Typical datasheets need 3-10 review pages.",
        "",
    ])
    if toc_pages:
        prompt_lines.append("DATASHEET PAGES (with TOC for reference):")
    else:
        prompt_lines.append("DATASHEET PAGES (no TOC found; evaluate by content):")
    prompt = "\n".join(toc_lines + prompt_lines) + "\n"
    prompt += "\n---\n".join(page_summaries)

    system_prompt = (
        "You are a datasheet content filter. Return only one JSON object. "
        "Be precise: select only pages that genuinely contain pin definitions, "
        "package mechanical drawings, or land pattern specifications."
    )

    try:
        client = make_llm_client(config, api_key=api_key)
        result = client.chat_json(system_prompt, prompt)
    except LLMError:
        return [item.get("page") for item in candidates[:top_pages] if item.get("page")]

    review_items = result.get("review_pages") or result.get("pages") or []
    if not isinstance(review_items, list):
        return [item.get("page") for item in candidates[:top_pages] if item.get("page")]

    selected_pages: list[int] = []
    for item in review_items:
        if not isinstance(item, dict):
            continue
        page = item.get("page")
        if page is not None:
            try:
                selected_pages.append(int(page))
            except (ValueError, TypeError):
                continue

    (work_dir / "page-filter-decision.json").write_text(
        json.dumps({"selected_pages": selected_pages, "llm_items": review_items}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    return selected_pages


def _target_from_llm(item: dict[str, Any]) -> ComponentTarget:
    pages = item.get("pages") or item.get("source_pages") or []
    if not isinstance(pages, list):
        pages = []
    return ComponentTarget(
        part_number=str(item.get("part_number") or item.get("mpn") or item.get("part") or "").strip(),
        package=str(item.get("package") or item.get("package_name") or "").strip(),
        package_family=str(item.get("package_family") or item.get("family") or "").strip(),
        pin_count=_optional_int(item.get("pin_count")),
        package_code=str(item.get("package_code") or item.get("manufacturer_package_code") or "").strip(),
        description=str(item.get("description") or "").strip(),
        pages=[page for page in (_optional_int(page) for page in pages) if page is not None],
        confidence=_clamp_float(item.get("confidence"), default=0.7),
        rationale=str(item.get("rationale") or "").strip(),
    )


def _target_instruction(target: ComponentTarget | None) -> str:
    if target is None:
        return (
            "If the datasheet contains multiple package variants, pin-count variants, or device variants, "
            "list them in targets and do not merge pins from different variants. "
            "If no selected target is provided, extract only the most clearly identified target from part.mpn "
            "and explain the available alternatives in targets. "
        )
    details = {
        "part_number": target.part_number,
        "package": target.package,
        "package_family": target.package_family,
        "pin_count": target.pin_count,
        "package_code": target.package_code,
    }
    return (
        "SELECTED TARGET: "
        f"{json.dumps(details, ensure_ascii=False)}. "
        "Extract pins, packages, symbol_decision, and review_pages ONLY for this selected target. "
        "Do not include pins that exist only in another package, another pin count, or another device variant. "
        "If a table contains several variants, use the columns/rows for the selected target only. "
    )


def _optional_int(value: Any) -> int | None:
    try:
        if value is None or value == "":
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


def _optional_float(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _float_list(value: Any) -> list[float] | None:
    if not isinstance(value, list):
        return None
    numbers = []
    for item in value:
        number = _optional_float(item)
        if number is None:
            return None
        numbers.append(number)
    return numbers if numbers else None


def _optional_bool(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"true", "yes", "y", "1"}:
        return True
    if text in {"false", "no", "n", "0"}:
        return False
    return None


def _clamp_float(value: Any, default: float) -> float:
    number = _optional_float(value)
    if number is None:
        return default
    return max(0.0, min(1.0, number))
