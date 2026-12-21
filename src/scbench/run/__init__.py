"""Run request resolution, planning, pre-start checks, and orchestration."""

from __future__ import annotations

from typing import Any

from scbench.run.models import (
    AssignedSettings,
    CheckFailure,
    CheckResult,
    CheckStatus,
    EligibilitySnapshot,
    EnvironmentRecord,
    ExecutionPlan,
    ExecutionStage,
    InputObjectRef,
    MountPlan,
    MutationReference,
    RefusedRunRecord,
    RunKind,
    RunRecord,
    RunExecutionEvidence,
    RunRecordReference,
    RunRequest,
    RunRequester,
    SettingSource,
    SettingSourceKind,
    WorkerExecutionId,
    WorkerRecord,
)

_ORCHESTRATOR_EXPORTS = {
    "LifecycleState",
    "PipelineContext",
    "PipelineRegistry",
    "RunExecutionInputs",
    "RunOrchestrator",
    "RunOutcome",
}


def __getattr__(name: str) -> Any:
    """Load orchestration symbols lazily to avoid execution/cache import cycles."""

    if name in _ORCHESTRATOR_EXPORTS:
        from scbench.run import orchestrator

        value = getattr(orchestrator, name)
        globals()[name] = value
        return value
    raise AttributeError(name)


__all__ = [
    "AssignedSettings",
    "CheckFailure",
    "CheckResult",
    "CheckStatus",
    "EligibilitySnapshot",
    "EnvironmentRecord",
    "ExecutionPlan",
    "ExecutionStage",
    "InputObjectRef",
    "LifecycleState",
    "MountPlan",
    "MutationReference",
    "PipelineContext",
    "PipelineRegistry",
    "RefusedRunRecord",
    "RunKind",
    "RunRecord",
    "RunExecutionEvidence",
    "RunExecutionInputs",
    "RunOrchestrator",
    "RunOutcome",
    "RunRecordReference",
    "RunRequest",
    "RunRequester",
    "SettingSource",
    "SettingSourceKind",
    "WorkerExecutionId",
    "WorkerRecord",
]
