from __future__ import annotations

from pathlib import Path
import argparse
import json
import os
import sys

from .backend.kicad import KiCadBackend
from .bundle import copy_bundle
from .config import DEFAULT_CONFIG_FILE, load_config, save_config, default_config
from .deepseek import extract_with_llm, filter_review_pages_with_llm, identify_targets_with_llm
from .extraction import extract
from .llm import LLMError
from .models import ComponentTarget, PartIR, DatasheetPart, save_ir, load_ir
from .pdf_pipeline import ingest_pdf, export_filtered_evidence
from .pipeline_log import PipelineLogger
from .symbol_decision import decide_symbol_layout


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="datasheetreader")
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init-config")
    init.add_argument("--out", default=DEFAULT_CONFIG_FILE)

    ingest = sub.add_parser("ingest")
    ingest.add_argument("pdf")
    ingest.add_argument("--out", required=True)
    ingest.add_argument("--part")
    ingest.add_argument("--top-pages", type=int, default=12)

    targets = sub.add_parser("targets")
    targets.add_argument("pdf")
    targets.add_argument("--out", required=True)
    targets.add_argument("--config", default=DEFAULT_CONFIG_FILE)
    targets.add_argument("--part")
    targets.add_argument("--llm-provider")
    targets.add_argument("--api-key")
    targets.add_argument("--deepseek-api-key")
    targets.add_argument("--deepseek-model")
    targets.add_argument("--deepseek-base-url")
    targets.add_argument("--top-pages", type=int, default=12)
    targets.add_argument("--llm-pages", type=int, default=12)
    targets.add_argument("--llm-chars", type=int, default=30000)

    extract_cmd = sub.add_parser("extract")
    extract_cmd.add_argument("work_dir")
    extract_cmd.add_argument("--config", default=DEFAULT_CONFIG_FILE)
    extract_cmd.add_argument("--target", help="Selected part number / component variant to extract.")
    extract_cmd.add_argument("--package", help="Selected package name or code, e.g. LQFP-64.")
    extract_cmd.add_argument("--pin-count", type=int, help="Selected target pin count.")
    extract_cmd.add_argument("--use-llm", action="store_true")
    extract_cmd.add_argument("--llm-provider")
    extract_cmd.add_argument("--api-key")
    extract_cmd.add_argument("--use-deepseek", action="store_true")
    extract_cmd.add_argument("--deepseek-api-key")
    extract_cmd.add_argument("--deepseek-model")
    extract_cmd.add_argument("--deepseek-base-url")
    extract_cmd.add_argument("--llm-pages", type=int, default=12)
    extract_cmd.add_argument("--llm-chars", type=int, default=45000)

    gen = sub.add_parser("generate-symbol")
    gen.add_argument("work_dir")
    gen.add_argument("--config", default=DEFAULT_CONFIG_FILE)
    gen.add_argument("--footprint", default="")
    gen.add_argument("--no-kipart", action="store_true")
    gen.add_argument("--pin-spacing", type=float)
    gen.add_argument("--max-pins-per-side", type=int)
    gen.add_argument("--pin-name-mode", choices=["full", "primary"])
    gen.add_argument("--no-split-units", action="store_true")

    match = sub.add_parser("match-footprint")
    match.add_argument("work_dir")
    match.add_argument("--kicad-lib", required=True)
    match.add_argument("--limit", type=int, default=10)

    review = sub.add_parser("review")
    review.add_argument("work_dir")

    bundle = sub.add_parser("bundle")
    bundle.add_argument("work_dir")
    bundle.add_argument("--out", required=True)

    run = sub.add_parser("run")
    run.add_argument("pdf")
    run.add_argument("--config", default=DEFAULT_CONFIG_FILE)
    run.add_argument("--part")
    run.add_argument("--target", help="Selected part number / component variant to extract.")
    run.add_argument("--package", help="Selected package name or code, e.g. LQFP-64.")
    run.add_argument("--pin-count", type=int, help="Selected target pin count.")
    run.add_argument("--out")
    run.add_argument("--kicad-lib")
    run.add_argument("--footprint", default="")
    run.add_argument("--no-kipart", action="store_true")
    run.add_argument("--use-llm", action="store_true")
    run.add_argument("--llm-provider")
    run.add_argument("--api-key")
    run.add_argument("--use-deepseek", action="store_true")
    run.add_argument("--deepseek-api-key")
    run.add_argument("--deepseek-model")
    run.add_argument("--deepseek-base-url")
    run.add_argument("--llm-pages", type=int)
    run.add_argument("--llm-chars", type=int, default=45000)
    run.add_argument("--top-pages", type=int)
    run.add_argument("--verbose", action="store_true", help="Print detailed phase progress to stderr.")

    args = parser.parse_args(argv)
    if args.command == "init-config":
        save_config(default_config(), Path(args.out))
    elif args.command == "ingest":
        ingest_pdf(Path(args.pdf), Path(args.out), part_name=args.part, top_pages=args.top_pages)
    elif args.command == "targets":
        config = load_config(Path(args.config))
        work_dir = Path(args.out)
        ingest_pdf(Path(args.pdf), work_dir, part_name=args.part, top_pages=args.top_pages)
        provider = config.get_provider(args.llm_provider)
        if args.deepseek_model:
            provider.model = args.deepseek_model
        if args.deepseek_base_url:
            provider.base_url = args.deepseek_base_url
        found = identify_targets_with_llm(
            work_dir,
            provider,
            api_key=args.api_key or args.deepseek_api_key,
            max_pages=args.llm_pages,
            max_chars=args.llm_chars,
        )
        print(json.dumps([target.__dict__ for target in found], ensure_ascii=False, indent=2))
    elif args.command == "extract":
        _ensure_part_json(Path(args.work_dir))
        _apply_target_args(Path(args.work_dir), args)
        if args.use_llm or args.use_deepseek:
            _run_llm_extract(args, Path(args.work_dir))
        else:
            extract(Path(args.work_dir))
    elif args.command == "generate-symbol":
        config = load_config(Path(args.config))
        backend = _get_backend(config.backend)
        layout = config.symbol_layout
        if args.pin_spacing is not None:
            layout.pin_spacing_mm = args.pin_spacing
        if args.max_pins_per_side is not None:
            layout.max_pins_per_side = args.max_pins_per_side
        if args.pin_name_mode:
            layout.pin_name_mode = args.pin_name_mode
        if args.no_split_units:
            layout.split_units = False
        ir = load_ir(Path(args.work_dir) / "part.json")
        warnings = backend.generate_symbol(ir, Path(args.work_dir), layout, footprint=args.footprint)
        for warning in warnings:
            print(f"WARN {warning}")
    elif args.command == "match-footprint":
        config = load_config(Path(args.config))
        backend = _get_backend(config.backend)
        ir = load_ir(Path(args.work_dir) / "part.json")
        backend.match_footprints(ir, Path(args.work_dir), [args.kicad_lib])
    elif args.command == "review":
        config = load_config(Path(args.config))
        backend = _get_backend(config.backend)
        ir = load_ir(Path(args.work_dir) / "part.json")
        backend.run_review(ir, Path(args.work_dir))
    elif args.command == "bundle":
        copy_bundle(Path(args.work_dir), Path(args.out))
    elif args.command == "run":
        verbose = getattr(args, "verbose", False)
        config = load_config(Path(args.config))
        work_dir = Path(args.out) if args.out else _default_output_dir(Path(args.pdf), args.part)
        logger = PipelineLogger(work_dir)

        phase_offset = int(os.environ.get("DATASHEETREADER_PHASE_OFFSET", "0") or "0")
        total_steps = int(os.environ.get("DATASHEETREADER_PHASE_TOTAL", "6") or "6")

        # Phase logging helper
        def _phase(step: int, total: int, label: str) -> None:
            display_step = phase_offset + step
            clean_label = label.rstrip(".")
            print(f"[{display_step}/{total}] {clean_label}...", file=sys.stderr, flush=True)

        current = 0

        if verbose:
            part_label = args.part or Path(args.pdf).stem
            provider_name = config.llm_provider
            model_name = config.get_provider().model
            print(f"DatasheetReader pipeline for '{part_label}'", file=sys.stderr)
            print(f"  Config: {args.config}", file=sys.stderr)
            print(f"  LLM provider: {provider_name} / {model_name}", file=sys.stderr)
            print(f"  Output: {work_dir}", file=sys.stderr)

        logger.log(
            "start",
            "local",
            "datasheetreader",
            "Start datasheet-to-symbol pipeline.",
            inputs={"pdf": args.pdf, "config": args.config, "part": args.part},
            outputs={"work_dir": str(work_dir)},
            details={
                "llm_provider": config.llm_provider,
                "symbol_layout": config.symbol_layout.__dict__,
                "evidence": config.evidence.__dict__,
            },
        )

        # Phase 1: Ingest & page selection
        current += 1
        use_llm = args.use_llm or args.use_deepseek
        if use_llm:
            _phase(current, total_steps, "Ingesting PDF, keyword-classifying pages, AI filtering evidence...")
        else:
            _phase(current, total_steps, "Ingesting PDF, classifying pages, exporting evidence images")

        review_page_limit = args.top_pages or config.evidence.top_review_pages
        ingest_pdf(
            Path(args.pdf),
            work_dir,
            part_name=args.part,
            top_pages=review_page_limit,
            review_roles=config.evidence.review_roles,
        )
        _apply_target_args(work_dir, args)
        page_summary = _page_index_summary(work_dir)
        keyword_pages = page_summary.get("pages_indexed", 0)

        # LLM-based page filtering (narrows keyword-matched evidence to truly relevant pages)
        if use_llm:
            provider = config.get_provider(args.llm_provider or ("deepseek" if args.use_deepseek else None))
            if verbose:
                print(f"        Keyword matched: {keyword_pages} candidate pages", file=sys.stderr)
                print(f"        Calling {provider.name} to filter out false positives...", file=sys.stderr)
            selected = filter_review_pages_with_llm(
                work_dir, provider,
                api_key=args.api_key or args.deepseek_api_key,
                review_roles=config.evidence.review_roles,
                top_pages=review_page_limit,
                target=load_ir(work_dir / "part.json").selected_target,
            )
            if selected:
                # Re-export evidence for only the LLM-selected pages
                evidence_pages = export_filtered_evidence(
                    Path(args.pdf), work_dir, selected,
                    review_roles=config.evidence.review_roles,
                )
                # Update part.json with filtered evidence
                ir = load_ir(work_dir / "part.json")
                ir.evidence_pages = evidence_pages
                save_ir(ir, work_dir / "part.json")
                if verbose:
                    before = keyword_pages
                    after = len(selected)
                    print(f"        AI filtered: {before} -> {after} pages ({before - after} false positives removed)", file=sys.stderr)
            else:
                if verbose:
                    print(f"        AI filter returned no results; keeping keyword-matched pages", file=sys.stderr)

        if verbose:
            final = len(load_ir(work_dir / "part.json").evidence_pages)
            print(f"        Evidence: {final} pages exported to {work_dir / 'evidence'}", file=sys.stderr)

        logger.log(
            "ingest",
            "ai" if use_llm else "local",
            "PyMuPDF" + (" + LLM filter" if use_llm else ""),
            "Index PDF text/tables, classify pages, and export review evidence pages."
            + (" LLM filtered keyword-matched candidates to remove false positives." if use_llm else ""),
            inputs={"pdf": args.pdf, "review_roles": config.evidence.review_roles, "top_pages": review_page_limit},
            outputs=_existing_outputs(work_dir, ["page-index.jsonl", "part.json", "evidence", "page-filter-decision.json"]),
            details=page_summary,
        )

        # Phase 2: Extract pins
        current += 1
        _phase(current, total_steps, "Extracting pins and packages")
        if args.use_llm or args.use_deepseek:
            provider = config.get_provider(args.llm_provider or ("deepseek" if args.use_deepseek else None))
            if verbose:
                print(f"        Calling {provider.name} API (model: {provider.model}, max_tokens: {provider.max_tokens})...", file=sys.stderr)
            _run_llm_extract(args, work_dir)
            if verbose:
                ir = load_ir(work_dir / "part.json")
                print(f"        Extracted {len(ir.pins)} pins, {len(ir.packages)} packages", file=sys.stderr)
            logger.log(
                "extract",
                "ai",
                f"{provider.name}:{provider.model}",
                "Extract pins/packages, select review pages, and propose symbol split strategy.",
                inputs={
                    "context_roles": config.evidence.ai_context_roles,
                    "max_pages": args.llm_pages or config.evidence.top_ai_pages,
                    "max_chars": args.llm_chars,
                },
                outputs=_existing_outputs(work_dir, ["part.json", "pins.csv", f"{provider.name}-extraction.json"]),
                details={"api_key_env": provider.api_key_env, "base_url": provider.base_url},
            )
        else:
            _phase(current, total_steps, "Extracting pins (local heuristics)")
            extract(work_dir)
            ir = load_ir(work_dir / "part.json")
            if verbose:
                print(f"        Extracted {len(ir.pins)} pins via local heuristics", file=sys.stderr)
            logger.log(
                "extract",
                "local",
                "PyMuPDF table parser",
                "Extract pins using local text/table heuristics because LLM was not enabled.",
                outputs=_existing_outputs(work_dir, ["part.json", "pins.csv"]),
            )

        # Phase 3: Symbol decision
        current += 1
        _phase(current, total_steps, "Deciding symbol layout (single unit vs split)")
        layout = config.symbol_layout
        decision = decide_symbol_layout(work_dir, layout)
        if verbose:
            print(f"        Decision: {'split' if decision.split_units else 'single'} unit(s), source: {decision.source}", file=sys.stderr)
        logger.log(
            "symbol-decision",
            decision.source,
            "AI decision" if decision.source == "ai" else "heuristic/config decision",
            "Choose whether the KiCad symbol should be one unit or split into functional units.",
            outputs=_existing_outputs(work_dir, ["symbol-decision.json", "part.json"]),
            details=decision.__dict__,
        )

        # Phase 4: Generate symbol(s)
        current += 1
        backend = _get_backend(config.backend)
        ir = load_ir(work_dir / "part.json")
        if decision.source == "ai":
            _phase(current, total_steps, f"Generating {backend.name.title()} symbols (multi-variant: AI-decision + opposite)")
            _write_strategy_report(work_dir, decision, verbose)
            warnings = backend.generate_symbol_variants(ir, work_dir, layout, footprint=args.footprint)
        else:
            _phase(current, total_steps, f"Generating {backend.name.title()} symbol")
            warnings = backend.generate_symbol(ir, work_dir, layout, footprint=args.footprint)
        for warning in warnings:
            print(f"WARN {warning}", file=sys.stderr)
        if verbose and not warnings:
            sym_path = work_dir / "symbol.kicad_sym"
            if sym_path.exists():
                print(f"        Wrote {sym_path}", file=sys.stderr)
            if decision.source == "ai":
                for variant in ["symbol_single.kicad_sym", "symbol_split.kicad_sym"]:
                    vp = work_dir / variant
                    if vp.exists():
                        print(f"        Wrote {vp} (variant)", file=sys.stderr)
        logger.log(
            "symbol",
            "local",
            backend.name,
            f"Generate {backend.name} symbol(s)."
            + (" Multi-variant (AI decision)." if decision.source == "ai" else ""),
            inputs={"footprint": args.footprint, "split_units": layout.split_units},
            outputs=_existing_outputs(work_dir, ["pins.kipart.csv", "symbol.kicad_sym",
                                                  "symbol_single.kicad_sym", "symbol_split.kicad_sym"]),
            details={"warnings": warnings, "decision_source": decision.source},
        )

        # Phase 5: Match footprints
        current += 1
        _phase(current, total_steps, f"Matching {backend.name.title()} footprints")
        library_roots = [args.kicad_lib] if args.kicad_lib else config.kicad_footprint_libraries
        candidates = backend.match_footprints(ir, work_dir, library_roots)
        if verbose and candidates:
            print(f"        Found {len(candidates)} footprint candidates", file=sys.stderr)
        logger.log(
            "footprint",
            "local",
            backend.name,
            f"Search configured footprint libraries for compatible existing footprints.",
            inputs={"kicad_lib": args.kicad_lib, "configured_libraries": config.kicad_footprint_libraries},
            outputs=_existing_outputs(work_dir, ["footprint_candidates.json"]),
        )

        # Phase 6: Review
        current += 1
        _phase(current, total_steps, "Running review checks")
        backend.run_review(ir, work_dir)
        if verbose:
            print(f"        Report: {work_dir / 'review-report.md'}", file=sys.stderr)
        print(f"Done. Output: {work_dir}", file=sys.stderr)
        logger.log(
            "review",
            "local",
            backend.name,
            "Run consistency checks and export symbol SVG when available.",
            outputs=_existing_outputs(work_dir, ["review-report.md", "symbol-svg", "pipeline-log.jsonl", "pipeline-report.md"]),
        )


