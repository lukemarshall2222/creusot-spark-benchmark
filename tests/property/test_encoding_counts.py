from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from hypothesis import given, settings, strategies as st

from scbench.adapters.evidence import SolverAttemptNode
from scbench.adapters.fake import FakeScenario, create_scenario_artifacts, normalize_artifacts
from scbench.adapters.fake.common import artifact_ref, fake_hash, fake_rule
from scbench.collect import (
    EncodingCountingRules,
    collect_attempts,
    collect_encoding_metrics,
    collect_goals,
    pairing_predicate,
    parse_smtlib2,
)
from scbench.core import Unavailable


pairing_fields = (
    "solver_name",
    "solver_version",
    "solver_binary_hash",
    "language",
    "counting_rules_version",
)


def _quantified_formula(assertion: int, depth: int) -> str:
    formula = "true"
    for level in reversed(range(depth)):
        quantifier = "forall" if level % 2 == 0 else "exists"
        formula = f"({quantifier} ((x_{assertion}_{level} Int)) {formula})"
    return formula


# Feature: spark-creusot-controlled-benchmark, Property 22: Encoding counts follow the registered parser and pairability predicate
# **Validates: Requirements 18.2, 18.3, 18.4, 18.5, 18.8**
@settings(max_examples=100)
@given(
    declaration_count=st.integers(min_value=0, max_value=8),
    quantifier_depths=st.lists(st.integers(min_value=0, max_value=4), max_size=8),
    comments=st.booleans(),
    mismatches=st.sets(st.sampled_from(pairing_fields), max_size=len(pairing_fields)),
)
def test_encoding_counts_follow_registered_parser_and_pairability_predicate(
    declaration_count: int,
    quantifier_depths: list[int],
    comments: bool,
    mismatches: set[str],
) -> None:
    lines = [f"(declare-const symbol_{index} Int)" for index in range(declaration_count)]
    lines.extend(
        f"(assert {_quantified_formula(index, depth)})"
        for index, depth in enumerate(quantifier_depths)
    )
    if comments:
        lines.insert(0, "; comments and whitespace are part of the sent bytes")
        lines.append("  (check-sat)  ")
    script = "\n".join(lines) + "\n"
    content = script.encode("utf-8")
    assert len(parse_smtlib2(script)) == declaration_count + len(quantifier_depths) + int(comments)

    with TemporaryDirectory() as directory:
        run = normalize_artifacts(
            create_scenario_artifacts(FakeScenario.FULLY_PROVED, directory)
        )
        root = run.root_goals[0]
        template = root.attempt_tree[0]
        assert isinstance(template, SolverAttemptNode)
        input_path = Path(directory) / "generated-property-22.smt2"
        input_path.write_bytes(content)
        reference = template.attempt.solver_input.value
        assert reference is not None
        reference = reference.model_copy(
            update={
                "artifact": artifact_ref(str(input_path), content),
                "byte_size": len(content),
                "content_hash": fake_hash(content),
            }
        )
        attempt = template.attempt.model_copy(
            update={"solver_input": Unavailable.with_value(reference)}
        )
        root = root.model_copy(
            update={"attempt_tree": (template.model_copy(update={"attempt": attempt}),)}
        )
        run = run.model_copy(update={"root_goals": (root,)})
        goals = collect_goals(run, outcome_mapping=fake_rule("property-22-outcomes"))
        attempts = collect_attempts(run, goals, is_solver_sweep=False)
        encodings = collect_encoding_metrics(
            run,
            goals,
            attempts,
            rules_by_language={
                "SMT-LIB 2": EncodingCountingRules(
                    language="SMT-LIB 2",
                    rule=fake_rule("property-22-counting-rules"),
                )
            },
        )

    assert len(encodings.inputs) == 1
    metric = encodings.inputs[0]
    assert metric.byte_size.value == len(content)
    assert metric.assertion_count.value == len(quantifier_depths)
    assert metric.quantified_formula_count.value == sum(quantifier_depths)
    assert metric.declared_symbol_count.value == declaration_count

    replacements = {
        "solver_name": "different-solver",
        "solver_version": "different-version",
        "solver_binary_hash": "f" * 64,
        "language": "different-language",
        "counting_rules_version": "different-rules",
    }
    right = metric.model_copy(
        update={name: replacements[name] for name in mismatches}
    )
    pairing = pairing_predicate(metric, right, structural=True)
    assert pairing.paired == (not mismatches)
    assert set(pairing.differences) == mismatches

    size_pairing = pairing_predicate(metric, right, structural=False)
    size_mismatches = mismatches - {"counting_rules_version"}
    assert size_pairing.paired == (not size_mismatches)
    assert set(size_pairing.differences) == size_mismatches
