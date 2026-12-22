from __future__ import annotations

from hypothesis import given, strategies as st

from scbench.reproduce import ReproductionWorkerSelector, derive_worker_requirements
from tests.unit.test_reproduction_workers import candidate, reproduction_plan_and_record


_worker_sets = st.lists(
    st.tuples(
        st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=8),
        st.booleans(),
    ),
    min_size=0,
    max_size=10,
    unique_by=lambda item: item[0],
)


# Feature: spark-creusot-controlled-benchmark, Property 54: macOS reproduction selects only compatible authorized workers
# **Validates: Requirements 54.1, 54.2, 54.3, 54.4, 54.5, 54.6**
@given(worker_specs=_worker_sets)
def test_property_54_macos_reproduction_selects_only_compatible_authorized_workers(
    worker_specs,
) -> None:
    plan, original = reproduction_plan_and_record()
    requirements = derive_worker_requirements(plan, original)
    workers = tuple(
        candidate(identity, requirements, compatible=compatible)
        for identity, compatible in worker_specs
    )

    outcome = ReproductionWorkerSelector().select(plan, original, workers)

    compatible_identities = sorted(
        identity for identity, compatible in worker_specs if compatible
    )
    assert len(outcome.evaluations) == len(workers)
    assert outcome.requirements.assigned_settings_hash == plan.assigned_settings.settings_hash
    assert outcome.requirements.tool == original.tool.value
    assert outcome.requirements.task_id == original.task_version.task_id
    assert outcome.requirements.task_version == original.task_version.version
    assert outcome.requirements.condition == original.experimental_condition.value
    assert outcome.requirements.property_level == original.property_level.value
    assert outcome.requirements.solver_sweep == original.is_solver_sweep
    if compatible_identities:
        assert outcome.selected_worker is not None
        assert outcome.selected_worker.worker_identity == compatible_identities[0]
        assert not outcome.no_process_started
        selected_evaluation = next(
            item
            for item in outcome.evaluations
            if item.worker_identity == outcome.selected_worker.worker_identity
        )
        assert selected_evaluation.compatible
        assert selected_evaluation.missing_capabilities == ()
    else:
        assert outcome.refused and outcome.no_process_started
        assert outcome.selected_worker is None
        assert all(item.missing_capabilities for item in outcome.evaluations)
