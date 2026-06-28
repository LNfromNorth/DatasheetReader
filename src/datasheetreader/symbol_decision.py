from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any

import json

from .config import SymbolLayoutConfig
from .models import PartIR, SymbolDecision, load_ir, save_ir


def decide_symbol_layout(work_dir: Path, layout: SymbolLayoutConfig) -> SymbolDecision:
    ir = load_ir(work_dir / "part.json")
    decision = _choose_decision(ir, layout)
    ir.symbol_decision = decision
    save_ir(ir, work_dir / "part.json")
    (work_dir / "symbol-decision.json").write_text(
        json.dumps(asdict(decision), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    layout.split_units = bool(decision.split_units)
    return decision


def _choose_decision(ir: PartIR, layout: SymbolLayoutConfig) -> SymbolDecision:
    indicators = _indicators(ir)
    mode = (layout.mode or "auto").lower()
    if mode == "single":
        return SymbolDecision(
            split_units=False,
            strategy="single_unit",
            rationale="Forced by symbol_layout.mode=single.",
            source="config",
            confidence=1.0,
            indicators=indicators,
        )
    if mode == "split":
        return SymbolDecision(
            split_units=True,
            strategy="functional_units",
            rationale="Forced by symbol_layout.mode=split.",
            source="config",
            confidence=1.0,
            indicators=indicators,
        )

    ai_decision = ir.symbol_decision
    if layout.ai_decision and ai_decision.source == "ai" and ai_decision.split_units is not None:
        ai_decision.indicators = {**indicators, **ai_decision.indicators}
        return ai_decision

    pin_count = indicators["pin_count"]
    largest_side_pin_count = indicators["largest_side_pin_count"]
    clear_functional_groups = indicators["functional_group_count"] >= 4
    if pin_count <= layout.single_unit_pin_limit and largest_side_pin_count <= layout.max_pins_per_side:
        return SymbolDecision(
            split_units=False,
            strategy="single_unit",
            rationale=(
                f"{pin_count} pins fit within the single-unit limit "
                f"({layout.single_unit_pin_limit}) and the densest side has "
                f"{largest_side_pin_count} pins."
            ),
            source="heuristic",
            confidence=0.8,
            indicators=indicators,
        )
    if pin_count >= layout.split_pin_threshold:
        return SymbolDecision(
            split_units=True,
            strategy="functional_units",
            rationale=f"{pin_count} pins exceed split_pin_threshold={layout.split_pin_threshold}.",
            source="heuristic",
            confidence=0.85,
            indicators=indicators,
        )
    if largest_side_pin_count > layout.max_pins_per_side:
        return SymbolDecision(
            split_units=True,
            strategy="side_density",
            rationale=(
                f"The densest side has {largest_side_pin_count} pins, exceeding "
                f"max_pins_per_side={layout.max_pins_per_side}."
            ),
            source="heuristic",
            confidence=0.82,
            indicators=indicators,
        )
    return SymbolDecision(
        split_units=clear_functional_groups,
        strategy="functional_units" if clear_functional_groups else "single_unit",
        rationale=(
            "Functional grouping is used because several distinct groups were inferred."
            if clear_functional_groups
            else "Pin count and side density are moderate, so one symbol unit is preferred."
        ),
        source="heuristic",
        confidence=0.7,
        indicators=indicators,
    )


def _indicators(ir: PartIR) -> dict[str, Any]:
    side_counts = Counter(pin.side or "left" for pin in ir.pins)
    unit_counts = Counter(pin.unit or "Unit" for pin in ir.pins)
    return {
        "pin_count": len(ir.pins),
        "largest_side_pin_count": max(side_counts.values(), default=0),
        "side_counts": dict(sorted(side_counts.items())),
        "functional_group_count": len(unit_counts),
        "functional_groups": dict(sorted(unit_counts.items())),
    }
