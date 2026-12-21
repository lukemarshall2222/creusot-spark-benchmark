"""Approval-state checks for study and Pilot runs."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import Enum, StrEnum
from typing import Any

from pydantic import BaseModel

from scbench.config.models import Approvable, ApprovalStatus, ExperimentConfiguration
from scbench.core import ExclusionFlagReason


class ApprovalRunKind(StrEnum):
    STUDY = "study"
    PILOT = "pilot"


@dataclass(frozen=True, slots=True)
class ApprovalCheckResult:
    allowed: bool
    proposed_fields: tuple[str, ...]
    failure_reasons: tuple[str, ...]
    exclusion_flags: tuple[ExclusionFlagReason, ...]

    @property
    def pilot(self) -> bool:
        return ExclusionFlagReason.PILOT in self.exclusion_flags


def _path_key(key: Any) -> str:
    if isinstance(key, Enum):
        return str(key.value)
    return str(key)


def _mapping_value(mapping: Mapping[Any, Any], component: str) -> Any:
    for key, value in mapping.items():
        if _path_key(key) == component:
            return value
    raise KeyError(component)


def _resolve_dependency(configuration: Any, path: str) -> Any:
    current = configuration
    for component in path.split("."):
        if not component:
            raise KeyError(path)
        if isinstance(current, BaseModel):
            if component not in current.__class__.model_fields:
                raise KeyError(path)
            current = getattr(current, component)
        elif isinstance(current, Mapping):
            current = _mapping_value(current, component)
        else:
            raise KeyError(path)
    return current


def _find_proposed(value: Any, path: str, found: set[str]) -> None:
    if isinstance(value, Approvable):
        if value.status == ApprovalStatus.PROPOSED:
            found.add(path)
        _find_proposed(value.value, f"{path}.value", found)
        return
    if isinstance(value, BaseModel):
        for field_name in value.__class__.model_fields:
            child_path = f"{path}.{field_name}" if path else field_name
            _find_proposed(getattr(value, field_name), child_path, found)
        return
    if isinstance(value, Mapping):
        for key, child in value.items():
            child_path = f"{path}.{_path_key(key)}" if path else _path_key(key)
            _find_proposed(child, child_path, found)
        return
    if isinstance(value, (list, tuple, set, frozenset)):
        for index, child in enumerate(value):
            _find_proposed(child, f"{path}[{index}]", found)


def check_configuration_approval(
    configuration: ExperimentConfiguration,
    run_kind: ApprovalRunKind | str,
    dependent_fields: Iterable[str],
) -> ApprovalCheckResult:
    """Check every approval wrapper under the named dependency fields.

    Dependency paths are dot-separated model paths such as
    ``solvers.shared_solver_set`` or ``performance``. Missing paths are treated
    as caller errors because dependency selection is part of the run planner.
    """

    kind = ApprovalRunKind(run_kind)
    proposed: set[str] = set()
    for dependency in dependent_fields:
        try:
            value = _resolve_dependency(configuration, dependency)
        except KeyError as error:
            raise ValueError(f"unknown configuration dependency {dependency!r}") from error
        _find_proposed(value, dependency, proposed)

    proposed_fields = tuple(sorted(proposed))
    if kind == ApprovalRunKind.PILOT:
        return ApprovalCheckResult(
            allowed=True,
            proposed_fields=proposed_fields,
            failure_reasons=(),
            exclusion_flags=(ExclusionFlagReason.PILOT,),
        )
    return ApprovalCheckResult(
        allowed=not proposed_fields,
        proposed_fields=proposed_fields,
        failure_reasons=tuple(
            f"configuration field {path} is proposed and is not approved for study runs"
            for path in proposed_fields
        ),
        exclusion_flags=(),
    )
