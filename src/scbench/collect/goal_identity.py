"""Stable identities for pre-transformation root goals and attempt-tree nodes."""

from __future__ import annotations

import hashlib
import re
from pathlib import PurePosixPath
from uuid import UUID, uuid5

from pydantic import Field

from scbench.adapters.evidence import (
    AttemptTreeNode,
    PostSplitSubgoal,
    RootGoal,
    SolverAttemptNode,
    TransformationNode,
)
from scbench.core import GoalCategory, SourceLocation, StrictModel, Tool, canonical_payload_bytes

ROOT_GOAL_NAMESPACE = UUID("76762c14-e0fd-5b5d-9df3-9f94b13576f4")
ATTEMPT_NODE_NAMESPACE = UUID("0c287df7-0db4-5dc8-88f9-7028fdf97921")
_GENERATED_IDENTIFIER = re.compile(
    r"(?<![A-Za-z0-9_])(?:%[0-9]+|(?:tmp|vc|goal|hyp|skolem|generated|anon)[_$.-]?[0-9]+)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)


def normalize_repo_path(path: str) -> str:
    """Return one repository-relative POSIX spelling without resolving the host FS."""

    value = path.replace("\\", "/")
    logical = PurePosixPath(value)
    if logical.is_absolute() or any(part in {"", ".", ".."} for part in logical.parts):
        raise ValueError("goal source path must be normalized and repository-relative")
    return logical.as_posix()


def normalize_root_formula(text: str) -> str:
    """Alpha-normalize generated identifiers while retaining logical syntax.

    The replacement follows first occurrence. Operators, constants, quantifier
    tokens, hypotheses, and user identifiers remain byte-for-byte significant.
    """

    names: dict[str, str] = {}

    def replacement(match: re.Match[str]) -> str:
        raw = match.group(0)
        if raw not in names:
            names[raw] = f"$generated_{len(names)}"
        return names[raw]

    return _GENERATED_IDENTIFIER.sub(replacement, text)


def root_fingerprint(text: str) -> str:
    return hashlib.sha256(normalize_root_formula(text).encode("utf-8")).hexdigest()


class RootGoalKey(StrictModel):
    tool: Tool
    source_path: str = Field(min_length=1)
    source_line: int = Field(ge=1)
    source_column: int | None = Field(default=None, ge=1)
    source_end_line: int | None = Field(default=None, ge=1)
    source_end_column: int | None = Field(default=None, ge=1)
    frontend_label: str | None = None
    category: GoalCategory
    enclosing_item: str | None = None
    native_id: str | None = None
    normalized_root_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class AttemptNodeKey(StrictModel):
    root_goal_id: str = Field(min_length=1)
    ordered_parent_path: tuple[int, ...]
    transformation_name: str | None = None
    deterministic_sibling_index: int = Field(ge=0)


def make_root_goal_key(tool: Tool, goal: RootGoal) -> RootGoalKey:
    location = goal.source_location.value
    return RootGoalKey(
        tool=tool,
        source_path=normalize_repo_path(location.repo_path),
        source_line=location.line,
        source_column=location.column,
        source_end_line=location.end_line,
        source_end_column=location.end_column,
        frontend_label=goal.frontend_label.value,
        category=goal.category.value,
        enclosing_item=goal.enclosing_item,
        native_id=goal.native_id,
        normalized_root_fingerprint=goal.normalized_root_fingerprint.hex,
    )


def root_goal_id(key: RootGoalKey) -> str:
    return str(uuid5(ROOT_GOAL_NAMESPACE, canonical_payload_bytes(key).decode("utf-8")))


def attempt_node_id(key: AttemptNodeKey) -> str:
    return str(uuid5(ATTEMPT_NODE_NAMESPACE, canonical_payload_bytes(key).decode("utf-8")))


def _node_sort_key(node: AttemptTreeNode) -> tuple[str, str, str]:
    if isinstance(node, PostSplitSubgoal):
        return (node.kind, node.normalized_fingerprint.hex, "")
    if isinstance(node, TransformationNode):
        child_keys = canonical_payload_bytes([_node_sort_key(child) for child in node.children]).hex()
        return (node.kind, node.name, child_keys)
    attempt = node.attempt
    return (node.kind, attempt.solver.name, f"{attempt.sequence:020d}:{attempt.attempt_id}")


def stable_children(nodes: tuple[AttemptTreeNode, ...]) -> tuple[AttemptTreeNode, ...]:
    """Sort siblings without using raw output order or result status."""

    return tuple(sorted(nodes, key=_node_sort_key))


def iter_attempt_node_keys(
    root_id: str,
    nodes: tuple[AttemptTreeNode, ...],
    parent_path: tuple[int, ...] = (),
    parent_node_id: str | None = None,
) -> tuple[tuple[AttemptTreeNode, AttemptNodeKey, str, str | None], ...]:
    """Flatten a tree with deterministic sibling paths and generated node IDs."""

    rows: list[tuple[AttemptTreeNode, AttemptNodeKey, str, str | None]] = []
    for index, node in enumerate(stable_children(nodes)):
        transformation = node.name if isinstance(node, TransformationNode) else None
        key = AttemptNodeKey(
            root_goal_id=root_id,
            ordered_parent_path=parent_path,
            transformation_name=transformation,
            deterministic_sibling_index=index,
        )
        identifier = attempt_node_id(key)
        rows.append((node, key, identifier, parent_node_id))
        if not isinstance(node, SolverAttemptNode):
            rows.extend(iter_attempt_node_keys(
                root_id,
                node.children,
                parent_path + (index,),
                identifier,
            ))
    return tuple(rows)


class DeterminismDiagnostic(StrictModel):
    identical_inputs: bool
    previous_root_goal_ids: tuple[str, ...]
    current_root_goal_ids: tuple[str, ...]
    root_set_changed: bool
    collection_failed: bool
    detail: str


def diagnose_root_set(
    previous: tuple[str, ...], current: tuple[str, ...], *, identical_inputs: bool
) -> DeterminismDiagnostic:
    before = tuple(sorted(previous))
    after = tuple(sorted(current))
    changed = before != after
    failed = identical_inputs and changed
    detail = (
        "identical verification inputs produced a different root-goal set"
        if failed
        else "root-goal set is stable; split-tree differences are retained as data"
    )
    return DeterminismDiagnostic(
        identical_inputs=identical_inputs,
        previous_root_goal_ids=before,
        current_root_goal_ids=after,
        root_set_changed=changed,
        collection_failed=failed,
        detail=detail,
    )
