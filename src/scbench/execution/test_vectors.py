"""Compilation and separately timed execution of shared Test Vectors."""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

from pydantic import Field, model_validator

from scbench.adapters.protocol import ProcessPlan, ToolAdapter
from scbench.config.models import OutputComparisonRule, TestConfiguration
from scbench.core import Hash, RunStatus, StrictModel, UtcInstant, WallClockTimeMs
from scbench.corpus.models import BinaryFixture, DataFixture, JsonFixture, TestVector
from scbench.execution.engine import utc_now_ms


class TestResultStatus(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    NOT_EXECUTED = "not executed"


class TestBuildResult(StrictModel):
    succeeded: bool
    compiler_output: bytes = b""
    executable: str | None = None
    exit_status: int | None = None


class VectorObservation(StrictModel):
    completed: bool
    timed_out: bool = False
    output: DataFixture | None = None
    error_kind: str | None = None
    exit_status: int | None = None
    raw_output: bytes = b""


class TestVectorResult(StrictModel):
    test_vector_id: str = Field(min_length=1)
    status: TestResultStatus
    reason: str | None = None
    observed_output: DataFixture | None = None
    observed_error: str | None = None
    wall_time: WallClockTimeMs | None = None

    @model_validator(mode="after")
    def validate_result(self) -> "TestVectorResult":
        if self.status == TestResultStatus.PASS and self.reason is not None:
            raise ValueError("passing Test Vector cannot carry a failure reason")
        if self.status != TestResultStatus.PASS and not self.reason:
            raise ValueError("failed or unexecuted Test Vector requires a reason")
        return self


class TestPhaseResult(StrictModel):
    plan_id: str
    compiler: str
    compiler_version: str
    compiler_flags: tuple[str, ...]
    runtime_checks_enabled: bool
    started_at: UtcInstant
    ended_at: UtcInstant
    wall_time: WallClockTimeMs
    compilation_succeeded: bool
    compiler_output: bytes
    compiler_output_path: str | None = None
    results: tuple[TestVectorResult, ...]


class TestExecutor(Protocol):
    def compile(self, plan: ProcessPlan, configuration: TestConfiguration, output_root: Path) -> TestBuildResult: ...
    def run_vector(
        self,
        build: TestBuildResult,
        vector: TestVector,
        *,
        timeout_ms: int,
        output_root: Path,
    ) -> VectorObservation: ...


class CallableTestExecutor:
    """Simple real/fake executor adapter used by integration fixtures."""

    def __init__(
        self,
        compile_fn: Callable[[ProcessPlan, TestConfiguration, Path], TestBuildResult],
        run_fn: Callable[[TestBuildResult, TestVector, int, Path], VectorObservation],
    ) -> None:
        self.compile_fn = compile_fn
        self.run_fn = run_fn

    def compile(self, plan: ProcessPlan, configuration: TestConfiguration, output_root: Path) -> TestBuildResult:
        return self.compile_fn(plan, configuration, output_root)

    def run_vector(self, build: TestBuildResult, vector: TestVector, *, timeout_ms: int, output_root: Path) -> VectorObservation:
        return self.run_fn(build, vector, timeout_ms, output_root)


def _binary_bytes(fixture: BinaryFixture, resolver: Callable[[Hash], bytes] | None) -> bytes | None:
    return resolver(fixture.content_hash) if resolver is not None else None


def compare_output(
    expected: DataFixture,
    observed: DataFixture | None,
    rule: OutputComparisonRule,
    *,
    binary_resolver: Callable[[Hash], bytes] | None = None,
) -> bool:
    if observed is None or expected.kind != observed.kind:
        return False
    if isinstance(expected, BinaryFixture) and isinstance(observed, BinaryFixture):
        expected_bytes = _binary_bytes(expected, binary_resolver)
        observed_bytes = _binary_bytes(observed, binary_resolver)
        if expected_bytes is not None and observed_bytes is not None:
            return expected_bytes == observed_bytes
        return expected.content_hash == observed.content_hash and expected.byte_size == observed.byte_size
    if not isinstance(expected, JsonFixture) or not isinstance(observed, JsonFixture):
        return False
    if rule.kind == "exact-json":
        return expected.value == observed.value
    if rule.kind == "exact-text":
        return isinstance(expected.value, str) and expected.value == observed.value
    if rule.kind == "numeric-tolerance":
        if isinstance(expected.value, bool) or isinstance(observed.value, bool):
            return False
        if not isinstance(expected.value, (int, float)) or not isinstance(observed.value, (int, float)):
            return False
        absolute = float(rule.absolute_tolerance.root) if rule.absolute_tolerance is not None else 0.0
        relative = float(rule.relative_tolerance.root) if rule.relative_tolerance is not None else 0.0
        return math.isclose(float(expected.value), float(observed.value), abs_tol=absolute, rel_tol=relative)
    if rule.kind == "binary":
        return json.dumps(expected.value, sort_keys=True, separators=(",", ":")) == json.dumps(observed.value, sort_keys=True, separators=(",", ":"))
    return False


def _not_executed(vectors: Sequence[TestVector], reason: str) -> tuple[TestVectorResult, ...]:
    return tuple(
        TestVectorResult(test_vector_id=vector.test_vector_id, status=TestResultStatus.NOT_EXECUTED, reason=reason)
        for vector in vectors
    )


class TestVectorRunner:
    def __init__(
        self,
        adapter: ToolAdapter,
        executor: TestExecutor,
        *,
        binary_resolver: Callable[[Hash], bytes] | None = None,
    ) -> None:
        self.adapter = adapter
        self.executor = executor
        self.binary_resolver = binary_resolver

    def run(
        self,
        *,
        task: Any,
        solution: Any,
        vectors: Sequence[TestVector],
        configuration: TestConfiguration,
        verification_status: RunStatus,
        output_root: str | Path,
    ) -> TestPhaseResult:
        root = Path(output_root)
        root.mkdir(parents=True, exist_ok=True)
        plan = self.adapter.plan_tests(task, solution)
        started_at = utc_now_ms()
        started_ns = time.monotonic_ns()
        compiler_output_path: str | None = None
        if verification_status in {RunStatus.TOOL_ERROR, RunStatus.RUN_TIMEOUT}:
            results = _not_executed(vectors, f"verification Run_Status was {verification_status.value}")
            build = TestBuildResult(succeeded=False)
        else:
            build = self.executor.compile(plan, configuration, root)
            if build.compiler_output:
                path = root / "compiler-output.log"
                path.write_bytes(build.compiler_output)
                compiler_output_path = str(path)
            if not build.succeeded:
                results = _not_executed(vectors, "test executable compilation failed")
            else:
                collected: list[TestVectorResult] = []
                for vector in vectors:
                    vector_started = time.monotonic_ns()
                    observation = self.executor.run_vector(
                        build,
                        vector,
                        timeout_ms=configuration.per_vector_time_limit.root,
                        output_root=root,
                    )
                    elapsed = (time.monotonic_ns() - vector_started) // 1_000_000
                    wall = WallClockTimeMs(root=elapsed)
                    if observation.timed_out or not observation.completed:
                        collected.append(TestVectorResult(
                            test_vector_id=vector.test_vector_id,
                            status=TestResultStatus.FAIL,
                            reason="per-Test_Vector time limit exceeded" if observation.timed_out else "test executable terminated abnormally",
                            observed_output=observation.output,
                            observed_error=observation.error_kind,
                            wall_time=wall,
                        ))
                        continue
                    if vector.expected_error is not None:
                        matched = observation.error_kind == vector.expected_error.kind
                    else:
                        matched = compare_output(
                            vector.expected_output,
                            observation.output,
                            configuration.output_comparison,
                            binary_resolver=self.binary_resolver,
                        )
                    collected.append(TestVectorResult(
                        test_vector_id=vector.test_vector_id,
                        status=TestResultStatus.PASS if matched else TestResultStatus.FAIL,
                        reason=None if matched else "observed output or error did not match the Test_Vector expectation",
                        observed_output=observation.output,
                        observed_error=observation.error_kind,
                        wall_time=wall,
                    ))
                results = tuple(collected)
        ended_ns = time.monotonic_ns()
        return TestPhaseResult(
            plan_id=plan.plan_id,
            compiler=configuration.build.compiler,
            compiler_version=configuration.build.compiler_version,
            compiler_flags=tuple(configuration.build.flags),
            runtime_checks_enabled=configuration.runtime_checks_enabled,
            started_at=started_at,
            ended_at=utc_now_ms(),
            wall_time=WallClockTimeMs(root=(ended_ns - started_ns) // 1_000_000),
            compilation_succeeded=build.succeeded,
            compiler_output=build.compiler_output,
            compiler_output_path=compiler_output_path,
            results=results,
        )
