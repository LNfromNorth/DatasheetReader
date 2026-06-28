from __future__ import annotations

from pathlib import Path
import argparse
import json

from .bundle import copy_bundle
from .deepseek import DeepSeekConfig, extract_with_deepseek
from .extraction import extract
from .footprint import match_footprints
from .models import PartIR, DatasheetPart, save_ir
from .pdf_pipeline import ingest_pdf
from .review import run_review
from .symbol import generate_symbol


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="datasheetreader")
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init-config")
    init.add_argument("--out", default="datasheetreader.config.json")

    ingest = sub.add_parser("ingest")
    ingest.add_argument("pdf")
    ingest.add_argument("--out", required=True)
    ingest.add_argument("--part")
    ingest.add_argument("--top-pages", type=int, default=12)

    extract_cmd = sub.add_parser("extract")
    extract_cmd.add_argument("work_dir")
    extract_cmd.add_argument("--use-deepseek", action="store_true")
    extract_cmd.add_argument("--deepseek-api-key")
    extract_cmd.add_argument("--deepseek-model")
    extract_cmd.add_argument("--deepseek-base-url")
    extract_cmd.add_argument("--llm-pages", type=int, default=12)
    extract_cmd.add_argument("--llm-chars", type=int, default=45000)

    gen = sub.add_parser("generate-symbol")
    gen.add_argument("work_dir")
    gen.add_argument("--footprint", default="")
    gen.add_argument("--no-kipart", action="store_true")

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
    run.add_argument("--part")
    run.add_argument("--out", required=True)
    run.add_argument("--kicad-lib")
    run.add_argument("--footprint", default="")
    run.add_argument("--no-kipart", action="store_true")
    run.add_argument("--use-deepseek", action="store_true")
    run.add_argument("--deepseek-api-key")
    run.add_argument("--deepseek-model")
    run.add_argument("--deepseek-base-url")
    run.add_argument("--llm-pages", type=int, default=12)
    run.add_argument("--llm-chars", type=int, default=45000)
    run.add_argument("--top-pages", type=int, default=12)

    args = parser.parse_args(argv)
    if args.command == "init-config":
        Path(args.out).write_text(
            json.dumps(
                {
                    "kicad_footprint_libraries": [],
                    "enable_llm": True,
                    "llm_provider": "deepseek",
                    "deepseek_base_url": "https://api.deepseek.com",
                    "deepseek_model": "deepseek-chat",
                    "enable_ocr": False,
                    "symbol_backend": "kipart",
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    elif args.command == "ingest":
        ingest_pdf(Path(args.pdf), Path(args.out), part_name=args.part, top_pages=args.top_pages)
    elif args.command == "extract":
        _ensure_part_json(Path(args.work_dir))
        if args.use_deepseek:
            config = DeepSeekConfig.from_env(
                api_key=args.deepseek_api_key,
                model=args.deepseek_model,
                base_url=args.deepseek_base_url,
            )
            extract_with_deepseek(
                Path(args.work_dir),
                config,
                max_pages=args.llm_pages,
                max_chars=args.llm_chars,
            )
        else:
            extract(Path(args.work_dir))
    elif args.command == "generate-symbol":
        warnings = generate_symbol(Path(args.work_dir), footprint=args.footprint, run_kipart=not args.no_kipart)
        for warning in warnings:
            print(f"WARN {warning}")
    elif args.command == "match-footprint":
        match_footprints(Path(args.work_dir), Path(args.kicad_lib), limit=args.limit)
    elif args.command == "review":
        run_review(Path(args.work_dir))
    elif args.command == "bundle":
        copy_bundle(Path(args.work_dir), Path(args.out))
    elif args.command == "run":
        work_dir = Path(args.out)
        ingest_pdf(Path(args.pdf), work_dir, part_name=args.part, top_pages=args.top_pages)
        if args.use_deepseek:
            config = DeepSeekConfig.from_env(
                api_key=args.deepseek_api_key,
                model=args.deepseek_model,
                base_url=args.deepseek_base_url,
            )
            extract_with_deepseek(
                work_dir,
                config,
                max_pages=args.llm_pages,
                max_chars=args.llm_chars,
            )
        else:
            extract(work_dir)
        warnings = generate_symbol(work_dir, footprint=args.footprint, run_kipart=not args.no_kipart)
        for warning in warnings:
            print(f"WARN {warning}")
        if args.kicad_lib:
            match_footprints(work_dir, Path(args.kicad_lib))
        run_review(work_dir)


def _ensure_part_json(work_dir: Path) -> None:
    path = work_dir / "part.json"
    if not path.exists():
        work_dir.mkdir(parents=True, exist_ok=True)
        save_ir(PartIR(part=DatasheetPart(mpn=work_dir.name)), path)
