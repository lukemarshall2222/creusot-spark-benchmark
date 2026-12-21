"""Mutable scheduler operations state, isolated from the Results Store."""

from pathlib import Path

OPERATIONS_MIGRATION = Path(__file__).with_name("sql") / "001_operations.sql"

__all__ = ["OPERATIONS_MIGRATION"]
