from __future__ import annotations

from pathlib import Path
import shutil


def copy_bundle(work_dir: Path, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for item in work_dir.iterdir():
        if item.name in {"page-index.jsonl"}:
            continue
        target = out_dir / item.name
        if item.is_dir():
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(item, target)
        else:
            shutil.copy2(item, target)

