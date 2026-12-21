from __future__ import annotations

from uuid import uuid4

from hypothesis import given, strategies as st

from scbench.config.models import ProofAffectingSwitch
from scbench.core import Hash, MutationKind, content_hash
from scbench.run.models import MutationReference, RunKind, RunRecordReference
from scbench.run.settings import resolve_assigned_settings
from tests.run_helpers import request, run_configuration


def ref(seed: str) -> RunRecordReference:
    return RunRecordReference(
        record_id=uuid4(),
        content_hash=Hash.from_hex(content_hash("property-8-v1", seed.encode())),
    )


# Feature: spark-creusot-controlled-benchmark, Property 8: Assigned Settings are determined only by Run kind and immutable inputs
# **Validates: Requirements 8.1, 8.2, 8.3, 8.6**
@given(
    default=st.booleans(),
    supplied_a=st.dictionaries(st.text(min_size=1, max_size=8), st.integers(), max_size=3),
    supplied_b=st.dictionaries(st.text(min_size=1, max_size=8), st.integers(), max_size=3),
    run_kind=st.sampled_from(
        (
            RunKind.NORMAL,
            RunKind.COLD_RUN,
            RunKind.SOLVER_SWEEP,
            RunKind.POST_CHANGE_VERIFICATION,
            RunKind.MUTATION,
            RunKind.CONTROL_REPLAY,
            RunKind.REPRODUCTION,
        )
    ),
)
def test_assigned_settings_ignore_request_supplied_values_and_mutable_request_metadata(
    default: bool,
    supplied_a: dict[str, int],
    supplied_b: dict[str, int],
    run_kind: RunKind,
) -> None:
    configuration = run_configuration()
    policies = configuration.proof_policies
    # Replace the exact Creusot switch without changing any other immutable input.
    from scbench.core import Tool

    switches = dict(policies.affecting_switches)
    switches[Tool.CREUSOT] = [
        ProofAffectingSwitch(
            name="overflow-checks",
            default=default,
            read_locations=frozenset({"proof.toml"}),
            precedence=1,
        )
    ]
    configuration = configuration.model_copy(
        update={"proof_policies": policies.model_copy(update={"affecting_switches": switches})}
    )
    base = resolve_assigned_settings(request(), configuration).settings
    assert base is not None

    common: dict[str, object] = {"run_kind": run_kind}
    corrected = None
    base_input = None
    if run_kind == RunKind.REPRODUCTION:
        common["reproduction"] = ref("original")
        corrected = base
    elif run_kind == RunKind.MUTATION:
        common["base_run"] = ref("base")
        common["mutation"] = MutationReference(
            mutation_id="m",
            kind=MutationKind.SOLVER_SEED_CHANGE.value,
            settings_changes={"proof_affecting_switch_values.seed": 7},
        )
        base_input = base
    elif run_kind == RunKind.CONTROL_REPLAY:
        common["base_run"] = ref("control")
        base_input = base
    elif run_kind == RunKind.POST_CHANGE_VERIFICATION:
        common["change_request_id"] = "change-1"

    first_request = request(supplied_settings=supplied_a, **common)
    second_request = request(supplied_settings=supplied_b, **common)

    first = resolve_assigned_settings(
        first_request,
        configuration,
        corrected_original_run=corrected,
        base_run=base_input,
    )
    second = resolve_assigned_settings(
        second_request,
        configuration,
        corrected_original_run=corrected,
        base_run=base_input,
    )

    assert first.errors == second.errors == ()
    assert first.settings == second.settings
    assert first.settings is not None and first.settings.verify_hash()
