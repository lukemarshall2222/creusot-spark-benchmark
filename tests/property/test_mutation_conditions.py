from __future__ import annotations

from uuid import uuid4

from hypothesis import given, strategies as st

from scbench.core import ExperimentalCondition, Hash, content_hash
from scbench.run.checks.conditions import mutation_condition_failures
from scbench.run.models import MutationReference, RunKind, RunRecordReference
from tests.run_helpers import request


# Feature: spark-creusot-controlled-benchmark, Property 7: Mutation conditions equal Base Run conditions
# **Validates: Requirements 4.6**
@given(
    requested=st.sampled_from(tuple(ExperimentalCondition)),
    base=st.sampled_from(tuple(ExperimentalCondition)),
)
def test_mutation_condition_is_accepted_exactly_when_it_equals_base(
    requested: ExperimentalCondition, base: ExperimentalCondition
) -> None:
    base_ref = RunRecordReference(
        record_id=uuid4(),
        content_hash=Hash.from_hex(content_hash("property-7-v1", base.value.encode())),
    )
    run_request = request(
        condition=requested,
        run_kind=RunKind.MUTATION,
        base_run=base_ref,
        mutation=MutationReference(
            mutation_id="mutation", kind="source-level identifier renaming"
        ),
    )

    failures = mutation_condition_failures(run_request, base)

    assert (failures == ()) is (requested == base)
    if failures:
        assert failures[0].code == "mutation-condition-mismatch"
        assert failures[0].details == {
            "mutation_condition": requested.value,
            "base_condition": base.value,
        }
