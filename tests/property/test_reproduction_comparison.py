from __future__ import annotations

from hypothesis import given, strategies as st

from scbench.config.models import Tolerance
from scbench.reproduce.compare import compare_run_records
from tests.gate_helpers import gate_run
from tests.unit.test_reproduction import _timed

outcomes = st.sampled_from(["proved", "unproved", "error", "timeout"])
goal_maps = st.dictionaries(st.text(min_size=1, max_size=10), outcomes, max_size=12)


# Feature: spark-creusot-controlled-benchmark, Property 47: Reproduction comparison is an exact record diff
# **Validates: Requirements 48.3, 48.4, 48.7**
@given(
    recorded_goals=goal_maps,
    reproduced_goals=goal_maps,
    recorded_wall=st.integers(min_value=0, max_value=1_000_000),
    reproduced_wall=st.integers(min_value=0, max_value=1_000_000),
    recorded_solver=st.integers(min_value=0, max_value=1_000_000),
    reproduced_solver=st.integers(min_value=0, max_value=1_000_000),
    absolute_tolerance=st.integers(min_value=0, max_value=100_000),
)
def test_reproduction_comparison_is_exact_record_diff(
    recorded_goals,
    reproduced_goals,
    recorded_wall,
    reproduced_wall,
    recorded_solver,
    reproduced_solver,
    absolute_tolerance,
) -> None:
    recorded = _timed(gate_run(), wall=recorded_wall, solver=recorded_solver)
    reproduced = _timed(gate_run(), wall=reproduced_wall, solver=reproduced_solver)
    tolerance = Tolerance(absolute=str(absolute_tolerance), relative="0")

    comparison = compare_run_records(
        recorded,
        reproduced,
        recorded_root_goals=recorded_goals,
        reproduced_root_goals=reproduced_goals,
        wall_clock_tolerance=tolerance,
        solver_cpu_tolerance=tolerance,
    )

    shared = set(recorded_goals) & set(reproduced_goals)
    assert comparison.outcome_matches == (
        comparison.recorded_outcome == comparison.reproduced_outcome
    )
    assert {item.goal_id for item in comparison.differing_root_goals} == {
        goal for goal in shared if recorded_goals[goal] != reproduced_goals[goal]
    }
    assert {item.goal_id for item in comparison.recorded_only_root_goals} == (
        set(recorded_goals) - set(reproduced_goals)
    )
    assert {item.goal_id for item in comparison.reproduced_only_root_goals} == (
        set(reproduced_goals) - set(recorded_goals)
    )
    assert comparison.wall_clock.difference_ms == reproduced_wall - recorded_wall
    assert comparison.total_solver_cpu.difference_ms == reproduced_solver - recorded_solver
    assert comparison.wall_clock.within_tolerance == (
        abs(reproduced_wall - recorded_wall) <= absolute_tolerance
    )
    assert comparison.total_solver_cpu.within_tolerance == (
        abs(reproduced_solver - recorded_solver) <= absolute_tolerance
    )
