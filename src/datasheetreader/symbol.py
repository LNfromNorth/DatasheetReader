"""Backward-compat re-export. Use datasheetreader.backend.kicad instead."""
from .backend.kicad.symbol import (
    write_kipart_csv, write_kipart_csv_with_options,
    generate_symbol, generate_symbol_variants,
)
