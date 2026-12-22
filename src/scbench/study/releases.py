"""Public release retrieval, immutable locks, real evidence, and Real Tools gate.

The Controller may retrieve and build public inputs, but capability evidence is
accepted only when it is rooted in an authenticated Linux worker execution.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import urllib.request
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any, ClassVar, Literal, Self

from pydantic import Field, model_validator

from scbench.core import Hash, StrictModel, UtcInstant, canonical_payload_bytes, content_hash
from scbench.study.models import ContentAddressedModel, ValidationDiagnostic, ValidationResult

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_GIT_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_OCI_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
CAPABILITIES = (
    "execution",
    "parsing",
    "solver-identity-and-effective-limits",
    "source-extraction",
    "artifacts",
    "cache-isolation",
    "solver-sweeps",
    "source-mutations",
    "test-build",
    "performance-build",
    "reproduction",
)
TOOLS = ("gnatprove", "creusot")


class ReleaseLockError(ValueError):
    """A public input or immutable lock failed closed."""


class RetrievalStatus(StrEnum):
    VERIFIED = "verified"
    HASH_MISMATCH = "hash-mismatch"
    UNAVAILABLE = "unavailable"


class PublicRetrieval(ContentAddressedModel):
    hash_domain: ClassVar[str] = "study-public-retrieval-v1"
    retrieval_id: str = Field(min_length=1)
    role: str = Field(min_length=1)
    url: str = Field(pattern=r"^https://")
    publisher_hash_source: str = Field(min_length=1)
    expected_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    observed_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    byte_size: int | None = Field(default=None, ge=0)
    status: RetrievalStatus
    retrieved_at: UtcInstant
    cache_object: str | None = None
    terminal_detail: str | None = None

    @model_validator(mode="after")
    def consistent_status(self) -> Self:
        if self.status == RetrievalStatus.VERIFIED:
            if self.observed_sha256 != self.expected_sha256 or self.byte_size is None:
                raise ValueError("verified retrieval requires matching expected/observed hashes and size")
        if self.cache_object is not None and not self.cache_object.startswith("sha256/"):
            raise ValueError("cache_object must be a content-addressed relative reference")
        return self


class GitReleaseIdentity(StrictModel):
    repository_url: str = Field(pattern=r"^https://")
    ref: str = Field(min_length=1)
    tag_object_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    peeled_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    annotated: bool


class DependencyIdentity(StrictModel):
    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    role: str = Field(min_length=1)
    source_url: str = Field(pattern=r"^https://")
    content_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    commit: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")
    platform: str | None = None
    executable_path: str | None = None
    runtime_closure_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def immutable_identity(self) -> Self:
        if self.content_sha256 is None and self.commit is None:
            raise ValueError(f"dependency {self.name!r} has no immutable content identity")
        if self.executable_path and self.runtime_closure_sha256 is None:
            raise ValueError(f"executable dependency {self.name!r} has no runtime closure identity")
        return self


class BaseImageIdentity(StrictModel):
    reference: str = Field(min_length=1)
    platform: Literal["linux/arm64"] = "linux/arm64"
    index_digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    manifest_digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")


class ToolReleaseCandidate(StrictModel):
    tool: Literal["gnatprove", "creusot"]
    version: str = Field(min_length=1)
    release: GitReleaseIdentity | None = None
    retrieval_ids: tuple[str, ...] = Field(min_length=1)
    dependencies: tuple[DependencyIdentity, ...] = Field(min_length=1)
    candidate_status: Literal["retrieval-verified", "terminal-failure"]
    terminal_detail: str | None = None


class SolverRelease(StrictModel):
    name: Literal["cvc5", "Z3"]
    version: str = Field(min_length=1)
    archive_retrieval_id: str = Field(min_length=1)
    executable_path: str = Field(pattern=r"^/opt/scbench/solvers/bin/")
    executable_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    runtime_closure_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    reported_version: str = Field(min_length=1)


class ImageBuildIdentity(StrictModel):
    name: Literal["solver-payload", "gnatprove", "creusot"]
    platform: Literal["linux/arm64"] = "linux/arm64"
    manifest_digest: str | None = Field(default=None, pattern=r"^sha256:[0-9a-f]{64}$")
    input_closure_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    build_status: Literal["reproducible", "built-once", "blocked"]
    build_record_ref: str = Field(min_length=1)
    terminal_detail: str | None = None


class ReleaseLock(ContentAddressedModel):
    hash_domain: ClassVar[str] = "study-release-lock-v1"
    schema_version: Literal["study-release-lock-v1"] = "study-release-lock-v1"
    release_id: str = Field(min_length=1)
    alire_version: str = Field(min_length=1)
    alire_index_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    platform: Literal["linux/arm64"] = "linux/arm64"
    retrievals: tuple[PublicRetrieval, ...] = Field(min_length=1)
    candidates: tuple[ToolReleaseCandidate, ...] = Field(min_length=2)
    solvers: tuple[SolverRelease, ...] = Field(min_length=2)
    base_images: tuple[BaseImageIdentity, ...] = Field(min_length=1)
    images: tuple[ImageBuildIdentity, ...] = Field(min_length=3)
    dependency_graph_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    approved_public_inputs: bool
    capability_approved: bool = False


class ToolReleaseManager:
    """Retrieve public bytes into an operator cache and validate release locks."""

    def __init__(self, cache_root: Path) -> None:
        self.cache_root = cache_root

    @staticmethod
    def _now() -> UtcInstant:
        value = datetime.now(timezone.utc)
        return UtcInstant(value.replace(microsecond=(value.microsecond // 1000) * 1000))

    def retrieve(
        self,
        *,
        retrieval_id: str,
        role: str,
        url: str,
        expected_sha256: str,
        publisher_hash_source: str,
    ) -> PublicRetrieval:
        if not url.startswith("https://") or not _SHA256.fullmatch(expected_sha256):
            raise ReleaseLockError("retrieval requires HTTPS and a full publisher SHA-256")
        objects = self.cache_root / "objects/sha256"
        objects.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(prefix=".retrieve-", dir=objects)
        temporary = Path(temporary_name)
        observed = hashlib.sha256()
        size = 0
        try:
            try:
                with urllib.request.urlopen(url, timeout=60) as response, os.fdopen(descriptor, "wb") as output:
                    while block := response.read(1024 * 1024):
                        observed.update(block)
                        size += len(block)
                        output.write(block)
                    output.flush()
                    os.fsync(output.fileno())
            except Exception as error:
                try:
                    os.close(descriptor)
                except OSError:
                    pass
                return PublicRetrieval(
                    retrieval_id=retrieval_id,
                    role=role,
                    url=url,
                    publisher_hash_source=publisher_hash_source,
                    expected_sha256=expected_sha256,
                    status=RetrievalStatus.UNAVAILABLE,
                    retrieved_at=self._now(),
                    terminal_detail=f"{type(error).__name__}: {error}",
                )
            digest = observed.hexdigest()
            if digest != expected_sha256:
                return PublicRetrieval(
                    retrieval_id=retrieval_id,
                    role=role,
                    url=url,
                    publisher_hash_source=publisher_hash_source,
                    expected_sha256=expected_sha256,
                    observed_sha256=digest,
                    byte_size=size,
                    status=RetrievalStatus.HASH_MISMATCH,
                    retrieved_at=self._now(),
                    terminal_detail="retrieved content differs from publisher hash",
                )
            destination = objects / digest
            if destination.exists() and _sha256_path(destination) != digest:
                raise ReleaseLockError("operator cache object has changed content")
            if not destination.exists():
                temporary.replace(destination)
            return PublicRetrieval(
                retrieval_id=retrieval_id,
                role=role,
                url=url,
                publisher_hash_source=publisher_hash_source,
                expected_sha256=expected_sha256,
                observed_sha256=digest,
                byte_size=size,
                status=RetrievalStatus.VERIFIED,
                retrieved_at=self._now(),
                cache_object=f"sha256/{digest}",
            )
        finally:
            temporary.unlink(missing_ok=True)

    def resolve_git_tag(self, repository_url: str, tag: str) -> GitReleaseIdentity:
        if not repository_url.startswith("https://"):
            raise ReleaseLockError("Git releases must use an HTTPS public repository")
        result = subprocess.run(
            ["git", "ls-remote", repository_url, f"refs/tags/{tag}", f"refs/tags/{tag}^{{}}"],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode:
            raise ReleaseLockError(f"cannot resolve public Git tag {tag}: {result.stderr.strip()}")
        refs = {line.split()[1]: line.split()[0] for line in result.stdout.splitlines() if line.split()}
        direct = refs.get(f"refs/tags/{tag}")
        peeled = refs.get(f"refs/tags/{tag}^{{}}", direct)
        if direct is None or peeled is None or not _GIT_COMMIT.fullmatch(direct) or not _GIT_COMMIT.fullmatch(peeled):
            raise ReleaseLockError(f"public Git tag {tag} did not resolve to full commits")
        return GitReleaseIdentity(
            repository_url=repository_url,
            ref=f"refs/tags/{tag}",
            tag_object_commit=direct,
            peeled_commit=peeled,
            annotated=direct != peeled,
        )

    def validate_lock(self, lock: ReleaseLock) -> ValidationResult:
        diagnostics: list[ValidationDiagnostic] = []
        retrievals = {item.retrieval_id: item for item in lock.retrievals}
        if len(retrievals) != len(lock.retrievals):
            diagnostics.append(_diagnostic("duplicate-retrieval", "retrievals", "retrieval IDs must be unique"))
        for item in lock.retrievals:
            if item.status != RetrievalStatus.VERIFIED:
                diagnostics.append(_diagnostic("unverified-retrieval", f"retrievals.{item.retrieval_id}", item.terminal_detail or item.status.value))
        tools = {candidate.tool for candidate in lock.candidates}
        if tools != set(TOOLS):
            diagnostics.append(_diagnostic("candidate-set", "candidates", "exactly GNATprove and Creusot candidates are required"))
        for candidate in lock.candidates:
            for retrieval_id in candidate.retrieval_ids:
                if retrieval_id not in retrievals:
                    diagnostics.append(_diagnostic("missing-retrieval", f"candidates.{candidate.tool}", retrieval_id))
            if candidate.tool == "creusot" and candidate.release is None:
                diagnostics.append(_diagnostic("missing-tag-identity", "candidates.creusot.release", "full tag object and peeled commit are required"))
        if {solver.name for solver in lock.solvers} != {"cvc5", "Z3"}:
            diagnostics.append(_diagnostic("solver-set", "solvers", "candidate set must contain cvc5 and Z3"))
        for solver in lock.solvers:
            if solver.archive_retrieval_id not in retrievals:
                diagnostics.append(_diagnostic("missing-solver-retrieval", f"solvers.{solver.name}", solver.archive_retrieval_id))
        if {image.name for image in lock.images} != {"solver-payload", "gnatprove", "creusot"}:
            diagnostics.append(_diagnostic("image-set", "images", "three image identities are required"))
        if not lock.approved_public_inputs:
            diagnostics.append(_diagnostic("inputs-not-approved", "approved_public_inputs", "public input review has not approved this lock"))
        return ValidationResult(valid=not diagnostics, diagnostics=tuple(diagnostics))

    def select_candidate(self, candidates: tuple[ReleaseLock, ...]) -> ReleaseLock:
        failures: list[str] = []
        for candidate in candidates:
            result = self.validate_lock(candidate)
            if result.valid:
                return candidate
            failures.append(f"{candidate.release_id}: " + "; ".join(item.code for item in result.diagnostics))
        raise ReleaseLockError("no complete public release candidate: " + " | ".join(failures))


class FixtureProvenance(ContentAddressedModel):
    hash_domain: ClassVar[str] = "study-real-fixture-v1"
    fixture_id: str = Field(min_length=1)
    tool: Literal["gnatprove", "creusot"]
    scenario: str = Field(min_length=1)
    command: tuple[str, ...] = Field(min_length=1)
    input_hashes: dict[str, str]
    output_hashes: dict[str, str]
    image_manifest_digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    tool_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    solver_closure_hashes: dict[str, str]
    worker_identity: str = Field(min_length=1)
    worker_execution_id: str = Field(min_length=1)
    execution_plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    terminal_status: Literal["succeeded", "failed", "timeout", "unsupported"]
    real_evidence: bool
    pinned_binary_capture: bool
    capability_evidence: bool
    evidence_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def real_success_only(self) -> Self:
        claimed = self.pinned_binary_capture or self.capability_evidence
        if claimed and (not self.real_evidence or self.terminal_status != "succeeded"):
            raise ValueError("pinned_binary_capture/capability_evidence require successful Real_Evidence")
        return self


class CapabilityResult(StrictModel):
    tool: Literal["gnatprove", "creusot"]
    capability: str
    status: Literal["pass", "fail", "unsupported"]
    real_evidence: bool
    evidence_refs: tuple[str, ...] = Field(min_length=1)
    detail: str = Field(min_length=1)

    @model_validator(mode="after")
    def known_and_real(self) -> Self:
        if self.capability not in CAPABILITIES:
            raise ValueError(f"unknown capability {self.capability!r}")
        if not self.real_evidence:
            raise ValueError("capability matrix rejects Synthetic_Evidence")
        return self


class CapabilityMatrix(ContentAddressedModel):
    hash_domain: ClassVar[str] = "study-capability-matrix-v1"
    schema_version: Literal["study-capability-matrix-v1"] = "study-capability-matrix-v1"
    release_lock_hash: Hash
    results: tuple[CapabilityResult, ...]

    @model_validator(mode="after")
    def complete_matrix(self) -> Self:
        keys = [(item.tool, item.capability) for item in self.results]
        expected = {(tool, capability) for tool in TOOLS for capability in CAPABILITIES}
        if len(keys) != len(set(keys)) or set(keys) != expected:
            raise ValueError("capability matrix must contain each Tool/capability exactly once")
        return self


class RealToolsCriterion(StrictModel):
    criterion: str = Field(min_length=1)
    status: Literal["passed", "blocked"]
    detail: str = Field(min_length=1)
    evidence_refs: tuple[str, ...] = ()


class RealToolsPhaseGateRecord(ContentAddressedModel):
    hash_domain: ClassVar[str] = "study-real-tools-phase-gate-v1"
    phase: Literal["real-tools"] = "real-tools"
    evaluation_number: int = Field(ge=1)
    status: Literal["passed", "blocked"]
    release_lock_hash: Hash
    capability_matrix_hash: Hash
    criteria: tuple[RealToolsCriterion, ...]
    unmet: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    evaluated_at: UtcInstant


def evaluate_real_tools_gate(
    lock: ReleaseLock,
    matrix: CapabilityMatrix,
    fixtures: tuple[FixtureProvenance, ...],
    *,
    evaluated_at: UtcInstant,
    evaluation_number: int = 1,
) -> RealToolsPhaseGateRecord:
    manager = ToolReleaseManager(Path("."))
    lock_valid = manager.validate_lock(lock).valid
    successful_tools = {
        fixture.tool
        for fixture in fixtures
        if fixture.scenario == "minimal-program-success"
        and fixture.real_evidence
        and fixture.pinned_binary_capture
        and fixture.capability_evidence
        and fixture.terminal_status == "succeeded"
    }
    terminal_matrix = all(
        result.real_evidence and result.status in {"pass", "fail", "unsupported"}
        for result in matrix.results
    )
    images_reconstructable = all(
        image.build_status in {"reproducible", "built-once"} and image.manifest_digest
        for image in lock.images
    )
    built_once = tuple(image.name for image in lock.images if image.build_status == "built-once")
    matrix_counts = {
        status: sum(result.status == status for result in matrix.results)
        for status in ("pass", "fail", "unsupported")
    }
    criteria = (
        RealToolsCriterion(criterion="complete-verified-release-lock", status="passed" if lock_valid else "blocked", detail="all public retrieval and dependency identities validate" if lock_valid else "release lock is incomplete or contains unverified retrievals", evidence_refs=("study/releases/release-lock.json",)),
        RealToolsCriterion(criterion="complete-real-capability-matrix", status="passed" if terminal_matrix else "blocked", detail=f"all 22 cells contain terminal Real_Evidence: {matrix_counts}" if terminal_matrix else "one or more capability cells are missing, synthetic, or nonterminal", evidence_refs=("study/real-tools/capability-matrix.json",)),
        RealToolsCriterion(criterion="authenticated-minimal-programs", status="passed" if successful_tools == set(TOOLS) else "blocked", detail="both minimal programs succeeded through authenticated worker plans" if successful_tools == set(TOOLS) else f"successful authenticated minimal programs: {sorted(successful_tools)}", evidence_refs=tuple(f"study/real-tools/fixtures/{fixture.fixture_id}.json" for fixture in fixtures if fixture.scenario == "minimal-program-success")),
        RealToolsCriterion(
            criterion="publicly-reconstructable-images",
            status="passed" if images_reconstructable else "blocked",
            detail=(
                "all images have public input closure and frozen manifests; operator accepted one successful cached build without a clean rebuild or reproducibility comparison for "
                + ", ".join(built_once)
                if images_reconstructable and built_once
                else "all images have public input closure and reproducible manifests"
                if images_reconstructable
                else "one or more images lack a frozen manifest or public input closure"
            ),
            evidence_refs=tuple(image.build_record_ref for image in lock.images),
        ),
    )
    unmet = tuple(f"{item.criterion}: {item.detail}" for item in criteria if item.status == "blocked")
    refs = tuple(sorted({ref for item in criteria for ref in item.evidence_refs}))
    return RealToolsPhaseGateRecord(
        evaluation_number=evaluation_number,
        status="passed" if not unmet else "blocked",
        release_lock_hash=lock.content_hash,
        capability_matrix_hash=matrix.content_hash,
        criteria=criteria,
        unmet=unmet,
        evidence_refs=refs,
        evaluated_at=evaluated_at,
    )


def freeze_real_tools_artifacts(
    workspace: Path,
    lock: ReleaseLock,
    matrix: CapabilityMatrix,
    fixtures: tuple[FixtureProvenance, ...],
    gate: RealToolsPhaseGateRecord,
) -> dict[str, Any]:
    root = workspace / "study"
    documents: dict[str, bytes] = {
        "releases/release-lock.json": canonical_payload_bytes(lock.model_dump(mode="json")),
        "real-tools/capability-matrix.json": canonical_payload_bytes(matrix.model_dump(mode="json")),
        "real-tools/phase-gate.json": canonical_payload_bytes(gate.model_dump(mode="json")),
    }
    for fixture in fixtures:
        documents[f"real-tools/fixtures/{fixture.fixture_id}.json"] = canonical_payload_bytes(fixture.model_dump(mode="json"))
    immutable: list[dict[str, Any]] = []
    for relative, payload in documents.items():
        stable = root / relative
        stable.parent.mkdir(parents=True, exist_ok=True)
        stable.write_bytes(payload)
        model_hash = {
            "releases/release-lock.json": lock.content_hash.hex,
            "real-tools/capability-matrix.json": matrix.content_hash.hex,
            "real-tools/phase-gate.json": gate.content_hash.hex,
        }.get(relative)
        if model_hash is None:
            fixture_id = Path(relative).stem
            model_hash = next(item.content_hash.hex for item in fixtures if item.fixture_id == fixture_id)
        hashed = stable.with_name(f"{stable.stem}.{model_hash}{stable.suffix}")
        hashed.write_bytes(payload)
        immutable.extend((_artifact(workspace, stable), _artifact(workspace, hashed)))
    manifest_payload = {
        "schema_version": "study-real-tools-manifest-v1",
        "release_lock_hash": lock.content_hash.hex,
        "capability_matrix_hash": matrix.content_hash.hex,
        "phase_gate_hash": gate.content_hash.hex,
        "phase_gate_status": gate.status,
        "artifacts": sorted(immutable, key=lambda item: item["path"]),
    }
    manifest_hash = hashlib.sha256(canonical_payload_bytes(manifest_payload)).hexdigest()
    manifest = {**manifest_payload, "manifest_sha256": manifest_hash}
    data = canonical_payload_bytes(manifest)
    for name in ("manifest.json", f"manifest.{manifest_hash}.json"):
        path = root / "real-tools" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return manifest


def dependency_graph_hash(candidates: tuple[ToolReleaseCandidate, ...], solvers: tuple[SolverRelease, ...], base_images: tuple[BaseImageIdentity, ...]) -> str:
    payload = {
        "candidates": [item.model_dump(mode="json") for item in sorted(candidates, key=lambda item: item.tool)],
        "solvers": [item.model_dump(mode="json") for item in sorted(solvers, key=lambda item: item.name)],
        "base_images": [item.model_dump(mode="json") for item in sorted(base_images, key=lambda item: item.reference)],
    }
    return hashlib.sha256(canonical_payload_bytes(payload)).hexdigest()


def _sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _diagnostic(code: str, path: str, message: str) -> ValidationDiagnostic:
    return ValidationDiagnostic(code=code, path=path, message=message)


def _artifact(workspace: Path, path: Path) -> dict[str, Any]:
    payload = path.read_bytes()
    return {"path": path.relative_to(workspace).as_posix(), "byte_sha256": hashlib.sha256(payload).hexdigest(), "size": len(payload)}
