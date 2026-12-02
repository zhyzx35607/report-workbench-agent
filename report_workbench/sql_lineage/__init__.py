"""SQL dependency extraction and catalog-backed lineage resolution."""
from .resolver import Catalog, LineageResolver, analyze

__all__ = ["Catalog", "LineageResolver", "analyze"]