def _ensure_part_json(work_dir: Path) -> None:
    path = work_dir / "part.json"
    if not path.exists():
        work_dir.mkdir(parents=True, exist_ok=True)
        save_ir(PartIR(part=DatasheetPart(mpn=work_dir.name)), path)


def _apply_target_args(work_dir: Path, args: argparse.Namespace) -> None:
    selected = _target_from_args(args)
    if selected is None:
        return
    _ensure_part_json(work_dir)
    ir = load_ir(work_dir / "part.json")
    ir.selected_target = selected
    if selected.part_number:
        ir.part.mpn = selected.part_number
    if not any(_same_target(existing, selected) for existing in ir.targets):
        ir.targets.append(selected)
    save_ir(ir, work_dir / "part.json")


def _target_from_args(args: argparse.Namespace) -> ComponentTarget | None:
    target_name = getattr(args, "target", None) or getattr(args, "part", None)
    package = getattr(args, "package", None)
    pin_count = getattr(args, "pin_count", None)
    if not target_name and not package and pin_count is None:
        return None
    return ComponentTarget(
        part_number=target_name or "",
        package=package or "",
        package_family=_package_family(package or ""),
        pin_count=pin_count,
        rationale="Selected from CLI arguments.",
        confidence=1.0,
    )


def _same_target(left: ComponentTarget, right: ComponentTarget) -> bool:
    return (
        left.part_number == right.part_number
        and left.package == right.package
        and left.pin_count == right.pin_count
    )


