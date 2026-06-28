"""Backward-compat re-export. Use datasheetreader.backend.kicad instead."""
from .backend.kicad import KiCadBackend

def run_review(work_dir):
    from .models import load_ir
    backend = KiCadBackend()
    ir = load_ir(work_dir / "part.json")
    return backend.run_review(ir, work_dir)

def write_report(work_dir, checks):
    from .backend.kicad import _write_report
    _write_report(work_dir, checks)
