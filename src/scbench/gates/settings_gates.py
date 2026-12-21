"""Gates for effective settings, environment, artifacts, and collectors."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from scbench.core import EvidenceRef, ExclusionFlag, ExclusionFlagReason
from scbench.gates.engine import GateContext, GateRegistry


def _pointer(path: str) -> EvidenceRef:
    return EvidenceRef(json_pointer=path)


def _effective_settings(run: Any) -> dict[str, Any]:
    value = run.collection_summary.get("effective_settings", {})
    return value if isinstance(value, dict) else {}


def _missing_values(value: Any, path: str) -> list[dict[str, str]]:
    missing: list[dict[str, str]] = []
    if isinstance(value, dict):
        if value.get("state") == "unavailable":
            missing.append(
                {
                    "field": path,
                    "reason_code": str(value.get("reason_code") or "missing"),
                    "detail": str(value.get("detail") or "value could not be determined"),
                }
            )
            return missing
        for key, child in value.items():
            missing.extend(_missing_values(child, f"{path}/{key}"))
    elif isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            missing.extend(_missing_values(child, f"{path}/{index}"))
    return missing


def register_settings_gates(registry: GateRegistry) -> None:
    @registry.register("effective-settings", "Requirements 5.7, 5.8, 6.3, 8.4, and 8.8")
    def effective_settings(context: GateContext):
        evidence = _effective_settings(context.run)
        findings = list(evidence.get("findings", ()))
        findings.extend(evidence.get("limit_evaluation", {}).get("findings", ()))
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for finding in findings:
            if finding.get("category") != "invalid-settings":
                continue
            code = str(finding.get("code", ""))
            if code == "unexpected-solver":
                criterion = "Requirement 5.7"
            elif "limit" in code or finding.get("attempt_id") is not None:
                criterion = "Requirement 5.8"
            elif code == "effective-parallelism-exceeded":
                criterion = "Requirement 8.8"
            elif context.run.experimental_condition.value == "out-of-the-box":
                criterion = "Requirement 6.3"
            else:
                criterion = "Requirement 8.4"
            grouped[criterion].append(finding)
        return tuple(
            ExclusionFlag(
                reason_code=ExclusionFlagReason.INVALID_SETTINGS,
                gate="effective-settings",
                criterion=criterion,
                evidence={"findings": tuple(values)},
                artifact_refs=(_pointer("/collection_summary/effective_settings"),),
            )
            for criterion, values in sorted(grouped.items())
        )

    @registry.register(
        "environment-completeness",
        "Requirements 5.9, 7.9, and 23.5",
        dependencies=("effective-settings",),
        incomplete_reason_code=ExclusionFlagReason.INCOMPLETE_ENVIRONMENT,
    )
    def environment_completeness(context: GateContext):
        missing: list[dict[str, str]] = []
        if context.run.environment is None:
            missing.append(
                {
                    "field": "/environment",
                    "reason_code": "environment-record-missing",
                    "detail": "Environment_Record is absent",
                }
            )
        else:
            missing.extend(
                _missing_values(
                    context.run.environment.model_dump(mode="json"), "/environment"
                )
            )
        settings = _effective_settings(context.run)
        all_findings = list(settings.get("findings", ()))
        all_findings.extend(settings.get("limit_evaluation", {}).get("findings", ()))
        for finding in all_findings:
            if finding.get("category") == "incomplete-environment":
                field = finding.get("setting") or (
                    f"solver-call:{finding.get('attempt_id', 'unknown')}"
                )
                missing.append(
                    {
                        "field": str(field),
                        "reason_code": str(finding.get("code", "undetermined")),
                        "detail": str(finding.get("detail", "value could not be determined")),
                    }
                )
        unique = {
            (item["field"], item["reason_code"], item["detail"]): item
            for item in missing
        }
        if not unique:
            return ()
        return (
            ExclusionFlag(
                reason_code=ExclusionFlagReason.INCOMPLETE_ENVIRONMENT,
                gate="environment-completeness",
                criterion="Requirement 23.5",
                evidence={"missing_fields": tuple(unique[key] for key in sorted(unique))},
                artifact_refs=(
                    _pointer("/environment"),
                    _pointer("/collection_summary/effective_settings"),
                ),
            ),
        )

    @registry.register("artifact-completeness", "Requirement 14.6")
    def artifact_completeness(context: GateContext):
        missing = tuple(
            sorted(
                context.artifact_findings,
                key=lambda item: (
                    str(item.get("logical_kind", "")),
                    str(item.get("root_goal_id", "")),
                    str(item.get("attempt_node_id", "")),
                    str(item.get("solver_name", "")),
                ),
            )
        )
        if not missing:
            return ()
        return (
            ExclusionFlag(
                reason_code=ExclusionFlagReason.INCOMPLETE_ARTIFACTS,
                gate="artifact-completeness",
                criterion="Requirement 14.6",
                evidence={"missing_artifacts": missing},
                artifact_refs=(_pointer("/execution_evidence/artifact_manifest_ref"),),
            ),
        )

    @registry.register("collection", "Requirements 15.5, 15.6, 21.8, and 22.7")
    def collection(context: GateContext):
        findings: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for diagnostic in context.run.collection_diagnostics:
            code = diagnostic.get("code")
            criterion = "Requirement 15.5"
            if code == "zero-root-goals":
                criterion = "Requirement 15.6"
            findings[criterion].append(diagnostic)
        source = context.run.source_analysis
        if source is not None and source.escape_hatches.collection_failed:
            findings["Requirement 21.8"].append(
                {
                    "reasons": source.escape_hatches.failure_reasons,
                    "affected_files": source.escape_hatches.affected_files,
                }
            )
        if source is not None and source.interactive_proof.collection_failed:
            findings["Requirement 22.7"].append(
                {"reasons": source.interactive_proof.failure_reasons}
            )
        if context.normalization_error is not None:
            findings["Requirement 15.5"].append(
                {"code": "normalization-failed", "detail": context.normalization_error}
            )
        return tuple(
            ExclusionFlag(
                reason_code=ExclusionFlagReason.COLLECTION_FAILED,
                gate="collection",
                criterion=criterion,
                evidence={"findings": tuple(values)},
                artifact_refs=(_pointer("/collection_diagnostics"),),
            )
            for criterion, values in sorted(findings.items())
        )
