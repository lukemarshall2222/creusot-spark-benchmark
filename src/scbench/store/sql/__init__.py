"""SQL migrations for the append-only Results Store."""

from pathlib import Path

RESULTS_STORE_MIGRATION = Path(__file__).with_name("001_results_store.sql")

__all__ = ["RESULTS_STORE_MIGRATION"]
