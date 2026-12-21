"""Dependency-aware pre-start check engine with one-record refusal semantics."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from scbench.adapters.protocol import SolutionInspection, ToolAdapter
from scbench.config.models import ExperimentConfiguration
from scbench.core import Hash, UtcInstant
from scbench.corpus.models import ConfigurationVersionReference, TaskVersion
from scbench.run.models import (
    AssignedSettings,
    CheckFailure,
    CheckResult,
    CheckStatus,
    RefusedRunRecord,
    RunRecord,
    RunRequest,
)
from scbench.store.client import RecordEnvelope, RecordType, ResultsStore

CheckEvaluator = Callable[["PreStartContext"], Sequence[CheckFailure]]
Clock = Callable[[], datetime]


def _utc_now_ms() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(microsecond=(now.microsecond // 1_000) * 1_000)


@dataclass(slots=True)
class PreStartContext:
    request: RunRequest
    configuration: ExperimentConfiguration
    configuration_hash: Hash
    results_store: ResultsStore
    task_registry: Any | None = None
    participant_ids: frozenset[str] = frozenset()
    adapter_registry: Any | None = None
    adapter: ToolAdapter | None = None
    solution_inspection: SolutionInspection | None = None
    commit_candidates: tuple[str, ...] | None = None
    assigned_settings: AssignedSettings | None = None
    corrected_original_run: RunRecord | AssignedSettings | None = None
    base_run: RunRecord | AssignedSettings | None = None
    base_condition: Any | None = None
    expected_git_identity: Any | None = None
    git_commit_metadata: Any | None = None
    repository_path: Any | None = None
    pilot_run: bool = False
    controller_host: Any | None = None
    resolved_task: TaskVersion | None = None
    state: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CheckDefinition:
    name: str
    dependencies: tuple[str, ...]
    evaluator: CheckEvaluator


class CheckRegistry:
    def __init__(self) -> None:
        self._checks: dict[str, CheckDefinition] = {}

    def check(
        self, name: str, *, depends_on: Iterable[str] = ()
    ) -> Callable[[CheckEvaluator], CheckEvaluator]:
        def decorate(evaluator: CheckEvaluator) -> CheckEvaluator:
            if name in self._checks:
                raise ValueError(f"pre-start check {name!r} is already registered")
            self._checks[name] = CheckDefinition(name, tuple(depends_on), evaluator)
            return evaluator

        return decorate

    def definition(self, name: str) -> CheckDefinition:
        try:
            return self._checks[name]
        except KeyError as error:
            raise ValueError(f"unknown pre-start check {name!r}") from error

    def names(self) -> tuple[str, ...]:
        return tuple(self._checks)

    def ordered_reachable(self, selected: Iterable[str] | None = None) -> tuple[CheckDefinition, ...]:
        roots = tuple(selected) if selected is not None else self.names()
        ordered: list[CheckDefinition] = []
        state: dict[str, str] = {}

        def visit(name: str) -> None:
            marker = state.get(name)
            if marker == "done":
                return
            if marker == "visiting":
                raise ValueError(f"cycle in pre-start check dependencies at {name!r}")
            state[name] = "visiting"
            definition = self.definition(name)
            for dependency in definition.dependencies:
                visit(dependency)
            state[name] = "done"
            ordered.append(definition)

        for root in roots:
            visit(root)
        return tuple(ordered)


def _instant(clock: Clock) -> UtcInstant:
    return UtcInstant(clock())


class PreStartOutcome:
    def __init__(
        self,
        *,
        passed: bool,
        results: tuple[CheckResult, ...],
        refused_record: RefusedRunRecord | None = None,
        refused_envelope: RecordEnvelope[Any] | None = None,
        process_result: Any | None = None,
    ) -> None:
        self.passed = passed
        self.results = results
        self.refused_record = refused_record
        self.refused_envelope = refused_envelope
        self.process_result = process_result


class PreStartEngine:
    def __init__(self, registry: CheckRegistry, *, clock: Clock = _utc_now_ms) -> None:
        self.registry = registry
        self.clock = clock

    def evaluate(
        self,
        context: PreStartContext,
        *,
        required_checks: Iterable[str] | None = None,
        process_starter: Callable[[PreStartContext], Any] | None = None,
    ) -> PreStartOutcome:
        definitions = self.registry.ordered_reachable(required_checks)
        results: dict[str, CheckResult] = {}
        for definition in definitions:
            blocked_by = tuple(
                dependency
                for dependency in definition.dependencies
                if results[dependency].status != CheckStatus.PASSED
            )
            started = _instant(self.clock)
            if blocked_by:
                ended = _instant(self.clock)
                results[definition.name] = CheckResult(
                    check_name=definition.name,
                    status=CheckStatus.NOT_EVALUATED,
                    reasons=(
                        CheckFailure(
                            code="failed-prerequisite",
                            message=(
                                "Check was not evaluated because prerequisite(s) failed: "
                                + ", ".join(blocked_by)
                            ),
                        ),
                    ),
                    failed_prerequisites=blocked_by,
                    started_at=started,
                    ended_at=ended,
                )
                continue
            try:
                failures = tuple(definition.evaluator(context))
            except Exception as error:  # a check defect must refuse, never launch
                failures = (
                    CheckFailure(
                        code="check-execution-error",
                        message=f"Pre-start check raised {type(error).__name__}: {error}",
                    ),
                )
            ended = _instant(self.clock)
            results[definition.name] = CheckResult(
                check_name=definition.name,
                status=CheckStatus.FAILED if failures else CheckStatus.PASSED,
                reasons=failures,
                started_at=started,
                ended_at=ended,
            )

        ordered_results = tuple(results[item.name] for item in definitions)
        failed = tuple(result for result in ordered_results if result.status == CheckStatus.FAILED)
        blocked = tuple(
            result for result in ordered_results if result.status == CheckStatus.NOT_EVALUATED
        )
        if failed:
            existing = self._existing_refusal(context)
            if existing is not None:
                return PreStartOutcome(
                    passed=False,
                    results=ordered_results,
                    refused_record=RefusedRunRecord.model_validate(existing.decoded_payload()),
                    refused_envelope=existing,
                )
            record = RefusedRunRecord(
                request=context.request,
                refused_at=_instant(self.clock),
                configuration=ConfigurationVersionReference(
                    version=context.configuration.configuration_version,
                    content_hash=context.configuration_hash,
                ),
                failed_checks=failed,
                blocked_checks=blocked,
                valid_experimental_condition=context.request.valid_condition(),
            )
            envelope = context.results_store.append(
                RecordType.REFUSED_RUN,
                "refused-run-record-v1",
                record,
                idempotency_key=f"run-request:{context.request.request_id}",
            )
            return PreStartOutcome(
                passed=False,
                results=ordered_results,
                refused_record=record,
                refused_envelope=envelope,
            )
        process_result = process_starter(context) if process_starter is not None else None
        return PreStartOutcome(
            passed=True,
            results=ordered_results,
            process_result=process_result,
        )

    @staticmethod
    def _existing_refusal(context: PreStartContext) -> RecordEnvelope[Any] | None:
        request_id = str(context.request.request_id)
        for envelope in context.results_store.records(RecordType.REFUSED_RUN):
            payload = envelope.decoded_payload()
            if str(payload.get("request", {}).get("request_id")) == request_id:
                return envelope
        return None


def registered_default_checks() -> CheckRegistry:
    """Build a fresh registry containing all Task 8 checks."""

    registry = CheckRegistry()
    from scbench.run.checks.build_policy import register_build_policy_checks
    from scbench.run.checks.conditions import register_condition_checks
    from scbench.run.checks.request import register_request_checks
    from scbench.run.checks.source_analysis import register_source_analysis_check
    from scbench.execution.cache import register_cache_isolation_check
    from scbench.execution.observe import register_observation_check
    from scbench.execution.probes import register_environment_check
    from scbench.repo.identity import register_identity_checks
    from scbench.solvers.identity import register_solver_identity_check
    from scbench.strategy.modes import register_controlled_strategy_check
    from scbench.worker.local_preflight import register_local_worker_preflight_check

    register_request_checks(registry)
    register_source_analysis_check(registry)
    register_condition_checks(registry)
    register_build_policy_checks(registry)
    register_identity_checks(registry)
    register_environment_check(registry)
    register_observation_check(registry)
    register_cache_isolation_check(registry)
    register_solver_identity_check(registry)
    register_controlled_strategy_check(registry)
    register_local_worker_preflight_check(registry)
    return registry
