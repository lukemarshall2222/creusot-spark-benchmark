from __future__ import annotations

from decimal import Decimal

from hypothesis import given, strategies as st

from scbench.core import Unavailable
from scbench.metrics import calculate_performance_statistics
from scbench.performance import (
    InputExecutionStatus,
    PerformanceFailure,
    PerformanceRecord,
    PerformanceRepetition,
    PerformanceStatus,
    RepetitionKind,
    WorkloadInputExecution,
)
from tests.gate_helpers import gate_task
from tests.unit.test_performance import metric_record


# Feature: spark-creusot-controlled-benchmark, Property 40: Performance repetitions and statistics use exactly the valid measured sample
@given(
    warmups=st.lists(st.integers(min_value=0, max_value=10_000), max_size=4),
    measured=st.lists(st.integers(min_value=0, max_value=10_000), min_size=1, max_size=12),
    invalid=st.booleans(),
)
def test_property_40_performance_repetitions_and_statistics_use_exact_valid_measured_sample(
    warmups, measured, invalid
) -> None:
    """Property 40: Performance repetitions and statistics use exactly the valid measured sample.

    **Validates: Requirements 43.3, 43.4, 43.6, 43.7, 43.10, 44.1, 44.5**
    """

    task = gate_task()
    expected = task.workload.inputs[0].expected_output
    base = metric_record(
        "creusot-release",
        tuple(measured),
        status=PerformanceStatus.INVALID if invalid else PerformanceStatus.VALID,
        reasons=(PerformanceFailure(code="declared-failure", message="generated failure"),) if invalid else (),
    )
    measured_repetitions = list(base.repetitions)
    if invalid:
        first = measured_repetitions[0]
        measured_repetitions[0] = first.model_copy(update={
            "inputs": (first.inputs[0].model_copy(update={"status": InputExecutionStatus.OUTPUT_MISMATCH}),)
        })
    warmup_repetitions = tuple(
        PerformanceRepetition(
            kind=RepetitionKind.WARMUP,
            number=index + 1,
            inputs=(WorkloadInputExecution(
                workload_input_index=0,
                status=InputExecutionStatus.PASSED,
                expected=expected,
                observed=expected,
            ),),
            wall_time_ns=Unavailable.with_value(value),
        )
        for index, value in enumerate(warmups)
    )
    record = PerformanceRecord.model_validate({
        **base.model_dump(mode="python"),
        "warmup_repetition_count": len(warmups),
        "repetitions": warmup_repetitions + tuple(measured_repetitions),
    })

    execution_keys = {
        (repetition.kind, repetition.number, item.workload_input_index)
        for repetition in record.repetitions
        for item in repetition.inputs
    }
    expected_keys = {
        (kind, number, 0)
        for kind, count in ((RepetitionKind.WARMUP, len(warmups)), (RepetitionKind.MEASURED, len(measured)))
        for number in range(1, count + 1)
    }
    assert execution_keys == expected_keys
    if invalid:
        assert record.measured_times_ns() == ()
    else:
        assert record.measured_times_ns() == tuple(measured)
        statistics = calculate_performance_statistics(
            record.measured_times_ns(), quartile_method="linear", unit="nanoseconds", noise_threshold=Decimal("100")
        )
        assert statistics.sample_count == len(measured)
        assert statistics.minimum.value == min(measured)
        assert statistics.maximum.value == max(measured)
