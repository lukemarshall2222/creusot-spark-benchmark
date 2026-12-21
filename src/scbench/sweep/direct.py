"""Pinned-image Direct Solver Executor shared with later replay features."""

from __future__ import annotations

import hashlib
from enum import StrEnum
from pathlib import Path
from string import Formatter
from uuid import uuid4

from pydantic import Field, model_validator

from scbench.adapters.evidence import DeclaredLimit, ResolvedSolver
from scbench.adapters.protocol import CapabilityReport
from scbench.config.models import SolverIdentity
from scbench.core import Hash, StrictModel
from scbench.execution.engine import ContainerRuntime, RuntimeStageRequest, StageExecutionResult
from scbench.run.models import ExecutionStage, MountPlan


class DirectExecutionError(RuntimeError):
    pass


class DirectExecutionPurpose(StrEnum):
    SOLVER_SWEEP = "solver-sweep"
    CONTROL_REPLAY = "control-replay"
    QUERY_MUTATION = "query-mutation"


class DirectSolverRequest(StrictModel):
    purpose: DirectExecutionPurpose
    input_path: str = Field(min_length=1)
    input_hash: Hash
    solver: ResolvedSolver
    expected_identity: SolverIdentity
    image_manifest_digest: Hash
    driver_name: str = Field(min_length=1)
    driver_bundle_hash: Hash
    command_template: tuple[str, ...] = Field(min_length=1)
    declared_limits: tuple[DeclaredLimit, ...] = Field(min_length=1)
    output_directory: str = Field(min_length=1)
    timeout_ms: int = Field(gt=0)
    platform: str = Field(min_length=1)
    cpuset: frozenset[int] | None = None
    environment: dict[str, str] = Field(default_factory=dict)
    environment_allowlist: frozenset[str] = Field(default_factory=frozenset)

    @model_validator(mode="after")
    def environment_is_allowlisted(self) -> "DirectSolverRequest":
        unknown = set(self.environment) - self.environment_allowlist
        if unknown:
            raise ValueError(f"direct Solver environment names are not allowlisted: {sorted(unknown)}")
        return self


class DirectSolverPlan(StrictModel):
    execution_id: str = Field(min_length=1)
    argv: tuple[str, ...] = Field(min_length=1)
    input_path: str
    input_hash: Hash
    solver_name: str
    image_manifest_digest: Hash
    declared_limits: tuple[DeclaredLimit, ...] = Field(min_length=1)
    output_directory: str


class DirectSolverResult(StrictModel):
    plan: DirectSolverPlan
    process: StageExecutionResult


def _check_identity(request: DirectSolverRequest) -> None:
    actual = request.solver
    expected = request.expected_identity
    differences: list[str] = []
    if actual.name != expected.name:
        differences.append(f"name expected {expected.name!r}, got {actual.name!r}")
    if actual.reported_version != expected.reported_version:
        differences.append(
            f"version expected {expected.reported_version!r}, got {actual.reported_version!r}"
        )
    if actual.executable_hash != expected.executable_hash:
        differences.append("executable hash differs")
    if actual.runtime_closure.closure_hash != expected.runtime_closure_hash:
        differences.append("runtime-closure hash differs")
    if actual.platform_image_manifest_digest != request.image_manifest_digest:
        differences.append("resolved Solver image differs from pinned execution image")
    driver = actual.driver
    if driver.state != "value" or driver.value is None:
        differences.append("resolved Solver driver identity is unavailable")
    else:
        if driver.value.name != request.driver_name:
            differences.append(
                f"driver expected {request.driver_name!r}, got {driver.value.name!r}"
            )
        if driver.value.bundle_hash != request.driver_bundle_hash:
            differences.append("driver bundle hash differs")
    if differences:
        raise DirectExecutionError("checked Solver identity mismatch: " + "; ".join(differences))


def _template_values(request: DirectSolverRequest, container_input: str) -> dict[str, str]:
    values = {
        "input": container_input,
        "solver": request.solver.executable_path,
        "output": "/scbench/output",
        "driver": request.driver_name,
    }
    for index, limit in enumerate(request.declared_limits):
        stem = f"limit_{index}"
        values[f"{stem}_value"] = str(limit.value)
        values[f"{stem}_measure"] = limit.measure.value
        values[f"{stem}_scope"] = limit.scope.value
        values[f"{stem}_unit"] = limit.unit
        if limit.unit == "ms" and limit.measure.value in {"wall-clock", "cpu-time"}:
            values.setdefault("time_limit_ms", str(limit.value))
        if limit.measure.value in {"steps", "resource"}:
            values.setdefault("resource_limit", str(limit.value))
    return values


