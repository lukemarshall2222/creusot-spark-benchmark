from __future__ import annotations

from hypothesis import given, settings, strategies as st

from scbench.adapters.evidence import TransformationEvidence
from scbench.adapters.fake.common import fake_rule, provenance
from scbench.core import ExclusionFlagReason, InteractiveLabel
from scbench.gates import GateContext, GateRegistry
from scbench.gates.proof_gates import register_proof_gates
from scbench.source import InteractiveProofRules, analyze_interactive_proof
from scbench.store import InMemoryResultsStore
from tests.gate_helpers import gate_run, gate_task, source_analysis


# Feature: spark-creusot-controlled-benchmark, Property 27: Interactive-proof labeling is deterministic
# **Validates: Requirements 22.1, 22.3, 22.4, 22.5, 22.6, 22.7, 33.1, 33.2**
@settings(max_examples=100)
@given(
    kinds=st.lists(
        st.sampled_from(("automatic", "participant", "unknown")),
        min_size=0,
        max_size=8,
    ),
    forbidden=st.booleans(),
)
def test_interactive_proof_labeling_is_deterministic(
    kinds: list[str], forbidden: bool
) -> None:
    roots = tuple(f"g{index}" for index in range(max(1, len(kinds))))
    names = {"automatic": "simplify", "participant": "split", "unknown": "mystery"}
    transformations = tuple(
        TransformationEvidence(
            root_goal_id=roots[index],
            name=names[kind],
            origin=(
                "automatic-strategy"
                if kind == "automatic"
                else "participant" if kind == "participant" else "unclassified"
            ),
            applications=1,
            **provenance("proof.json", "interactive-rules"),
        )
        for index, kind in enumerate(kinds)
    )
    rules = InteractiveProofRules(
        rule=fake_rule("interactive-rules"),
        automatic_transformations=frozenset({"simplify"}),
        participant_transformations=frozenset({"split"}),
        script_languages={".v": "Coq"},
    )
    first = analyze_interactive_proof(
        rules, transformations, (), root_goal_ids=roots
    )
    second = analyze_interactive_proof(
        rules, transformations, (), root_goal_ids=roots
    )
    assert first == second
    interactive_roots = tuple(
        roots[index] for index, kind in enumerate(kinds) if kind != "automatic"
    )
    assert first.label == (
        InteractiveLabel.INTERACTIVE
        if interactive_roots
        else InteractiveLabel.FULLY_AUTOMATIC
    )
    assert first.participant_transformations.value == len(interactive_roots)
    assert len(first.unclassified_transformations) == kinds.count("unknown")

    task = gate_task(
        interactive_proof="not allowed" if forbidden else "allowed"
    )
    run = gate_run(task, source_analysis=source_analysis(interactive=first))
    registry = GateRegistry()

    @registry.register("collection", "Requirement 22.7")
    def collection(context):  # type: ignore[no-untyped-def]
        return ()

    register_proof_gates(registry)
    evaluation = registry.evaluate(
        GateContext(run=run, task=task, store=InMemoryResultsStore())
    )
    flags = [
        flag
        for flag in evaluation.flags
        if flag.reason_code == ExclusionFlagReason.FORBIDDEN_INTERACTIVE_PROOF
    ]
    assert bool(flags) == (forbidden and bool(interactive_roots))
    if flags:
        assert flags[0].evidence["root_goal_ids"] == interactive_roots