def _package_family(package: str) -> str:
    if not package:
        return ""
    return package.split("-", 1)[0].split("_", 1)[0].upper()


def _default_output_dir(pdf_path: Path, part_name: str | None = None) -> Path:
    name = part_name or pdf_path.stem
    safe_name = "".join(char if char.isalnum() or char in "._+-" else "_" for char in name).strip("_")
    return Path("output") / (safe_name or "datasheet")


def _get_backend(backend_name: str):
    """Resolve a backend name to a Backend instance."""
    if backend_name == "kicad":
        return KiCadBackend()
    raise ValueError(f"Unknown backend: '{backend_name}'. Supported: kicad")


def _match_configured_footprints(work_dir: Path, kicad_lib: str | None, config) -> None:
    library_roots = [kicad_lib] if kicad_lib else config.kicad_footprint_libraries
    for library_root in library_roots:
        if not library_root:
            continue
        root = Path(library_root).expanduser()
        if root.exists():
            match_footprints(work_dir, root)
            return
        print(f"WARN KiCad footprint library not found: {root}")


def _write_strategy_report(work_dir: Path, decision, verbose: bool) -> None:
    """Write AI symbol strategy report as Markdown."""
    lines = [
        "# Symbol Strategy Report",
        "",
        f"**Decision**: {'Split into multiple units' if decision.split_units else 'Single unit'}",
        f"**Source**: {decision.source}",
        f"**Strategy**: {decision.strategy}",
        f"**Confidence**: {decision.confidence:.0%}",
        "",
        "## Rationale",
        "",
        decision.rationale,
        "",
        "## Indicators",
        "",
    ]
    indicators = decision.indicators
    if isinstance(indicators, dict):
        for key, value in sorted(indicators.items()):
            lines.append(f"- **{key}**: {value}")
    lines.append("")
    lines.append("## Unit Assignments")
    lines.append("")
    unit_assignments = indicators.get("unit_assignments") if isinstance(indicators, dict) else None
    if unit_assignments and isinstance(unit_assignments, list):
        for ua in unit_assignments:
            if isinstance(ua, dict):
                unit_name = ua.get("unit", "?")
                pins = ua.get("pins", [])
                lines.append(f"- **{unit_name}**: {', '.join(str(p) for p in pins)}")
    else:
        lines.append("(no explicit unit assignments)")
    lines.extend([
        "",
        "## Variants Generated",
        "",
        f"- `symbol.kicad_sym` — primary variant ({'split' if decision.split_units else 'single'} unit)",
        f"- `symbol_single.kicad_sym` — single-unit variant",
        f"- `symbol_split.kicad_sym` — split-unit variant",
        "",
    ])
    report_path = work_dir / "symbol-strategy.md"
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if verbose:
        print(f"        AI strategy report: {report_path}", file=sys.stderr)


