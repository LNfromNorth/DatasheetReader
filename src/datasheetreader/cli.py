from __future__ import annotations

from pathlib import Path
import argparse
import sys

from .bundle import copy_bundle
from .config import DEFAULT_CONFIG_FILE, load_config, save_config, default_config
from .deepseek import extract_with_llm
from .extraction import extract
from .footprint import match_footprints
from .llm import LLMError
from .models import PartIR, DatasheetPart, save_ir
from .pdf_pipeline import ingest_pdf
from .pipeline_log import PipelineLogger
from .review import run_review
from .symbol import generate_symbol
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

    extract_cmd = sub.add_parser("extract")
    extract_cmd.add_argument("work_dir")
    extract_cmd.add_argument("--config", default=DEFAULT_CONFIG_FILE)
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

    args = parser.parse_args(argv)
    if args.command == "init-config":
        save_config(default_config(), Path(args.out))
    elif args.command == "ingest":
        ingest_pdf(Path(args.pdf), Path(args.out), part_name=args.part, top_pages=args.top_pages)
    elif args.command == "extract":
        _ensure_part_json(Path(args.work_dir))
        if args.use_llm or args.use_deepseek:
            _run_llm_extract(args, Path(args.work_dir))
        else:
            extract(Path(args.work_dir))
    elif args.command == "generate-symbol":
        config = load_config(Path(args.config))
        layout = config.symbol_layout
        if args.pin_spacing is not None:
            layout.pin_spacing_mm = args.pin_spacing
        if args.max_pins_per_side is not None:
            layout.max_pins_per_side = args.max_pins_per_side
        if args.pin_name_mode:
            layout.pin_name_mode = args.pin_name_mode
        if args.no_split_units:
            layout.split_units = False
        warnings = generate_symbol(
            Path(args.work_dir),
            footprint=args.footprint,
            run_kipart=not args.no_kipart,
            layout=layout,
        )
        for warning in warnings:
            print(f"WARN {warning}")
    elif args.command == "match-footprint":
        match_footprints(Path(args.work_dir), Path(args.kicad_lib), limit=args.limit)
    elif args.command == "review":
        run_review(Path(args.work_dir))
    elif args.command == "bundle":
        copy_bundle(Path(args.work_dir), Path(args.out))
    elif args.command == "run":
        config = load_config(Path(args.config))
        work_dir = Path(args.out) if args.out else _default_output_dir(Path(args.pdf), args.part)
        logger = PipelineLogger(work_dir)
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
        review_page_limit = args.top_pages or config.evidence.top_review_pages
        ingest_pdf(
            Path(args.pdf),
            work_dir,
            part_name=args.part,
            top_pages=review_page_limit,
            review_roles=config.evidence.review_roles,
        )
        logger.log(
            "ingest",
            "local",
            "PyMuPDF",
            "Index PDF text/tables and export only configured review evidence pages.",
            inputs={"pdf": args.pdf, "review_roles": config.evidence.review_roles, "top_pages": review_page_limit},
            outputs=_existing_outputs(work_dir, ["page-index.jsonl", "part.json", "evidence"]),
            details=_page_index_summary(work_dir),
        )
        if args.use_llm or args.use_deepseek:
            _run_llm_extract(args, work_dir)
            provider = config.get_provider(args.llm_provider or ("deepseek" if args.use_deepseek else None))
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
            extract(work_dir)
            logger.log(
                "extract",
                "local",
                "PyMuPDF table parser",
                "Extract pins using local text/table heuristics because LLM was not enabled.",
                outputs=_existing_outputs(work_dir, ["part.json", "pins.csv"]),
            )
        layout = config.symbol_layout
        decision = decide_symbol_layout(work_dir, layout)
        logger.log(
            "symbol-decision",
            decision.source,
            "AI decision" if decision.source == "ai" else "heuristic/config decision",
            "Choose whether the KiCad symbol should be one unit or split into functional units.",
            outputs=_existing_outputs(work_dir, ["symbol-decision.json", "part.json"]),
            details=decision.__dict__,
        )
        warnings = generate_symbol(work_dir, footprint=args.footprint, run_kipart=not args.no_kipart, layout=layout)
        for warning in warnings:
            print(f"WARN {warning}")
        logger.log(
            "symbol",
            "local",
            "KiPart" if not args.no_kipart else "internal KiCad symbol writer",
            "Generate KiCad symbol and KiPart CSV.",
            inputs={"footprint": args.footprint, "split_units": layout.split_units, "pin_name_mode": layout.pin_name_mode},
            outputs=_existing_outputs(work_dir, ["pins.kipart.csv", "symbol.kicad_sym"]),
            details={"warnings": warnings},
        )
        _match_configured_footprints(work_dir, args.kicad_lib, config)
        logger.log(
            "footprint",
            "local",
            "datasheetreader footprint matcher",
            "Search configured KiCad footprint libraries for compatible existing footprints.",
            inputs={"kicad_lib": args.kicad_lib, "configured_libraries": config.kicad_footprint_libraries},
            outputs=_existing_outputs(work_dir, ["footprint_candidates.json"]),
        )
        run_review(work_dir)
        logger.log(
            "review",
            "local",
            "datasheetreader review + kicad-cli when available",
            "Run consistency checks and export symbol SVG when KiCad CLI is installed.",
            outputs=_existing_outputs(work_dir, ["review-report.md", "symbol-svg", "pipeline-log.jsonl", "pipeline-report.md"]),
        )


def _ensure_part_json(work_dir: Path) -> None:
    path = work_dir / "part.json"
    if not path.exists():
        work_dir.mkdir(parents=True, exist_ok=True)
        save_ir(PartIR(part=DatasheetPart(mpn=work_dir.name)), path)


def _default_output_dir(pdf_path: Path, part_name: str | None = None) -> Path:
    name = part_name or pdf_path.stem
    safe_name = "".join(char if char.isalnum() or char in "._+-" else "_" for char in name).strip("_")
    return Path("output") / (safe_name or "datasheet")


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
