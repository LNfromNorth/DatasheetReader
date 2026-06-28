"""EDA backend abstraction layer.

Package structure:
  base.py      — Backend abstract base class
  kicad/       — KiCad backend (KiPart + internal writer + footprint matching)
    __init__.py  — KiCadBackend class
    writer.py    — Internal KiCad S-expression symbol writer
    symbol.py    — KiPart CSV generation & kipart CLI integration
    footprint.py — KiCad footprint library matching
    review.py    — KiCad-specific review checks & kicad-cli SVG export

To add a new backend, subclass Backend and register it here.
"""
from .base import Backend

__all__ = ["Backend"]
