from __future__ import annotations

from tempfile import TemporaryDirectory

from hypothesis import given, settings, strategies as st

from scbench.adapters.evidence import ClockType, SolverAttemptNode
from scbench.adapters.fake import FakeScenario, create_scenario_artifacts, normalize_artifacts
from scbench.collect import collect_timings, timing_comparability
from scbench.core import AttemptResult, Unavailable


timed_attempts = st.lists(
    st.tuples(
        st.integers(min_value=0, max_value=50_000),
        st.sampled_from(list(AttemptResult)),
    ),
    min_size=1,
    max_size=10,
)


# Feature: spark-creusot-controlled-benchmark, Property 24: Timing totals and comparability are consistent
# **Validates: Requirements 19.2, 19.3, 19.4, 19.5, 19.6, 19.7**
@settings(max_examples=100)
@given(
    attempt_specs=timed_attempts,
    non_solver_cpu=st.integers(min_value=0, max_value=50_000),
    resolution_ms=st.integers(min_value=0, max_value=1_000),
    phases=st.lists(
        st.sampled_from(("front-end", "why3-generation", "solver")),
        min_size=1,
        max_size=3,
        unique=True,
    ),
    phase_difference=st.booleans(),
    clock_difference=st.booleans(),
    unavailable=st.booleans(),
)
def test_timing_totals_and_comparability_are_consistent(
    attempt_specs: list[tuple[int, AttemptResult]],
    non_solver_cpu: int,
    resolution_ms: int,
    phases: list[str],
    phase_difference: bool,
    clock_difference: bool,
    unavailable: bool,
) -> None:
    with TemporaryDirectory() as directory:
        run = normalize_artifacts(
            create_scenario_artifacts(FakeScenario.FULLY_PROVED, directory)
        )

    root = run.root_goals[0]
    template = root.attempt_tree[0]
    assert isinstance(template, SolverAttemptNode)
    nodes = []
    limited_results = {
        AttemptResult.TIMEOUT,
        AttemptResult.STEP_OR_RESOURCE_LIMIT,
        AttemptResult.INTERRUPTED,
    }
    for index, (milliseconds, result) in enumerate(attempt_specs):
        node_id = f"timed-node-{index}"
        attempt = template.attempt.model_copy(
            update={
                "attempt_id": f"timed-attempt-{index}",
                "root_goal_id": root.goal_id,
                "attempt_node_id": node_id,
                "sequence": index,
                "raw_result": result.value,
                "normalized_result": template.attempt.normalized_result.model_copy(
                    update={"value": Unavailable.with_value(result)}
                ),
                "cpu_time": template.attempt.cpu_time.model_copy(
                    update={
                        "milliseconds": Unavailable.with_value(milliseconds),
                        "resolution_ms": resolution_ms,
                    }
                ),
                "proving": result == AttemptResult.PROVED,
            }
        )
        nodes.append(template.model_copy(update={"node_id": node_id, "attempt": attempt}))
    root = root.model_copy(update={"attempt_tree": tuple(nodes)})

    total_solver = sum(milliseconds for milliseconds, _ in attempt_specs)
    limited_solver = sum(
        milliseconds
        for milliseconds, result in attempt_specs
        if result in limited_results
    )
    phase_timings = run.phase_timings.model_copy(
        update={
            "total_solver_cpu": run.phase_timings.total_solver_cpu.model_copy(
                update={
                    "milliseconds": Unavailable.with_value(total_solver),
                    "resolution_ms": resolution_ms,
                }
            ),
            "limited_or_interrupted_solver_cpu": run.phase_timings.limited_or_interrupted_solver_cpu.model_copy(
                update={
                    "milliseconds": Unavailable.with_value(limited_solver),
                    "resolution_ms": resolution_ms,
                }
            ),
            "total_cpu": run.phase_timings.total_cpu.model_copy(
                update={
                    "milliseconds": Unavailable.with_value(total_solver + non_solver_cpu),
                    "resolution_ms": resolution_ms,
                }
            ),
        }
    )
    run = run.model_copy(
        update={"root_goals": (root,), "phase_timings": phase_timings}
    )

    collected = collect_timings(run)

    assert collected.total_solver_cpu.milliseconds.value == sum(
        value.milliseconds.value for value in collected.solver_attempt_times.values()
    )
    assert collected.limited_or_stopped_solver_cpu.milliseconds.value == limited_solver
    assert limited_solver <= collected.total_solver_cpu.milliseconds.value
    assert collected.total_cpu.milliseconds.value == total_solver + non_solver_cpu
    for measurement in (
        collected.frontend,
        collected.why3_generation,
        collected.total_solver_cpu,
        collected.limited_or_stopped_solver_cpu,
        collected.total_cpu,
        collected.wall_clock,
        *collected.solver_attempt_times.values(),
    ):
        assert measurement.milliseconds.state == "value"
        assert isinstance(measurement.milliseconds.value, int)
        assert measurement.resolution_ms >= 0
        assert measurement.source in {"cgroup", "tool-report", "solver-report", "tracer"}
        assert measurement.clock_type in set(ClockType)
        assert measurement.covered_phases

    left = collected.total_solver_cpu.model_copy(
        update={"covered_phases": tuple(phases), "clock_type": ClockType.CPU}
    )
    right_phases = tuple(reversed(phases))
    if phase_difference:
        right_phases += ("test-vectors",)
    right = left.model_copy(
        update={
            "covered_phases": right_phases,
            "clock_type": ClockType.WALL_CLOCK if clock_difference else ClockType.CPU,
            "milliseconds": (
                Unavailable.unavailable("timing-not-obtained")
                if unavailable
                else left.milliseconds
            ),
        }
    )
    comparison = timing_comparability(left, right)
    assert comparison.comparable == (
        not phase_difference and not clock_difference and not unavailable
    )
