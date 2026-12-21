"""Post-run Gates and the authoritative headline-eligibility predicate."""

from scbench.gates.engine import (
    GateContext,
    GateEvaluation,
    GateIncomplete,
    GateRegistry,
    deduplicate_flags,
    default_gate_registry,
    headline_eligible,
)
from scbench.gates.test_gate import SpecificationReviewAlert, store_specification_review_alert

__all__ = [
    "GateContext",
    "GateEvaluation",
    "GateIncomplete",
    "GateRegistry",
    "SpecificationReviewAlert",
    "deduplicate_flags",
    "default_gate_registry",
    "headline_eligible",
    "store_specification_review_alert",
]
