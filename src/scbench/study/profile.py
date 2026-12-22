"""Study_Profile construction and narrowly scoped Base projections."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from scbench.core import Hash, canonical_payload_bytes, content_hash
from scbench.study.models import GateProjection, StudyProfile

DISABLED_GATES = ("assignment", "training")
DISABLED_DIMENSIONS = (
    "participant",
    "arm",
    "effort_proxy",
    "verifier_invocation_effort",
    "repair_elapsed_time",
    "repair_invocation_count",
)
SUBSTITUTED_GATES = {
    "frozen-specification": "automated-specification-check",
    "sign-off": "automated-specification-check",
}
TRACK6_METRICS = (
    "broken_goals",
    "new_goals",
    "removed_goals",
    "line_class_additions",
    "line_class_deletions",
    "specification_hash_changes",
)
REPORT_FIELDS_REMOVED = frozenset(
    {
        "participant",
        "participant_id",
        "arm",
        "assignment",
        "training",
        "training_hours",
        "effort_proxy",
        "verifier_invocation_effort",
        "verifier_invocations",
        "repair_elapsed_time",
        "elapsed_repair_time",
        "repair_invocation_count",
        "repair_verifier_invocations",
    }
)


def default_study_profile(
    base_gate_names: Iterable[str],
    *,
    base_spec_hashes: Mapping[str, Hash] | None = None,
) -> StudyProfile:
    """Create the only profile allowed by execute-spark-creusot-study."""

    projection = StudyProfileAdapter.gate_projection_for(tuple(base_gate_names))
    return StudyProfile(
        profile_id="spark-creusot-reference-solutions",
        version="1",
        base_spec_hashes=dict(base_spec_hashes or {}),
        disabled_gates=DISABLED_GATES,
        disabled_dimensions=DISABLED_DIMENSIONS,
        substituted_gates=SUBSTITUTED_GATES,
        track6_metric_projection=TRACK6_METRICS,
        enabled_gate_set=projection.effective_gates,
    )


def hash_base_specifications(requirements: bytes, design: bytes) -> dict[str, Hash]:
    return {
        "requirements": Hash.from_hex(content_hash("base-requirements-v1", requirements)),
        "design": Hash.from_hex(content_hash("base-design-v1", design)),
    }


class StudyProfileAdapter:
    """Apply profile policy without changing any Base record or registry."""

    def __init__(self, profile: StudyProfile) -> None:
        self.profile = profile

    @staticmethod
    def gate_projection_for(base_gate_names: Iterable[str]) -> GateProjection:
        base = tuple(sorted(set(base_gate_names)))
        disabled = tuple(name for name in DISABLED_GATES if name in base)
        substituted = {name: replacement for name, replacement in SUBSTITUTED_GATES.items() if name in base}
        retained = tuple(
            name for name in base if name not in set(disabled) | set(substituted)
        )
        effective = tuple(sorted(set(retained) | set(substituted.values())))
        return GateProjection(
            base_gates=base,
            enabled_base_gates=retained,
            disabled_gates=disabled,
            substituted_gates=substituted,
            effective_gates=effective,
        )

    def gate_projection(self, base_gate_names: Iterable[str]) -> GateProjection:
        projection = self.gate_projection_for(base_gate_names)
        if tuple(projection.disabled_gates) != tuple(
            name for name in self.profile.disabled_gates if name in projection.base_gates
        ):
            raise ValueError("Study_Profile disabled Gate declaration differs from its projection")
        if projection.substituted_gates != {
            name: replacement
            for name, replacement in self.profile.substituted_gates.items()
            if name in projection.base_gates
        }:
            raise ValueError("Study_Profile substituted Gate declaration differs from its projection")
        return projection

    def project_gate_registry(self, base_registry: Any) -> Any:
        """Copy retained Base Gate functions and install the automated association Gate."""

        from scbench.gates.engine import GateIncomplete, GateRegistry

        projection = self.gate_projection(base_registry.names)
        retained = set(projection.enabled_base_gates)
        registry = GateRegistry()
        for definition in base_registry.definitions:
            if definition.name not in retained:
                continue
            dependencies = tuple(item for item in definition.dependencies if item in retained)
            registry.register(
                definition.name,
                definition.criterion,
                dependencies=dependencies,
                incomplete_reason_code=definition.incomplete_reason_code,
            )(definition.function)
        if projection.substituted_gates:
            @registry.register(
                "automated-specification-check",
                "execute-spark-creusot-study Requirement 2.7",
            )
            def automated_specification_check(context: Any) -> tuple[()]:
                association = context.automated_specification_check
                status = (
                    association.get("status")
                    if isinstance(association, Mapping)
                    else getattr(association, "status", None)
                )
                if status != "approved":
                    raise GateIncomplete(
                        "approved Automated_Specification_Check_Record association is unavailable"
                    )
                return ()
        if set(registry.names) != set(projection.effective_gates):
            raise ValueError("effective Gate registry differs from declared Study_Profile projection")
        return registry

    def required_dimensions(self, base_dimensions: Iterable[str]) -> tuple[str, ...]:
        disabled = set(self.profile.disabled_dimensions)
        return tuple(item for item in base_dimensions if item not in disabled)

    def project_report(self, record: Mapping[str, Any]) -> dict[str, Any]:
        """Remove only study-disabled dimensions from report/export materialization."""

        return {
            key: value
            for key, value in record.items()
            if key not in REPORT_FIELDS_REMOVED
        }

    def project_export(self, record: Mapping[str, Any]) -> dict[str, Any]:
        return self.project_report(record)

    def project_track6(self, metrics: Mapping[str, Any]) -> dict[str, Any]:
        """Return exactly the six study maintenance values.

        The Base model splits new goals by outcome; the Study_Profile combines
        those two counts without altering the stored Base metric.
        """

        if "new_goals" in metrics:
            new_goals = metrics["new_goals"]
        else:
            proved = metrics.get("new_proved_goals")
            not_proved = metrics.get("new_not_proved_goals")
            new_goals = proved + not_proved if isinstance(proved, int) and isinstance(not_proved, int) else None
        values = {
            "broken_goals": metrics.get("broken_goals"),
            "new_goals": new_goals,
            "removed_goals": metrics.get("removed_goals"),
            "line_class_additions": metrics.get("line_class_additions", metrics.get("added_by_class")),
            "line_class_deletions": metrics.get("line_class_deletions", metrics.get("deleted_by_class")),
            "specification_hash_changes": metrics.get("specification_hash_changes"),
        }
        if tuple(values) != self.profile.track6_metric_projection:
            raise ValueError("Track 6 projection differs from Study_Profile")
        return values


def canonical_projection_hash(value: Mapping[str, Any]) -> Hash:
    return Hash.from_hex(content_hash("study-profile-projection-v1", canonical_payload_bytes(value)))
