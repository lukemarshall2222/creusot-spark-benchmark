"""Adapter-driven source mutations and semantic validation."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping

from pydantic import Field

from scbench.adapters.protocol import ToolAdapter
from scbench.core import (
    Hash,
    MutationDisposition,
    MutationKind,
    StrictModel,
    Unavailable,
    canonical_payload_bytes,
)


class SourceValidation(StrictModel):
    compiled: bool
    failing_test_vector_ids: tuple[str, ...] = ()


class SourceMutationResult(StrictModel):
    kind: MutationKind
    disposition: MutationDisposition
    reason: str | None = None
    files: dict[str, str]
    source_map: dict[str, str] = Field(default_factory=dict)
    source_tree_hash: Hash
    base_commit: str = Field(min_length=1)
    base_source_tree_hash: Hash
    base_specification_hash: Unavailable[Hash]
    mutated_specification_hash: Unavailable[Hash]
    frozen_check_commit: str = Field(min_length=1)
    generator_version: str = Field(min_length=1)
    failing_test_vector_ids: tuple[str, ...] = ()


def source_tree_hash(files: Mapping[str, str]) -> Hash:
    """Hash a source tree independently of mapping insertion order."""

    payload = canonical_payload_bytes(
        [{"path": path, "utf8": files[path]} for path in sorted(files)]
    )
    return Hash.from_hex(hashlib.sha256(payload).hexdigest())


def generate_source_mutation(
    adapter: ToolAdapter,
    source_tree: Mapping[str, str],
    *,
    kind: MutationKind,
    seed: int,
    base_commit: str,
    base_specification_hash: Unavailable[Hash],
    specification_hash: Callable[[Mapping[str, str]], Unavailable[Hash]],
    validate: Callable[[Mapping[str, str]], SourceValidation],
) -> SourceMutationResult:
    """Generate one mutation and validate compile/Test_Vector behavior.

    The Frozen Specification check remains anchored to ``base_commit``.  The
    mutated hash is evidence, not the input to that gate.
    """

    if kind not in {
        MutationKind.SOURCE_IDENTIFIER_RENAMING,
        MutationKind.SOURCE_DECLARATION_REORDERING,
    }:
        raise ValueError(f"not a source-level mutation kind: {kind.value}")
    base_files = dict(sorted(source_tree.items()))
    base_hash = source_tree_hash(base_files)
    mutant = adapter.generate_source_mutation(base_files, kind, seed)
    files = dict(sorted(mutant.files.items()))
    mutant_hash = source_tree_hash(files)
    mutated_specification_hash = specification_hash(files)
    disposition = MutationDisposition.VALID
    reason: str | None = None
    validation = SourceValidation(compiled=True)
    if mutant_hash == base_hash:
        disposition = MutationDisposition.INVALID
        reason = "no-op"
    else:
        validation = validate(files)
        if not validation.compiled:
            disposition = MutationDisposition.INVALID
            reason = "compile-failure"
        elif validation.failing_test_vector_ids:
            disposition = MutationDisposition.INVALID
            reason = "test-vector-failure"
    return SourceMutationResult(
        kind=kind,
        disposition=disposition,
        reason=reason,
        files=files,
        source_map=dict(sorted(mutant.source_map.items())),
        source_tree_hash=mutant_hash,
        base_commit=base_commit,
        base_source_tree_hash=base_hash,
        base_specification_hash=base_specification_hash,
        mutated_specification_hash=mutated_specification_hash,
        frozen_check_commit=base_commit,
        generator_version=mutant.generator_version,
        failing_test_vector_ids=validation.failing_test_vector_ids,
    )
