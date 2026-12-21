from __future__ import annotations

from hypothesis import given, settings, strategies as st

from scbench.adapters.fake import FakeToolAdapter
from scbench.adapters.fake.common import fake_rule
from scbench.core import ExclusionFlagReason
from scbench.gates import GateContext, GateRegistry
from scbench.gates.proof_gates import register_proof_gates
from scbench.source import EscapeHatchCatalog, inventory_escape_hatches
from scbench.store import InMemoryResultsStore
from tests.gate_helpers import gate_run, gate_task, source_analysis


# Feature: spark-creusot-controlled-benchmark, Property 26: Escape-Hatch declaration matching and gates are exact
# **Validates: Requirements 21.5, 21.6, 21.7, 21.9, 21.10, 34.1, 34.2, 34.3, 34.4**
@settings(max_examples=100)
@given(
    declared=st.lists(st.booleans(), min_size=1, max_size=8),
    allowed=st.booleans(),
)
def test_escape_hatch_declaration_matching_and_gates_are_exact(
    declared: list[bool], allowed: bool
) -> None:
    source = {"main.toy": "".join("trusted-region bypass\n" for _ in declared)}
    declarations = tuple(
        {
            "declaration_id": f"d{index}",
            "kind": "trusted-region",
            "locations": [
                {"repo_path": "main.toy", "line": index + 1, "end_line": index + 1}
            ],
            "justification": "generated declaration",
        }
        for index, is_declared in enumerate(declared)
        if is_declared
    )
    catalog = EscapeHatchCatalog(
        rule=fake_rule("fake-toy-escape-hatch-catalog"),
        kinds=("trusted-region", "uncataloged"),
    )
    inventory = inventory_escape_hatches(
        FakeToolAdapter(), source, catalog, declarations=declarations
    )
    assert tuple(item.declared for item in inventory.detections) == tuple(declared)
    assert inventory.counts_by_kind == {
        "trusted-region": len(declared),
        "uncataloged": 0,
    }
    task = gate_task(escape_hatches="allowed" if allowed else "not allowed")
    run = gate_run(task, source_analysis=source_analysis(escape_hatches=inventory))
    registry = GateRegistry()

    @registry.register("collection", "Requirement 21.8")
    def collection(context):  # type: ignore[no-untyped-def]
        return ()

    register_proof_gates(registry)
    evaluation = registry.evaluate(
        GateContext(run=run, task=task, store=InMemoryResultsStore())
    )
    by_reason = {flag.reason_code: flag for flag in evaluation.flags}
    undeclared_count = sum(not value for value in declared)
    assert (ExclusionFlagReason.UNDECLARED_ESCAPE_HATCH in by_reason) == bool(
        undeclared_count
    )
    assert (ExclusionFlagReason.FORBIDDEN_ESCAPE_HATCH in by_reason) == (not allowed)
    if undeclared_count:
        assert len(
            by_reason[ExclusionFlagReason.UNDECLARED_ESCAPE_HATCH].evidence[
                "escape_hatches"
            ]
        ) == undeclared_count
    if not allowed:
        assert len(
            by_reason[ExclusionFlagReason.FORBIDDEN_ESCAPE_HATCH].evidence[
                "escape_hatches"
            ]
        ) == len(declared)
