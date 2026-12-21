"""Proof-cache isolation, proof-state preservation, and reuse classification."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import Field

from scbench.config.models import ProofCacheLocation, ProofCertificateMode
from scbench.core import ProofCacheState, StrictModel, Unavailable
from scbench.run.models import CheckFailure, RunKind


class ProofStateClass(StrEnum):
    CACHE = "cache"
    CERTIFICATE = "certificate"
    SESSION = "session"
    MANIFEST = "manifest"
    INTERACTIVE_PROOF = "interactive-proof"
    SOURCE = "source"


class GoalCacheOrigin(StrEnum):
    REUSED = "reused"
    COMPUTED = "computed"
    UNDETERMINED = "undetermined"


class LocationInspection(StrictModel):
    location_id: str = Field(min_length=1)
    path: str = Field(min_length=1)
    proof_state_class: ProofStateClass
    inspected: bool
    had_content: Unavailable[bool]
    shadowable: bool
    belongs_to_solution: bool
    reason: str | None = None


class CacheMountAction(StrictModel):
    location_id: str
    path: str
    action: str
    read_only: bool


class ColdProofPlan(StrictModel):
    required: bool
    empty_home: bool
    empty_xdg: bool
    network_cache_allowed: bool
    mount_actions: tuple[CacheMountAction, ...]
    extra_argv: tuple[str, ...]
    proof_certificate_mode: ProofCertificateMode


class GoalCacheEvidence(StrictModel):
    root_goal_id: str
    origin: GoalCacheOrigin
    source: str


class ProofCacheAssessment(StrictModel):
    state: ProofCacheState
    locations: tuple[LocationInspection, ...]
    goals: tuple[GoalCacheEvidence, ...]


_COLD_KINDS = {
    RunKind.COLD_RUN,
    RunKind.SOLVER_SWEEP,
    RunKind.MUTATION,
    RunKind.CONTROL_REPLAY,
    RunKind.REPRODUCTION,
    RunKind.POST_CHANGE_VERIFICATION,
}


def classify_location(location: ProofCacheLocation | Any) -> ProofStateClass:
    value = getattr(location, "proof_state_class", getattr(location, "kind", None))
    mapping = {
        "external-cache": ProofStateClass.CACHE,
        "proof-cache": ProofStateClass.CACHE,
        "cache": ProofStateClass.CACHE,
        "solution-certificate": ProofStateClass.CERTIFICATE,
        "proof-certificate": ProofStateClass.CERTIFICATE,
        "certificate": ProofStateClass.CERTIFICATE,
        "solution-session": ProofStateClass.SESSION,
        "session": ProofStateClass.SESSION,
        "manifest": ProofStateClass.MANIFEST,
        "interactive-proof": ProofStateClass.INTERACTIVE_PROOF,
        "source": ProofStateClass.SOURCE,
    }
    try:
        return mapping[str(value)]
    except KeyError as error:
        raise ValueError(f"unknown proof-state location class {value!r}") from error


def inspect_locations(
    locations: tuple[ProofCacheLocation | Any, ...] | list[ProofCacheLocation | Any],
    *,
    source_root: str | Path,
) -> tuple[LocationInspection, ...]:
    source = Path(source_root).resolve()
    inspections: list[LocationInspection] = []
    for location in locations:
        location_id = str(getattr(location, "id", getattr(location, "location_id", "")))
        raw_path = str(getattr(location, "path", getattr(location, "path_template", "")))
        state_class = classify_location(location)
        path = Path(raw_path)
        belongs = not path.is_absolute()
        candidate = source / path if belongs else path
        try:
            if belongs:
                resolved = candidate.resolve(strict=False)
                resolved.relative_to(source)
            exists = candidate.exists()
            if exists and candidate.is_dir():
                has_content = any(candidate.iterdir())
            elif exists:
                has_content = candidate.stat().st_size > 0
            else:
                has_content = False
            inspected = True
            content = Unavailable.with_value(has_content)
            reason = None
        except (OSError, ValueError) as error:
            inspected = False
            content = Unavailable.unavailable("proof-state-inspection-failed", str(error))
            reason = str(error)
        # External cache roots are shadowable. Committed cache paths are only
        # shadowable when a mount can cover the path without editing tracked data.
        shadowable = state_class != ProofStateClass.CACHE or candidate != source
        inspections.append(LocationInspection(
            location_id=location_id,
            path=raw_path,
            proof_state_class=state_class,
            inspected=inspected,
            had_content=content,
            shadowable=shadowable,
            belongs_to_solution=belongs,
            reason=reason,
        ))
    return tuple(inspections)


def build_cold_plan(
    run_kind: RunKind,
    inspections: tuple[LocationInspection, ...],
    *,
    tool_name: str,
    proof_certificate_mode: ProofCertificateMode,
) -> ColdProofPlan:
    required = run_kind in _COLD_KINDS
    actions: list[CacheMountAction] = []
    options: list[str] = []
    for item in inspections:
        if item.proof_state_class == ProofStateClass.CACHE:
            actions.append(CacheMountAction(
                location_id=item.location_id,
                path=item.path,
                action="shadow-with-empty-isolated-directory" if required else "isolated-writable-cache",
                read_only=False,
            ))
        else:
            actions.append(CacheMountAction(
                location_id=item.location_id,
                path=item.path,
                action="preserve-committed-proof-state",
                read_only=True,
            ))
    if required and tool_name.lower() == "creusot":
        options.append("--no-cache")
        actions.append(CacheMountAction(
            location_id="why3find-local-cache",
            path=".why3find",
            action="shadow-with-empty-isolated-directory",
            read_only=False,
        ))
    return ColdProofPlan(
        required=required,
        empty_home=required,
        empty_xdg=required,
        network_cache_allowed=False,
        mount_actions=tuple(actions),
        extra_argv=tuple(options),
        proof_certificate_mode=proof_certificate_mode,
    )


def cold_isolation_failures(
    run_kind: RunKind,
    inspections: tuple[LocationInspection, ...],
) -> tuple[CheckFailure, ...]:
    if run_kind not in _COLD_KINDS:
        return ()
    failures: list[CheckFailure] = []
    for item in inspections:
        if item.proof_state_class != ProofStateClass.CACHE:
            continue
        if not item.inspected:
            failures.append(CheckFailure(
                code="proof-cache-uninspectable",
                message=f"Proof cache {item.location_id!r} at {item.path!r} cannot be inspected",
                details={"location_id": item.location_id, "path": item.path, "reason": item.reason},
            ))
        elif not item.shadowable:
            failures.append(CheckFailure(
                code="proof-cache-unshadowable",
                message=f"Proof cache {item.location_id!r} at {item.path!r} cannot be shadowed without changing Solution content",
                details={"location_id": item.location_id, "path": item.path},
            ))
    return tuple(failures)


def classify_goal_cache_origin(root_goal: Any) -> GoalCacheEvidence:
    root_id = str(getattr(root_goal, "goal_id", getattr(root_goal, "root_goal_id", "unknown")))
    raw = getattr(root_goal, "cache_origin", None)
    if hasattr(raw, "value") and not isinstance(raw, str):
        raw = raw.value
    if hasattr(raw, "value") and hasattr(raw, "state"):
        raw = raw.value if raw.state == "value" else None
    value = str(raw).lower() if raw is not None else ""
    if value in {"cache", "reused", "proof-cache"}:
        origin = GoalCacheOrigin.REUSED
    elif value in {"computed", "fresh", "solver"}:
        origin = GoalCacheOrigin.COMPUTED
    else:
        origin = GoalCacheOrigin.UNDETERMINED
    return GoalCacheEvidence(root_goal_id=root_id, origin=origin, source="normalized proof evidence")


def assess_proof_cache(
    inspections: tuple[LocationInspection, ...],
    root_goals: tuple[Any, ...] | list[Any],
) -> ProofCacheAssessment:
    """Apply Requirement 11 precedence: available, then unknown, then absent."""

    goals = tuple(classify_goal_cache_origin(goal) for goal in root_goals)
    start_content = any(
        item.had_content.state == "value" and item.had_content.value is True
        for item in inspections
        if item.proof_state_class == ProofStateClass.CACHE
    )
    reused = any(goal.origin == GoalCacheOrigin.REUSED for goal in goals)
    cache_locations = tuple(item for item in inspections if item.proof_state_class == ProofStateClass.CACHE)
    uninspectable = any(not item.inspected for item in cache_locations)
    if start_content or reused:
        state = ProofCacheState.AVAILABLE
    elif not cache_locations or uninspectable:
        state = ProofCacheState.UNKNOWN
    else:
        state = ProofCacheState.NOT_AVAILABLE
    return ProofCacheAssessment(state=state, locations=inspections, goals=goals)


def register_cache_isolation_check(registry: Any) -> None:
    @registry.check("proof-cache-isolation", depends_on=("request-fields", "task-and-settings"))
    def proof_cache_isolation(context: Any) -> tuple[CheckFailure, ...]:
        locations = tuple(context.configuration.proof_policies.cache_locations)
        source_root = context.repository_path or "."
        inspections = inspect_locations(locations, source_root=source_root)
        context.state["proof_cache_inspections"] = inspections
        return cold_isolation_failures(context.request.run_kind, inspections)
