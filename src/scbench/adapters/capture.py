"""Pinned-container fixture capture and capability evidence.

A capability is enabled only when its declared scenario executed successfully
and produced a matching, affirmative probe result. Golden bundle hashes exclude
wall-clock metadata and include every redacted byte, making repeated captures
of the same pinned image deterministic.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Literal, Protocol, Self

from pydantic import Field, model_validator

from scbench.adapters.protocol import (
    Capability,
    CapabilityReport,
    ControlledStrategyModeKind,
)
from scbench.core import Hash, StrictModel, Tool, canonical_payload_bytes, content_hash

FIXTURE_SUITE_SCHEMA = "adapter-fixture-suite-v1"
GOLDEN_BUNDLE_SCHEMA = "adapter-golden-bundle-v1"
_REDACTED = b"[REDACTED]"
_SENSITIVE_ENVIRONMENT = re.compile(
    r"(?:TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|PRIVATE_KEY|LICENSE)", re.IGNORECASE
)


class FixtureCaptureError(RuntimeError):
    """One or more scenarios did not produce trustworthy fixture evidence."""


class CapabilityProbeKind(StrEnum):
    CONTROLLED_STRATEGY_MODE = "controlled-strategy-mode"
    EFFECTIVE_LIMITS = "effective-limits"
    STAGE_SEPARATION = "stage-separation"
    TOOL_NATIVE_SWEEP = "tool-native-sweep"
    DIRECT_EXECUTION_EQUIVALENCE = "direct-execution-equivalence"
    SOLVER_RUNTIME_CLOSURE = "solver-runtime-closure"
    TOOL_REPORTED_JUSTIFICATIONS = "tool-reported-justifications"
    SPARK_PARSEABILITY = "spark-parseability"
    NAME_RESOLVED_EXTRACTION = "name-resolved-extraction"
    TRACER_SUPPORT = "tracer-support"
    TRACER_OVERHEAD = "tracer-overhead"


class FixtureScenario(StrictModel):
    scenario_id: str = Field(pattern=r"^[a-z0-9][a-z0-9_.-]*$")
    argv: tuple[str, ...] = Field(min_length=1)
    environment: dict[str, str] = Field(default_factory=dict)
    timeout_ms: int = Field(gt=0)
    expected_exit_statuses: frozenset[int] = Field(default_factory=lambda: frozenset({0}))
    expected_artifacts: tuple[str, ...] = ()

    @model_validator(mode="after")
    def safe_paths(self) -> Self:
        for value in self.expected_artifacts:
            path = PurePosixPath(value)
            if path.is_absolute() or ".." in path.parts or value in ("", "."):
                raise ValueError(f"unsafe fixture artifact path {value!r}")
        return self


class CapabilityProbe(StrictModel):
    probe_id: str = Field(pattern=r"^[a-z0-9][a-z0-9_.-]*$")
    kind: CapabilityProbeKind
    scenario_id: str
    result_artifact: str
    controlled_mode: ControlledStrategyModeKind | None = None
    solver: str | None = None
    maximum_overhead_ns: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def kind_fields(self) -> Self:
        if (self.kind == CapabilityProbeKind.CONTROLLED_STRATEGY_MODE) != (
            self.controlled_mode is not None
        ):
            raise ValueError("controlled strategy probes require exactly one controlled_mode")
        if (self.kind == CapabilityProbeKind.SOLVER_RUNTIME_CLOSURE) != (
            self.solver is not None
        ):
            raise ValueError("runtime-closure probes require exactly one Solver name")
        if (self.kind == CapabilityProbeKind.TRACER_OVERHEAD) != (
            self.maximum_overhead_ns is not None
        ):
            raise ValueError("tracer-overhead probes require exactly one maximum overhead")
        path = PurePosixPath(self.result_artifact)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError("probe result artifact must be a run-relative path")
        return self


class FixtureSuite(StrictModel):
    schema_version: Literal[FIXTURE_SUITE_SCHEMA] = FIXTURE_SUITE_SCHEMA
    suite_version: str = Field(min_length=1)
    tool: Tool
    tool_version: str = Field(min_length=1)
    adapter_version: str = Field(min_length=1)
    image_reference: str = Field(min_length=1)
    image_manifest_digest: Hash
    shared_solvers: tuple[str, ...] = Field(min_length=1)
    scenarios: tuple[FixtureScenario, ...] = Field(min_length=1)
    capability_probes: tuple[CapabilityProbe, ...] = Field(min_length=1)
    explicit_redactions: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_references(self) -> Self:
        expected_suffix = f"@sha256:{self.image_manifest_digest.hex}"
        if not self.image_reference.endswith(expected_suffix):
            raise ValueError("fixture image reference must end with its platform manifest digest")
        scenario_ids = [scenario.scenario_id for scenario in self.scenarios]
        if len(scenario_ids) != len(set(scenario_ids)):
            raise ValueError("fixture scenario IDs must be unique")
        probe_ids = [probe.probe_id for probe in self.capability_probes]
        if len(probe_ids) != len(set(probe_ids)):
            raise ValueError("capability probe IDs must be unique")
        unknown = {probe.scenario_id for probe in self.capability_probes} - set(scenario_ids)
        if unknown:
            raise ValueError(f"capability probes reference unknown scenarios: {sorted(unknown)}")
        runtime_solvers = {
            probe.solver
            for probe in self.capability_probes
            if probe.kind == CapabilityProbeKind.SOLVER_RUNTIME_CLOSURE
        }
        missing = set(self.shared_solvers) - runtime_solvers
        extra = runtime_solvers - set(self.shared_solvers)
        if missing or extra:
            raise ValueError(
                "runtime-closure probes must cover every shared Solver exactly by name; "
                f"missing={sorted(missing)}, extra={sorted(extra)}"
            )
        if not any(name.casefold() == "colibri" for name in self.shared_solvers):
            raise ValueError("the shared Solver fixture suite must include Colibri")
        if self.tool == Tool.GNATPROVE and not any(
            probe.kind == CapabilityProbeKind.SPARK_PARSEABILITY
            for probe in self.capability_probes
        ):
            raise ValueError("GNATprove fixture suites require a .spark parseability probe")
        return self


class FixtureExecution(StrictModel):
    exit_status: int | None = None
    timed_out: bool = False
    stdout: bytes = b""
    stderr: bytes = b""


class FixtureRunner(Protocol):
    def run(
        self,
        image_reference: str,
        scenario: FixtureScenario,
        output_directory: Path,
    ) -> FixtureExecution: ...


class PodmanFixtureRunner:
    """Run one embedded fixture with no network and one writable output mount."""

    def __init__(self, executable: str = "podman") -> None:
        self.executable = executable

    def run(
        self,
        image_reference: str,
        scenario: FixtureScenario,
        output_directory: Path,
    ) -> FixtureExecution:
        argv = [
            self.executable,
            "run",
            "--rm",
            "--network=none",
            "--read-only",
            "--tmpfs=/tmp:rw,noexec,nosuid,nodev",
            "--mount",
            f"type=bind,src={output_directory},target=/scbench-output,rw",
            "--env",
            "SCBENCH_FIXTURE_OUTPUT=/scbench-output",
        ]
        for name, value in sorted(scenario.environment.items()):
            argv.extend(("--env", f"{name}={value}"))
        argv.append(image_reference)
        argv.extend(scenario.argv)
        try:
            completed = subprocess.run(
                argv,
                check=False,
                capture_output=True,
                timeout=scenario.timeout_ms / 1000,
            )
        except subprocess.TimeoutExpired as error:
            return FixtureExecution(
                timed_out=True,
                stdout=error.stdout or b"",
                stderr=error.stderr or b"",
            )
        return FixtureExecution(
            exit_status=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
        )


class CapturedArtifact(StrictModel):
    path: str
    content_hash: Hash
    byte_size: int = Field(ge=0)


class CapturedScenario(StrictModel):
    scenario_id: str
    exit_status: int | None
    timed_out: bool
    stdout_hash: Hash
    stderr_hash: Hash
    artifacts: tuple[CapturedArtifact, ...]


class ProbeOutcome(StrictModel):
    probe_id: str
    kind: CapabilityProbeKind
    passed: bool
    evidence_hash: Hash
    details: dict[str, str | int | bool]
    reason: str | None = None


class GoldenBundle(StrictModel):
    schema_version: Literal[GOLDEN_BUNDLE_SCHEMA] = GOLDEN_BUNDLE_SCHEMA
    suite_version: str
    tool: Tool
    tool_version: str
    adapter_version: str
    image_manifest_digest: Hash
    scenario_spec_hash: Hash
    scenarios: tuple[CapturedScenario, ...]
    probe_outcomes: tuple[ProbeOutcome, ...]
    capability_report: CapabilityReport
    fixture_suite_hash: Hash


class _ScenarioBytes:
    def __init__(self, captured: CapturedScenario, stdout: bytes, stderr: bytes, artifacts: dict[str, bytes]):
        self.captured = captured
        self.stdout = stdout
        self.stderr = stderr
        self.artifacts = artifacts


def _hash_bytes(payload: bytes) -> Hash:
    return Hash.from_hex(hashlib.sha256(payload).hexdigest())


def _redaction_values(suite: FixtureSuite) -> tuple[bytes, ...]:
    values = {value.encode() for value in suite.explicit_redactions if value}
    for scenario in suite.scenarios:
        for name, value in scenario.environment.items():
            if value and _SENSITIVE_ENVIRONMENT.search(name):
                values.add(value.encode())
    return tuple(sorted(values, key=lambda value: (-len(value), value)))


def _redact(payload: bytes, values: Sequence[bytes]) -> bytes:
    result = payload
    for value in values:
        result = result.replace(value, _REDACTED)
    return result


def _safe_artifact(root: Path, relative: str) -> Path:
    path = (root / relative).resolve(strict=False)
    try:
        path.relative_to(root.resolve())
    except ValueError as error:
        raise FixtureCaptureError(f"fixture artifact {relative!r} escapes its output directory") from error
    return path


def _parse_probe(
    probe: CapabilityProbe,
    scenario: _ScenarioBytes,
) -> ProbeOutcome:
    payload = scenario.artifacts.get(probe.result_artifact)
    if payload is None:
        return ProbeOutcome(
            probe_id=probe.probe_id,
            kind=probe.kind,
            passed=False,
            evidence_hash=_hash_bytes(b"missing"),
            details={},
            reason=f"probe result artifact {probe.result_artifact!r} is missing",
        )
    evidence_hash = _hash_bytes(payload)
    try:
        decoded = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        return ProbeOutcome(
            probe_id=probe.probe_id,
            kind=probe.kind,
            passed=False,
            evidence_hash=evidence_hash,
            details={},
            reason=f"probe result is not valid JSON: {error}",
        )
    if not isinstance(decoded, dict) or decoded.get("probe_id") != probe.probe_id:
        return ProbeOutcome(
            probe_id=probe.probe_id,
            kind=probe.kind,
            passed=False,
            evidence_hash=evidence_hash,
            details={},
            reason="probe result does not identify the declared probe",
        )
    details = decoded.get("details", {})
    if not isinstance(details, dict) or any(
        not isinstance(value, (str, int, bool)) for value in details.values()
    ):
        return ProbeOutcome(
            probe_id=probe.probe_id,
            kind=probe.kind,
            passed=False,
            evidence_hash=evidence_hash,
            details={},
            reason="probe details must contain scalar evidence values",
        )
    passed = decoded.get("passed") is True
    reason = decoded.get("reason")
    if reason is not None and not isinstance(reason, str):
        reason = "probe returned a non-text reason"
        passed = False
    if probe.kind == CapabilityProbeKind.CONTROLLED_STRATEGY_MODE:
        passed = passed and details.get("mode") == probe.controlled_mode.value
    elif probe.kind == CapabilityProbeKind.SOLVER_RUNTIME_CLOSURE:
        passed = (
            passed
            and details.get("solver") == probe.solver
            and details.get("launch_form") in {"native", "script", "runtime-hosted"}
            and isinstance(details.get("executable_hash"), str)
            and re.fullmatch(r"[0-9a-f]{64}", str(details["executable_hash"])) is not None
            and isinstance(details.get("closure_hash"), str)
            and re.fullmatch(r"[0-9a-f]{64}", str(details["closure_hash"])) is not None
        )
    elif probe.kind == CapabilityProbeKind.TRACER_OVERHEAD:
        overhead = details.get("overhead_ns")
        resolution = details.get("resolution_ns")
        passed = (
            passed
            and isinstance(overhead, int)
            and overhead <= probe.maximum_overhead_ns
            and isinstance(resolution, int)
            and resolution >= 0
            and details.get("source") == "system-measured"
            and details.get("clock_type") == "wall-clock"
        )
    return ProbeOutcome(
        probe_id=probe.probe_id,
        kind=probe.kind,
        passed=passed,
        evidence_hash=evidence_hash,
        details=details,
        reason=None if passed else (reason or "probe did not affirm the declared capability"),
    )


def _capability_report(
    suite: FixtureSuite, outcomes: Sequence[ProbeOutcome]
) -> CapabilityReport:
    passed = [outcome for outcome in outcomes if outcome.passed]
    kinds = {outcome.kind for outcome in passed}
    by_id = {probe.probe_id: probe for probe in suite.capability_probes}
    modes = frozenset(
        probe.controlled_mode
        for outcome in passed
        if (probe := by_id[outcome.probe_id]).controlled_mode is not None
    )
    launch_forms = {
        str(outcome.details["solver"]): str(outcome.details["launch_form"])
        for outcome in passed
        if outcome.kind == CapabilityProbeKind.SOLVER_RUNTIME_CLOSURE
    }
    runtime_identities = {
        str(outcome.details["solver"]): {
            "executable_hash": Hash.from_hex(str(outcome.details["executable_hash"])),
            "closure_hash": Hash.from_hex(str(outcome.details["closure_hash"])),
            "launch_form": str(outcome.details["launch_form"]),
        }
        for outcome in passed
        if outcome.kind == CapabilityProbeKind.SOLVER_RUNTIME_CLOSURE
    }
    runtime_complete = (
        set(launch_forms) == set(suite.shared_solvers)
        and set(runtime_identities) == set(suite.shared_solvers)
    )
    overhead_outcomes = [
        outcome
        for outcome in passed
        if outcome.kind == CapabilityProbeKind.TRACER_OVERHEAD
    ]
    overhead_values = [int(outcome.details["overhead_ns"]) for outcome in overhead_outcomes]
    mapping = {
        Capability.CONTROLLED_STRATEGY: CapabilityProbeKind.CONTROLLED_STRATEGY_MODE,
        Capability.EFFECTIVE_LIMITS: CapabilityProbeKind.EFFECTIVE_LIMITS,
        Capability.STAGE_SEPARATION: CapabilityProbeKind.STAGE_SEPARATION,
        Capability.TOOL_NATIVE_SWEEP: CapabilityProbeKind.TOOL_NATIVE_SWEEP,
        Capability.DIRECT_EXECUTION_EQUIVALENCE: CapabilityProbeKind.DIRECT_EXECUTION_EQUIVALENCE,
        Capability.RUNTIME_CLOSURE: CapabilityProbeKind.SOLVER_RUNTIME_CLOSURE,
        Capability.NAME_RESOLVED_SPECIFICATION: CapabilityProbeKind.NAME_RESOLVED_EXTRACTION,
        Capability.TOOL_REPORTED_JUSTIFICATIONS: CapabilityProbeKind.TOOL_REPORTED_JUSTIFICATIONS,
        Capability.SPARK_PARSEABILITY: CapabilityProbeKind.SPARK_PARSEABILITY,
        Capability.TRACER_SUPPORT: CapabilityProbeKind.TRACER_SUPPORT,
        Capability.TRACER_OVERHEAD: CapabilityProbeKind.TRACER_OVERHEAD,
    }
    fixture_evidence: dict[Capability, Hash] = {}
    for capability, kind in mapping.items():
        matching = [outcome.evidence_hash for outcome in passed if outcome.kind == kind]
        if len(matching) == 1:
            fixture_evidence[capability] = matching[0]
        elif matching:
            fixture_evidence[capability] = Hash.from_hex(
                content_hash(
                    "adapter-capability-evidence-v1",
                    canonical_payload_bytes(
                        [value.model_dump(mode="json") for value in matching]
                    ),
                )
            )
    limitations = tuple(
        f"{outcome.probe_id}: {outcome.reason}"
        for outcome in outcomes
        if not outcome.passed
    )
    return CapabilityReport(
        controlled_strategy_modes=modes,
        effective_limits=CapabilityProbeKind.EFFECTIVE_LIMITS in kinds,
        stage_separation=CapabilityProbeKind.STAGE_SEPARATION in kinds,
        tool_native_sweep=CapabilityProbeKind.TOOL_NATIVE_SWEEP in kinds,
        direct_execution_equivalence=CapabilityProbeKind.DIRECT_EXECUTION_EQUIVALENCE in kinds,
        runtime_closure=runtime_complete,
        name_resolved_specification_extraction=CapabilityProbeKind.NAME_RESOLVED_EXTRACTION in kinds,
        tool_reported_justifications=CapabilityProbeKind.TOOL_REPORTED_JUSTIFICATIONS in kinds,
        spark_parseability=(
            CapabilityProbeKind.SPARK_PARSEABILITY in kinds
            if suite.tool == Tool.GNATPROVE
            else None
        ),
        tracer_support=CapabilityProbeKind.TRACER_SUPPORT in kinds,
        tracer_overhead=bool(overhead_values),
        solver_launch_forms=launch_forms,
        solver_runtime_identities=runtime_identities,
        tracer_overhead_ns=max(overhead_values) if overhead_values else None,
        tracer_overhead_resolution_ns=(
            max(int(outcome.details["resolution_ns"]) for outcome in overhead_outcomes)
            if overhead_outcomes
            else None
        ),
        tracer_overhead_source="system-measured" if overhead_outcomes else None,
        tracer_overhead_clock_type="wall-clock" if overhead_outcomes else None,
        fixture_evidence=fixture_evidence,
        limitations=limitations,
    )


def capture_fixture_suite(
    suite: FixtureSuite,
    runner: FixtureRunner,
    destination: str | Path,
) -> GoldenBundle:
    """Execute every scenario, then atomically publish one immutable golden bundle."""

    destination = Path(destination)
    if destination.exists():
        raise FixtureCaptureError(f"golden bundle destination already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    redactions = _redaction_values(suite)
    scenario_bytes: dict[str, _ScenarioBytes] = {}
    failures: list[str] = []
    with tempfile.TemporaryDirectory(
        prefix=".scbench-fixtures-", dir=destination.parent
    ) as temporary:
        temporary_root = Path(temporary)
        for scenario in suite.scenarios:
            output = temporary_root / scenario.scenario_id
            output.mkdir()
            execution = runner.run(suite.image_reference, scenario, output)
            artifacts: dict[str, bytes] = {}
            missing: list[str] = []
            for relative in scenario.expected_artifacts:
                path = _safe_artifact(output, relative)
                if not path.is_file():
                    missing.append(relative)
                    continue
                artifacts[relative] = _redact(path.read_bytes(), redactions)
            stdout = _redact(execution.stdout, redactions)
            stderr = _redact(execution.stderr, redactions)
            captured = CapturedScenario(
                scenario_id=scenario.scenario_id,
                exit_status=execution.exit_status,
                timed_out=execution.timed_out,
                stdout_hash=_hash_bytes(stdout),
                stderr_hash=_hash_bytes(stderr),
                artifacts=tuple(
                    CapturedArtifact(
                        path=path,
                        content_hash=_hash_bytes(payload),
                        byte_size=len(payload),
                    )
                    for path, payload in sorted(artifacts.items())
                ),
            )
            scenario_bytes[scenario.scenario_id] = _ScenarioBytes(
                captured, stdout, stderr, artifacts
            )
            if execution.timed_out:
                failures.append(f"{scenario.scenario_id}: timed out after {scenario.timeout_ms} ms")
            elif execution.exit_status not in scenario.expected_exit_statuses:
                failures.append(
                    f"{scenario.scenario_id}: exit status {execution.exit_status} not in "
                    f"{sorted(scenario.expected_exit_statuses)}"
                )
            for relative in missing:
                failures.append(f"{scenario.scenario_id}: missing artifact {relative!r}")
        if failures:
            raise FixtureCaptureError("fixture scenarios failed:\n- " + "\n- ".join(failures))

        outcomes = tuple(
            _parse_probe(probe, scenario_bytes[probe.scenario_id])
            for probe in suite.capability_probes
        )
        report = _capability_report(suite, outcomes)
        scenario_spec_hash = Hash.from_hex(
            content_hash(
                "adapter-fixture-scenario-spec-v1",
                canonical_payload_bytes(suite.model_dump(mode="json")),
            )
        )
        captured_scenarios = tuple(
            scenario_bytes[scenario.scenario_id].captured for scenario in suite.scenarios
        )
        hash_payload = {
            "scenario_spec_hash": scenario_spec_hash.model_dump(mode="json"),
            "scenarios": [value.model_dump(mode="json") for value in captured_scenarios],
            "probe_outcomes": [value.model_dump(mode="json") for value in outcomes],
            "capability_report": report.model_dump(mode="json"),
        }
        fixture_hash = Hash.from_hex(
            content_hash(
                "adapter-fixture-suite-v1",
                canonical_payload_bytes(hash_payload),
            )
        )
        bundle = GoldenBundle(
            suite_version=suite.suite_version,
            tool=suite.tool,
            tool_version=suite.tool_version,
            adapter_version=suite.adapter_version,
            image_manifest_digest=suite.image_manifest_digest,
            scenario_spec_hash=scenario_spec_hash,
            scenarios=captured_scenarios,
            probe_outcomes=outcomes,
            capability_report=report,
            fixture_suite_hash=fixture_hash,
        )

        staging = temporary_root / "bundle"
        staging.mkdir()
        for scenario in suite.scenarios:
            captured_bytes = scenario_bytes[scenario.scenario_id]
            scenario_root = staging / "scenarios" / scenario.scenario_id
            scenario_root.mkdir(parents=True)
            (scenario_root / "stdout.bin").write_bytes(captured_bytes.stdout)
            (scenario_root / "stderr.bin").write_bytes(captured_bytes.stderr)
            for relative, payload in captured_bytes.artifacts.items():
                target = scenario_root / "artifacts" / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(payload)
        (staging / "bundle.json").write_bytes(
            canonical_payload_bytes(bundle.model_dump(mode="json")) + b"\n"
        )
        os.replace(staging, destination)
    return bundle
