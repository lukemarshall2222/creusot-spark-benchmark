from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from scbench.core import Hash, UtcInstant
from scbench.study.releases import (
    CAPABILITIES,
    BaseImageIdentity,
    CapabilityMatrix,
    CapabilityResult,
    DependencyIdentity,
    FixtureProvenance,
    GitReleaseIdentity,
    ImageBuildIdentity,
    PublicRetrieval,
    ReleaseLock,
    ReleaseLockError,
    RetrievalStatus,
    SolverRelease,
    ToolReleaseCandidate,
    ToolReleaseManager,
    dependency_graph_hash,
    evaluate_real_tools_gate,
)

NOW = UtcInstant("2026-12-21T20:00:00.000Z")
DIGEST = "a" * 64


def retrieval(retrieval_id: str, digest: str = DIGEST) -> PublicRetrieval:
    return PublicRetrieval(
        retrieval_id=retrieval_id,
        role="test",
        url=f"https://example.invalid/{retrieval_id}",
        publisher_hash_source="publisher manifest",
        expected_sha256=digest,
        observed_sha256=digest,
        byte_size=1,
        status=RetrievalStatus.VERIFIED,
        retrieved_at=NOW,
        cache_object=f"sha256/{digest}",
    )


def release_lock(*, creusot_image_status: str = "blocked") -> ReleaseLock:
    retrieved = tuple(retrieval(name) for name in ("gnat", "creusot", "cvc5", "z3"))
    dependencies = (
        DependencyIdentity(
            name="compiler",
            version="1",
            role="compiler",
            source_url="https://example.invalid/compiler",
            content_sha256="b" * 64,
        ),
    )
    candidates = (
        ToolReleaseCandidate(
            tool="gnatprove",
            version="16.2.0",
            retrieval_ids=("gnat",),
            dependencies=dependencies,
            candidate_status="retrieval-verified",
        ),
        ToolReleaseCandidate(
            tool="creusot",
            version="0.16.0",
            release=GitReleaseIdentity(
                repository_url="https://github.com/creusot-rs/creusot.git",
                ref="refs/tags/v0.16.0",
                tag_object_commit="c" * 40,
                peeled_commit="d" * 40,
                annotated=True,
            ),
            retrieval_ids=("creusot",),
            dependencies=dependencies,
            candidate_status="retrieval-verified",
        ),
    )
    solvers = (
        SolverRelease(
            name="cvc5",
            version="1.4.1",
            archive_retrieval_id="cvc5",
            executable_path="/opt/scbench/solvers/bin/cvc5",
            executable_sha256="e" * 64,
            runtime_closure_sha256="f" * 64,
            reported_version="cvc5 1.4.1",
        ),
        SolverRelease(
            name="Z3",
            version="5.3.2",
            archive_retrieval_id="z3",
            executable_path="/opt/scbench/solvers/bin/z3",
            executable_sha256="1" * 64,
            runtime_closure_sha256="2" * 64,
            reported_version="Z3 5.3.2",
        ),
    )
    bases = (
        BaseImageIdentity(
            reference="docker.io/library/debian:trixie-slim",
            index_digest="sha256:" + "3" * 64,
            manifest_digest="sha256:" + "4" * 64,
        ),
    )
    images = (
        ImageBuildIdentity(name="solver-payload", manifest_digest="sha256:" + "5" * 64, input_closure_sha256="6" * 64, build_status="reproducible", build_record_ref="build:solver"),
        ImageBuildIdentity(name="gnatprove", manifest_digest="sha256:" + "7" * 64, input_closure_sha256="8" * 64, build_status="reproducible", build_record_ref="build:gnat"),
        ImageBuildIdentity(name="creusot", manifest_digest=None, input_closure_sha256="9" * 64, build_status=creusot_image_status, build_record_ref="build:creusot", terminal_detail="source build failed"),
    )
    return ReleaseLock(
        release_id="fixture",
        alire_version="2.1.1",
        alire_index_commit="a" * 40,
        retrievals=retrieved,
        candidates=candidates,
        solvers=solvers,
        base_images=bases,
        images=images,
        dependency_graph_sha256=dependency_graph_hash(candidates, solvers, bases),
        approved_public_inputs=True,
    )


def test_release_lock_rejects_incomplete_retrieval_reference() -> None:
    lock = release_lock()
    broken = lock.model_copy(update={
        "candidates": (
            lock.candidates[0].model_copy(update={"retrieval_ids": ("missing",)}),
            lock.candidates[1],
        )
    })

    result = ToolReleaseManager(Path("unused")).validate_lock(broken)

    assert not result.valid
    assert any(item.code == "missing-retrieval" for item in result.diagnostics)


def test_public_retrieval_hash_mismatch_is_never_verified(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _size: int) -> bytes:
            value, self.payload = self.payload, b""
            return value

        payload = b"changed"

    monkeypatch.setattr("urllib.request.urlopen", lambda *_args, **_kwargs: Response())

    record = ToolReleaseManager(tmp_path).retrieve(
        retrieval_id="candidate",
        role="archive",
        url="https://example.invalid/archive",
        expected_sha256=hashlib.sha256(b"expected").hexdigest(),
        publisher_hash_source="publisher",
    )

    assert record.status == RetrievalStatus.HASH_MISMATCH
    assert record.observed_sha256 == hashlib.sha256(b"changed").hexdigest()
    assert record.cache_object is None


def test_candidate_fallback_uses_first_complete_lock() -> None:
    complete = release_lock()
    incomplete = complete.model_copy(update={"approved_public_inputs": False, "release_id": "bad"})

    selected = ToolReleaseManager(Path("unused")).select_candidate((incomplete, complete))

    assert selected.release_id == "fixture"


def test_dependency_executable_requires_runtime_closure_identity() -> None:
    with pytest.raises(ValueError, match="runtime closure"):
        DependencyIdentity(
            name="solver",
            version="1",
            role="solver",
            source_url="https://example.invalid/solver",
            content_sha256="a" * 64,
            executable_path="/bin/solver",
        )


def test_capability_matrix_folding_and_gate_remain_blocked_without_both_programs() -> None:
    lock = release_lock()
    matrix = CapabilityMatrix(
        release_lock_hash=lock.content_hash,
        results=tuple(
            CapabilityResult(
                tool=tool,
                capability=capability,
                status="fail" if tool == "creusot" else "pass",
                real_evidence=True,
                evidence_refs=("terminal-evidence:fixture",),
                detail="measured result",
            )
            for tool in ("gnatprove", "creusot")
            for capability in CAPABILITIES
        ),
    )
    fixture = FixtureProvenance(
        fixture_id="gnat-minimal",
        tool="gnatprove",
        scenario="success",
        command=("gnatprove", "--version"),
        input_hashes={},
        output_hashes={"stdout": "a" * 64},
        image_manifest_digest="sha256:" + "7" * 64,
        tool_hash="b" * 64,
        solver_closure_hashes={"cvc5": "c" * 64},
        worker_identity="spiffe://worker",
        worker_execution_id="execution",
        execution_plan_hash="d" * 64,
        terminal_status="succeeded",
        real_evidence=True,
        pinned_binary_capture=True,
        capability_evidence=True,
        evidence_manifest_hash="e" * 64,
    )

    gate = evaluate_real_tools_gate(lock, matrix, (fixture,), evaluated_at=NOW)

    assert gate.status == "blocked"
    assert next(item for item in gate.criteria if item.criterion == "complete-real-capability-matrix").status == "passed"
    assert any("authenticated-minimal-programs" in item for item in gate.unmet)
    assert any("publicly-reconstructable-images" in item for item in gate.unmet)
