"""Deterministic post-run Gate graph and time-aware headline eligibility."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from scbench.core import (
    ExclusionFlag,
    ExclusionFlagReason,
    StrictModel,
    UtcInstant,
    canonical_payload_bytes,
)
from scbench.run.models import RunRecord
from scbench.store.client import RecordEnvelope, ResultsStore
from scbench.store.corrections import effective_record


class GateIncomplete(RuntimeError):
    """Signal that a Gate could not determine its result from available evidence."""

    def __init__(
        self,
        reason: str,
        *,
        reason_code: ExclusionFlagReason | None = None,
        evidence: dict[str, Any] | None = None,
    ) -> None:
        self.reason = reason
        self.reason_code = reason_code
        self.evidence = evidence or {}
        super().__init__(reason)


@dataclass(frozen=True, slots=True)
class GateContext:
    run: RunRecord
    task: Any
    store: ResultsStore
    artifact_findings: tuple[dict[str, Any], ...] = ()
    normalization_error: str | None = None
    sign_off_condition: Any | None = None
    frozen_check: Any | None = None
    unequal_training: Any | None = None
    assignment_condition: Any | None = None
    pilot_membership: Any | None = None
    automated_specification_check: Any | None = None


GateFunction = Callable[[GateContext], Iterable[ExclusionFlag]]


@dataclass(frozen=True, slots=True)
class GateDefinition:
    name: str
    criterion: str
    function: GateFunction
    dependencies: tuple[str, ...] = ()
    incomplete_reason_code: ExclusionFlagReason | None = None


class GateEvaluation(StrictModel):
    flags: tuple[ExclusionFlag, ...]
    completed_gates: tuple[str, ...]
    incomplete_gates: tuple[str, ...]


def _flag_key(flag: ExclusionFlag) -> bytes:
    """Deduplicate only identical criterion/evidence findings."""

    return canonical_payload_bytes(
        {
            "reason_code": flag.reason_code,
            "gate": flag.gate,
            "criterion": flag.criterion,
            "evidence": flag.evidence,
            "record_refs": flag.record_refs,
            "artifact_refs": flag.artifact_refs,
        }
    )


def deduplicate_flags(flags: Iterable[ExclusionFlag]) -> tuple[ExclusionFlag, ...]:
    unique: dict[bytes, ExclusionFlag] = {}
    for flag in flags:
        # Pydantic/Enum validation rejects every reason outside the closed set.
        validated = ExclusionFlag.model_validate(flag)
        unique.setdefault(_flag_key(validated), validated)
    return tuple(
        sorted(
            unique.values(),
            key=lambda item: (
                item.reason_code.value,
                item.gate,
                item.criterion,
                _flag_key(item),
            ),
        )
    )


class GateRegistry:
    """Registry with deterministic topological evaluation and fail-closed results."""

    def __init__(self) -> None:
        self._gates: dict[str, GateDefinition] = {}

    def register(
        self,
        name: str,
        criterion: str,
        *,
        dependencies: tuple[str, ...] = (),
        incomplete_reason_code: ExclusionFlagReason | None = None,
    ) -> Callable[[GateFunction], GateFunction]:
        if not name.strip():
            raise ValueError("Gate name cannot be empty")

        def decorator(function: GateFunction) -> GateFunction:
            if name in self._gates:
                raise ValueError(f"Gate {name!r} is already registered")
            self._gates[name] = GateDefinition(
                name=name,
                criterion=criterion,
                function=function,
                dependencies=dependencies,
                incomplete_reason_code=incomplete_reason_code,
            )
            return function

        return decorator

    def _ordered(self) -> tuple[GateDefinition, ...]:
        unknown = {
            dependency
            for gate in self._gates.values()
            for dependency in gate.dependencies
            if dependency not in self._gates
        }
        if unknown:
            raise ValueError(f"unknown Gate dependencies: {sorted(unknown)}")
        ordered: list[GateDefinition] = []
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(name: str) -> None:
            if name in visiting:
                raise ValueError(f"Gate dependency cycle includes {name!r}")
            if name in visited:
                return
            visiting.add(name)
            gate = self._gates[name]
            for dependency in sorted(gate.dependencies):
                visit(dependency)
            visiting.remove(name)
            visited.add(name)
            ordered.append(gate)

        for name in sorted(self._gates):
            visit(name)
        return tuple(ordered)

    @property
    def definitions(self) -> tuple[GateDefinition, ...]:
        """Return immutable definitions in deterministic dependency order."""

        return self._ordered()

    @property
    def names(self) -> tuple[str, ...]:
        """Return the deterministic Base Gate registry for profile projection."""

        return tuple(gate.name for gate in self.definitions)

    def evaluate(self, context: GateContext) -> GateEvaluation:
        flags: list[ExclusionFlag] = []
        completed: list[str] = []
        incomplete: dict[str, str] = {}
        for gate in self._ordered():
            blocked = tuple(name for name in gate.dependencies if name in incomplete)
            if blocked:
                reason = "blocked by incomplete prerequisite Gate(s): " + ", ".join(blocked)
                flags.append(
                    ExclusionFlag(
                        reason_code=ExclusionFlagReason.GATE_INCOMPLETE,
                        gate=gate.name,
                        criterion="Requirement 35.7",
                        evidence={"reason": reason, "failed_prerequisites": blocked},
                    )
                )
                incomplete[gate.name] = reason
                continue
            try:
                flags.extend(gate.function(context))
            except GateIncomplete as error:
                code = error.reason_code or gate.incomplete_reason_code
                if code is None:
                    code = ExclusionFlagReason.GATE_INCOMPLETE
                    criterion = "Requirement 35.7"
                else:
                    criterion = gate.criterion
                flags.append(
                    ExclusionFlag(
                        reason_code=code,
                        gate=gate.name,
                        criterion=criterion,
                        evidence={"reason": error.reason, **error.evidence},
                    )
                )
                incomplete[gate.name] = error.reason
            except Exception as error:
                reason = f"{type(error).__name__}: {error}"
                flags.append(
                    ExclusionFlag(
                        reason_code=ExclusionFlagReason.GATE_INCOMPLETE,
                        gate=gate.name,
                        criterion="Requirement 35.7",
                        evidence={"reason": reason},
                    )
                )
                incomplete[gate.name] = reason
            else:
                completed.append(gate.name)
        return GateEvaluation(
            flags=deduplicate_flags(flags),
            completed_gates=tuple(completed),
            incomplete_gates=tuple(incomplete),
        )


def default_gate_registry() -> GateRegistry:
    from scbench.gates.proof_gates import register_proof_gates
    from scbench.gates.protocol_gates import register_protocol_gates
    from scbench.gates.settings_gates import register_settings_gates
    from scbench.gates.test_gate import register_test_gate

    registry = GateRegistry()
    register_settings_gates(registry)
    register_test_gate(registry)
    register_proof_gates(registry)
    register_protocol_gates(registry)
    return registry


def headline_eligible(
    run: RunRecord | RecordEnvelope[Any] | UUID | str,
    at: UtcInstant | datetime,
    *,
    store: ResultsStore | None = None,
) -> bool:
    """Derive eligibility from effective flags before ``at``, never the snapshot."""

    instant = at if isinstance(at, UtcInstant) else UtcInstant(at)
    if isinstance(run, RunRecord):
        if store is not None:
            matches = tuple(
                envelope
                for envelope in store.records()
                if envelope.record_type.value == "run-record"
                and envelope.decoded_payload().get("execution_id") == str(run.execution_id)
            )
            if len(matches) == 1:
                payload = effective_record(store, matches[0].record_id, before=instant).effective_payload
                effective = RunRecord.model_validate(payload)
                return not effective.exclusion_flags
        return not run.exclusion_flags
    if store is None:
        raise ValueError("a Results_Store is required for an envelope or record identifier")
    record_id = run.record_id if isinstance(run, RecordEnvelope) else run
    payload = effective_record(store, record_id, before=instant).effective_payload
    effective = RunRecord.model_validate(payload)
    return not effective.exclusion_flags