def _existing_outputs(work_dir: Path, names: list[str]) -> dict[str, str]:
    outputs: dict[str, str] = {}
    for name in names:
        path = work_dir / name
        if path.exists():
            outputs[name] = str(path)
    return outputs


def _page_index_summary(work_dir: Path) -> dict[str, object]:
    import json

    index_path = work_dir / "page-index.jsonl"
    if not index_path.exists():
        return {}
    role_counts: dict[str, int] = {}
    records = 0
    for line in index_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        records += 1
        item = json.loads(line)
        for role in item.get("roles") or []:
            role_counts[role] = role_counts.get(role, 0) + 1
    return {"pages_indexed": records, "role_counts": dict(sorted(role_counts.items()))}


def _run_llm_extract(args: argparse.Namespace, work_dir: Path) -> None:
    try:
        app_config = load_config(Path(args.config))
        provider_name = args.llm_provider or ("deepseek" if args.use_deepseek else None)
        provider = app_config.get_provider(provider_name)
        if args.deepseek_model:
            provider.model = args.deepseek_model
        if args.deepseek_base_url:
            provider.base_url = args.deepseek_base_url
        api_key = args.api_key or args.deepseek_api_key
        extract_with_llm(
            work_dir,
            provider,
            api_key=api_key,
            max_pages=args.llm_pages or app_config.evidence.top_ai_pages,
            max_chars=args.llm_chars,
            context_roles=app_config.evidence.ai_context_roles,
            review_roles=app_config.evidence.review_roles,
        )
    except (LLMError, ValueError) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        raise SystemExit(2) from None
