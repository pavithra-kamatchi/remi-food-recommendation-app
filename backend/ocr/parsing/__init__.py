"""Semantic receipt parsing: reconstructed rows -> purchased items, quantities, prices, receipt metadata."""

from .parser import SCHEMA, parse, parse_baseline  # noqa: F401
