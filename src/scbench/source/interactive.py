"""Versioned classification and counting of interactive proof effort."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from scbench.adapters.evidence import ProofAssistantScript, TransformationEvidence
from scbench.core import InteractiveLabel, Unavailable
from scbench.source.models import (
    InteractiveProofReport,
    InteractiveProofRules,
    RootInteractiveCount,
)


def _undetermined(
    reasons: Sequence[str], rules: InteractiveProofRules | None
) -> InteractiveProofReport:
    detail = "; ".join(reasons)
    return InteractiveProofReport(
        rules=rules.rule if rules is not None else None,
        label=InteractiveLabel.UNDETERMINED,
        participant_transformations=Unavailable[int].unavailable(
            "interactive-proof-collection-failed", detail
        ),
        proof_script_lines=Unavailable[int].unavailable(
            "interactive-proof-collection-failed", detail
        ),
        collection_failed=True,
        failure_reasons=tuple(reasons),
    )


def analyze_interactive_proof(
    rules: InteractiveProofRules | None,
    transformations: Sequence[TransformationEvidence] | None,
    scripts: Sequence[ProofAssistantScript] | None,
    *,
    root_goal_ids: Sequence[str],
    evidence_complete: bool = True,
) -> InteractiveProofReport:
    if rules is None:
        return _undetermined(("no interactive-proof detection rules for pinned Tool version",), None)
    if transformations is None or scripts is None or not evidence_complete:
        return _undetermined(("interactive-proof evidence is missing or unreadable",), rules)

    roots = set(root_goal_ids)
    failures: list[str] = []
    transformation_counts: dict[str, int] = defaultdict(int)
    transformation_names: dict[str, list[str]] = defaultdict(list)
    unclassified: list[tuple[str, str]] = []
    total_transformations = 0
    for transformation in transformations:
        if transformation.root_goal_id not in roots:
            failures.append(
                f"transformation {transformation.name!r} cannot be mapped to root goal "
                f"{transformation.root_goal_id!r}"
            )
            continue
        if transformation.name in rules.automatic_transformations:
            continue
        participant = transformation.name in rules.participant_transformations
        if not participant:
            unclassified.append((transformation.name, transformation.root_goal_id))
        transformation_counts[transformation.root_goal_id] += transformation.applications
        transformation_names[transformation.root_goal_id].extend(
            transformation.name for _ in range(transformation.applications)
        )
        total_transformations += transformation.applications

    configured_languages = set(rules.script_languages.values())
    script_lines_by_root: dict[str, int] = defaultdict(int)
    script_paths_by_root: dict[str, list[str]] = defaultdict(list)
    total_script_lines = 0
    counted_paths: set[str] = set()
    for script in scripts:
        unknown_roots = set(script.root_goal_ids) - roots
        if unknown_roots:
            failures.append(
                f"proof script {script.path!r} cannot be mapped to root goals "
                + ", ".join(sorted(unknown_roots))
            )
            continue
        if script.language not in configured_languages:
            failures.append(
                f"proof script {script.path!r} has unconfigured language {script.language!r}"
            )
            continue
        applicable_roots = tuple(dict.fromkeys(script.root_goal_ids))
        if applicable_roots and script.path not in counted_paths:
            total_script_lines += script.nonblank_noncomment_lines
            counted_paths.add(script.path)
        for root in applicable_roots:
            script_lines_by_root[root] += script.nonblank_noncomment_lines
            script_paths_by_root[root].append(script.path)

    if failures:
        return _undetermined(tuple(dict.fromkeys(failures)), rules)
    per_root = tuple(
        RootInteractiveCount(
            root_goal_id=root,
            participant_transformations=transformation_counts[root],
            proof_script_lines=script_lines_by_root[root],
            transformation_names=tuple(transformation_names[root]),
            script_paths=tuple(dict.fromkeys(script_paths_by_root[root])),
        )
        for root in root_goal_ids
    )
    interactive = total_transformations > 0 or total_script_lines > 0
    return InteractiveProofReport(
        rules=rules.rule,
        label=(
            InteractiveLabel.INTERACTIVE
            if interactive
            else InteractiveLabel.FULLY_AUTOMATIC
        ),
        participant_transformations=Unavailable.with_value(total_transformations),
        proof_script_lines=Unavailable.with_value(total_script_lines),
        per_root_goal=per_root,
        unclassified_transformations=tuple(unclassified),
    )
