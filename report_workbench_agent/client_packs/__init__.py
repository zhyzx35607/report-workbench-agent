"""Generate client-specific project status briefs from a shared CSV."""

from .core import build_client_packs, infer_column, inspect_csv, write_client_packs

__all__ = ["build_client_packs", "infer_column", "inspect_csv", "write_client_packs"]