def _template_fields(template: tuple[str, ...]) -> set[str]:
    formatter = Formatter()
    return {
        field
        for argument in template
        for _literal, field, _format, _conversion in formatter.parse(argument)
        if field
    }


def _validate_limit_placeholders(request: DirectSolverRequest) -> None:
    fields = _template_fields(request.command_template)
    missing_core = {"input", "solver"} - fields
    if missing_core:
        raise DirectExecutionError(
            f"driver command template omits required placeholders: {sorted(missing_core)}"
        )
    for index, limit in enumerate(request.declared_limits):
        accepted = {f"limit_{index}_value"}
        if limit.unit == "ms" and limit.measure.value in {"wall-clock", "cpu-time"}:
            accepted.add("time_limit_ms")
        if limit.measure.value in {"steps", "resource"}:
            accepted.add("resource_limit")
        if fields.isdisjoint(accepted):
            raise DirectExecutionError(
                f"driver command template does not apply declared limit {index} "
                f"({limit.measure.value}/{limit.scope.value})"
            )


def _render_template(template: tuple[str, ...], values: dict[str, str]) -> tuple[str, ...]:
    rendered: list[str] = []
    formatter = Formatter()
    for argument in template:
        fields = [field for _literal, field, _format, _conversion in formatter.parse(argument) if field]
        unknown = sorted(set(fields) - set(values))
        if unknown:
            raise DirectExecutionError(f"driver command template has unknown placeholders: {unknown}")
        rendered.append(argument.format_map(values))
    if not rendered or any(not value for value in rendered):
        raise DirectExecutionError("driver command template produced an empty argument")
    return tuple(rendered)


class DirectSolverExecutor:
    """Execute one exact Solver Input without invoking a shell or Front End."""

    def __init__(self, runtime: ContainerRuntime) -> None:
        self.runtime = runtime

    def plan(
        self,
        request: DirectSolverRequest,
        capabilities: CapabilityReport,
        *,
        execution_id: str | None = None,
    ) -> DirectSolverPlan:
        if (
            request.purpose == DirectExecutionPurpose.SOLVER_SWEEP
            and not capabilities.direct_execution_equivalence
        ):
            raise DirectExecutionError(
                "direct Solver Sweep execution requires a passed direct-execution-equivalence fixture"
            )
        _check_identity(request)
        input_path = Path(request.input_path).resolve(strict=True)
        if not input_path.is_file():
            raise DirectExecutionError("direct Solver Input must be a regular file")
        actual_hash = Hash.from_hex(hashlib.sha256(input_path.read_bytes()).hexdigest())
        if actual_hash != request.input_hash:
            raise DirectExecutionError(
                f"Solver Input hash mismatch: expected {request.input_hash.hex}, got {actual_hash.hex}"
            )
        container_input = f"/scbench/input/{input_path.name}"
        _validate_limit_placeholders(request)
        argv = _render_template(
            request.command_template,
            _template_values(request, container_input),
        )
        return DirectSolverPlan(
            execution_id=execution_id or f"direct-{uuid4()}",
            argv=argv,
            input_path=str(input_path),
            input_hash=actual_hash,
            solver_name=request.solver.name,
            image_manifest_digest=request.image_manifest_digest,
            declared_limits=request.declared_limits,
            output_directory=request.output_directory,
        )

    def execute(
        self,
        request: DirectSolverRequest,
        capabilities: CapabilityReport,
        *,
        execution_id: str | None = None,
    ) -> DirectSolverResult:
        plan = self.plan(request, capabilities, execution_id=execution_id)
        output = Path(plan.output_directory)
        output.mkdir(parents=True, exist_ok=True)
        self.runtime.ensure_image(plan.image_manifest_digest, request.platform)
        stage = ExecutionStage(
            stage_id="direct-solver",
            argv=plan.argv,
            environment=request.environment,
            mounts=(
                MountPlan(
                    source=plan.input_path,
                    target=f"/scbench/input/{Path(plan.input_path).name}",
                    read_only=True,
                ),
                MountPlan(source=str(output), target="/scbench/output", read_only=False),
            ),
        )
        process = self.runtime.run_stage(
            RuntimeStageRequest(
                execution_id=plan.execution_id,
                stage=stage,
                image_manifest_digest=plan.image_manifest_digest,
                platform=request.platform,
                cpuset=request.cpuset,
                network_allowed=False,
                environment_allowlist=request.environment_allowlist,
                timeout_ms=request.timeout_ms,
                working_directory="/work",
            )
        )
        return DirectSolverResult(plan=plan, process=process)
