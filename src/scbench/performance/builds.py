"""Performance variant builds and Unverified_Baseline Test Vector validation."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, Sequence

from pydantic import Field

from scbench.config.models import CompilerSettings, OutputComparisonRule
from scbench.core import StrictModel
from scbench.corpus.models import TestVector
from scbench.execution.test_vectors import (
    TestBuildResult,
    TestResultStatus,
    TestVectorResult,
    VectorObservation,
    compare_output,
)
from scbench.performance.models import PerformanceFailure, PerformanceVariant


class PerformanceBuildExecutor(Protocol):
    def compile_variant(
        self,
        *,
        variant: PerformanceVariant,
        source_revision: str,
        settings: CompilerSettings,
        output_root: Path,
    ) -> TestBuildResult: ...

    def run_baseline_test_vector(
        self,
        build: TestBuildResult,
        vector: TestVector,
        *,
        timeout_ms: int,
        output_root: Path,
    ) -> VectorObservation: ...


class BuildValidationResult(StrictModel):
    variant: PerformanceVariant
    source_revision: str = Field(min_length=1)
    settings: CompilerSettings
    build: TestBuildResult
    baseline_test_results: tuple[TestVectorResult, ...] = ()
    build_output_paths: tuple[str, ...] = ()
    failures: tuple[PerformanceFailure, ...] = ()

    @property
    def usable(self) -> bool:
        return self.build.succeeded and not self.failures


def compiler_setting_failures(
    settings: CompilerSettings | None,
    *,
    discovered_compiler_version: str | None,
) -> tuple[PerformanceFailure, ...]:
    failures: list[PerformanceFailure] = []
    if settings is None:
        failures.append(PerformanceFailure(code="compiler-settings-missing", message="compiler version, flags, and optimization settings are required"))
        return tuple(failures)
    if not discovered_compiler_version:
        failures.append(PerformanceFailure(code="compiler-version-absent", message="the build environment did not report a compiler version"))
    elif discovered_compiler_version != settings.compiler_version:
        failures.append(PerformanceFailure(
            code="compiler-version-mismatch",
            message=f"expected compiler version {settings.compiler_version!r}, found {discovered_compiler_version!r}",
        ))
    if settings.optimization_level is None:
        failures.append(PerformanceFailure(code="optimization-level-missing", message="the Performance_Variant has no declared optimization level"))
    return tuple(failures)


def validate_spark_variant_commits(
    checks_enabled_commit: str | None,
    checks_suppressed_commit: str | None,
) -> tuple[PerformanceFailure, ...]:
    if not checks_enabled_commit or not checks_suppressed_commit:
        return (PerformanceFailure(code="spark-commit-absent", message="both SPARK variant commits must be declared"),)
    if checks_enabled_commit != checks_suppressed_commit:
        return (PerformanceFailure(code="spark-commit-mismatch", message="both SPARK variants must be built from the same commit"),)
    return ()


def _baseline_not_executed(vectors: Sequence[TestVector], reason: str) -> tuple[TestVectorResult, ...]:
    return tuple(
        TestVectorResult(
            test_vector_id=vector.test_vector_id,
            status=TestResultStatus.NOT_EXECUTED,
            reason=reason,
        )
        for vector in vectors
    )


class VariantBuilder:
    def __init__(self, executor: PerformanceBuildExecutor) -> None:
        self.executor = executor

    def build(
        self,
        *,
        variant: PerformanceVariant,
        source_revision: str,
        settings: CompilerSettings,
        discovered_compiler_version: str | None,
        output_root: str | Path,
        baseline_test_vectors: Sequence[TestVector] = (),
        baseline_test_timeout_ms: int = 0,
        output_comparison: OutputComparisonRule | None = None,
    ) -> BuildValidationResult:
        preflight = compiler_setting_failures(
            settings, discovered_compiler_version=discovered_compiler_version
        )
        if preflight:
            return BuildValidationResult(
                variant=variant,
                source_revision=source_revision,
                settings=settings,
                build=TestBuildResult(succeeded=False),
                failures=preflight,
            )
        root = Path(output_root)
        root.mkdir(parents=True, exist_ok=True)
        build = self.executor.compile_variant(
            variant=variant,
            source_revision=source_revision,
            settings=settings,
            output_root=root,
        )
        output_paths: list[str] = []
        if build.compiler_output:
            compiler_path = root / "compiler-output.log"
            compiler_path.write_bytes(build.compiler_output)
            output_paths.append(str(compiler_path))
        failures: list[PerformanceFailure] = []
        results: tuple[TestVectorResult, ...] = ()
        if not build.succeeded:
            failures.append(PerformanceFailure(code="build-failed", message="Performance_Variant failed to build"))
            if variant == PerformanceVariant.UNVERIFIED_BASELINE:
                results = _baseline_not_executed(baseline_test_vectors, "baseline compilation failed")
                failures.extend(
                    PerformanceFailure(code="baseline-test-not-executed", message=f"Test_Vector {item.test_vector_id!r} was not executed")
                    for item in results
                )
        elif variant == PerformanceVariant.UNVERIFIED_BASELINE:
            if output_comparison is None:
                failures.append(PerformanceFailure(code="baseline-output-rule-missing", message="baseline Test_Vector output comparison rule is missing"))
                results = _baseline_not_executed(baseline_test_vectors, "output comparison rule missing")
            else:
                collected: list[TestVectorResult] = []
                for vector_index, vector in enumerate(baseline_test_vectors):
                    observation = self.executor.run_baseline_test_vector(
                        build, vector, timeout_ms=baseline_test_timeout_ms, output_root=root
                    )
                    if observation.raw_output:
                        output_path = root / f"baseline-test-{vector_index}.log"
                        output_path.write_bytes(observation.raw_output)
                        output_paths.append(str(output_path))
                    if observation.timed_out or not observation.completed:
                        reason = "baseline Test_Vector timed out" if observation.timed_out else "baseline terminated before producing an output"
                        status = TestResultStatus.FAIL
                    elif vector.expected_error is not None:
                        status = TestResultStatus.PASS if observation.error_kind == vector.expected_error.kind else TestResultStatus.FAIL
                        reason = None if status == TestResultStatus.PASS else "baseline error did not match"
                    else:
                        matched = compare_output(vector.expected_output, observation.output, output_comparison)
                        status = TestResultStatus.PASS if matched else TestResultStatus.FAIL
                        reason = None if matched else "baseline output did not match"
                    collected.append(TestVectorResult(
                        test_vector_id=vector.test_vector_id,
                        status=status,
                        reason=reason,
                        observed_output=observation.output,
                        observed_error=observation.error_kind,
                    ))
                results = tuple(collected)
            failures.extend(
                PerformanceFailure(
                    code=("baseline-test-not-executed" if item.status == TestResultStatus.NOT_EXECUTED else "baseline-test-failed"),
                    message=f"Test_Vector {item.test_vector_id!r}: {item.reason}",
                )
                for item in results
                if item.status != TestResultStatus.PASS
            )
        return BuildValidationResult(
            variant=variant,
            source_revision=source_revision,
            settings=settings,
            build=build,
            baseline_test_results=results,
            build_output_paths=tuple(output_paths),
            failures=tuple(failures),
        )
