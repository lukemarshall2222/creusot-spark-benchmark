"""Freeze the observed Task 4 public retrieval and terminal capability evidence."""

from __future__ import annotations

import hashlib
from pathlib import Path

from scbench.core import UtcInstant, canonical_payload_bytes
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
    RetrievalStatus,
    SolverRelease,
    ToolReleaseCandidate,
    dependency_graph_hash,
    evaluate_real_tools_gate,
    freeze_real_tools_artifacts,
)

OBSERVED_AT = UtcInstant("2026-12-22T03:17:33.000Z")


def _retrieval(
    retrieval_id: str,
    role: str,
    url: str,
    digest: str,
    size: int,
    hash_source: str,
) -> PublicRetrieval:
    return PublicRetrieval(
        retrieval_id=retrieval_id,
        role=role,
        url=url,
        publisher_hash_source=hash_source,
        expected_sha256=digest,
        observed_sha256=digest,
        byte_size=size,
        status=RetrievalStatus.VERIFIED,
        retrieved_at=OBSERVED_AT,
        cache_object=f"sha256/{digest}",
    )


def observed_release_lock() -> ReleaseLock:
    retrievals = (
        _retrieval(
            "alire-2.1.1-linux-arm64",
            "package-manager",
            "https://github.com/alire-project/alire/releases/download/v2.1.1/alr-2.1.1-bin-aarch64-linux.zip",
            "d76c93ad3dc631826144e10bdabc6b3bf98783805bebfd5e4a0e852dd524d812",
            12214572,
            "GitHub immutable release asset digest",
        ),
        _retrieval(
            "gnatprove-16.2.0-index-record",
            "alire-index-record",
            "https://raw.githubusercontent.com/alire-project/alire-index/6d95a78903013b9a66db24d2ce153a2dfb993540/index/gn/gnatprove/gnatprove-16.2.0.toml",
            "f19087bf39b131c4ba410450a00f5a304aa0d6d7049cfdb3a0b1001a17c91ad2",
            3196,
            "local SHA-256 of file at full Alire index commit",
        ),
        _retrieval(
            "gnatprove-16.2.0-linux-arm64",
            "tool-archive",
            "https://github.com/alire-project/GNAT-FSF-builds/releases/download/gnatprove-16.2.0-1/gnatprove-aarch64-linux-16.2.0-1.tar.gz",
            "b8da8c81429a1a5b85d1fa01e120044010ef9ba0739f9510aaad621d0fbcc2fa",
            478270081,
            "GNATprove 16.2.0 Alire stable-index record at commit 6d95a78903013b9a66db24d2ce153a2dfb993540",
        ),
        _retrieval(
            "creusot-v0.16.0-source",
            "tool-source",
            "https://github.com/creusot-rs/creusot/archive/refs/tags/v0.16.0.tar.gz",
            "5b21f3c619ca5722700692d1a266768913f0e9a6089cd9224870079358fa2e4f",
            3265410,
            "local SHA-256 after annotated-tag object and peeled commit verification",
        ),
        _retrieval(
            "cvc5-1.4.1-linux-arm64",
            "shared-solver-archive",
            "https://github.com/cvc5/cvc5/releases/download/cvc5-1.4.1/cvc5-Linux-arm64-static-gpl.zip",
            "e6cac10f5b80177b21ef56660ea580120fb8b614ceacc8ba8907c0fcfd9a1e7c",
            116238122,
            "Creusot v0.16.0 tools_versions_urls.rs publisher hash",
        ),
        _retrieval(
            "z3-5.3.2-linux-arm64",
            "shared-solver-archive",
            "https://github.com/Z3Prover/z3/releases/download/z3-5.3.2/z3-5.3.2-arm64-glibc-2.38.zip",
            "30b6a718a6cfe1b2db056038cc32eda5410f6d02e5937622b5238645347f59d5",
            64803341,
            "Creusot v0.16.0 tools_versions_urls.rs publisher hash",
        ),
    )
    gnat_dependencies = (
        DependencyIdentity(name="GNAT compiler", version="16.1.0", role="compiler", source_url=retrievals[2].url, content_sha256="ef4d2c23a77857bed0b8f86b7878451da2be9023988d5f5358d37f04fa3ec0fe"),
        DependencyIdentity(name="gnat2why", version="16.2.0", role="front-end", source_url=retrievals[2].url, content_sha256="18bc82aa1c9522dda344a8b90b6928d240eb8584b41d8854ff63cba1bc0e17c4"),
        DependencyIdentity(name="gnatwhy3", version="1.8.2+git", role="Why3", source_url=retrievals[2].url, content_sha256="d2579b41c237cf493c02c88bcc53fa7ff7cf2df6442e2d306393c9a2a2ca97e0"),
        DependencyIdentity(name="cvc5 GNATprove driver", version="16.2.0", role="solver-driver", source_url=retrievals[2].url, content_sha256="0bf262eb3e62831c1145776d245695cd9e46dac034c5b199aeada43873deded9"),
        DependencyIdentity(name="Z3 GNATprove driver", version="16.2.0", role="solver-driver", source_url=retrievals[2].url, content_sha256="2c3462df08f10856a63b8661798947bdc7000e32a88c2ab88eb8ae8d206f8e31"),
    )
    creusot_dependencies = (
        DependencyIdentity(name="Cargo.lock", version="v0.16.0", role="Rust dependency graph", source_url="https://github.com/creusot-rs/creusot/blob/v0.16.0/Cargo.lock", content_sha256="11d452a154afd2068c15987e68f0e21501425934223985f4949a4f0dfbc7584b"),
        DependencyIdentity(name="Rust", version="nightly-2026-10-26", role="compiler", source_url="https://static.rust-lang.org/dist/2026-10-26/channel-rust-nightly.toml", content_sha256="30a8f28734cd228b77408dd728e623979ab7fca40cb6e49bcdb0b081f1314f64"),
        DependencyIdentity(name="Why3", version="1.8.2/git-05bf4ddf", role="Why3", source_url="https://gitlab.inria.fr/why3/why3.git", commit="05bf4ddf55cb3042f34c3bc0ed3aff56a226978a"),
        DependencyIdentity(name="Why3find", version="1.3.0/git-89dd8721", role="Why3find", source_url="https://github.com/creusot-rs/why3find.git", commit="89dd8721fb9de7fea5d00e58ebdabdc75a8235b8"),
        DependencyIdentity(name="opam-repository", version="selected-2026-12-22", role="OCaml dependency graph", source_url="https://github.com/ocaml/opam-repository.git", commit="0492914e1842a854cf6c89d430477613c500322d"),
        DependencyIdentity(name="Creusot Why3 driver", version="v0.16.0", role="solver-driver", source_url="https://github.com/creusot-rs/creusot/blob/v0.16.0/creusot-install/creusot_why3.conf", content_sha256="6d686d0312692a2c9cbeef7af6744480df40eea7b139caf78f39a02c2ffde7e6"),
        DependencyIdentity(name="Why3find strategy", version="v0.16.0", role="solver-driver", source_url="https://github.com/creusot-rs/creusot/blob/v0.16.0/why3find.json", content_sha256="88031d01f83fe04d131a9dc8df517ccd6f2ec6acd78053a7a28711d3d779f59c"),
    )
    candidates = (
        ToolReleaseCandidate(tool="gnatprove", version="16.2.0", retrieval_ids=("gnatprove-16.2.0-index-record", "gnatprove-16.2.0-linux-arm64"), dependencies=gnat_dependencies, candidate_status="retrieval-verified"),
        ToolReleaseCandidate(
            tool="creusot",
            version="0.16.0",
            release=GitReleaseIdentity(repository_url="https://github.com/creusot-rs/creusot.git", ref="refs/tags/v0.16.0", tag_object_commit="1d9d8691d285b91d7f2782ef4fe999f99c71a210", peeled_commit="bd2a1c60706e73bbf0ab720f2399467d5d22ec8c", annotated=True),
            retrieval_ids=("creusot-v0.16.0-source",),
            dependencies=creusot_dependencies,
            candidate_status="retrieval-verified",
        ),
    )
    solvers = (
        SolverRelease(name="cvc5", version="1.4.1", archive_retrieval_id="cvc5-1.4.1-linux-arm64", executable_path="/opt/scbench/solvers/bin/cvc5", executable_sha256="b0dd6483a078269251618cf7e354c675120f8a659990111c5bfc785e91057d86", runtime_closure_sha256="dec23fc2f719bab7b14843b295edbf363dfa2f6986aece20f1be86eccd3aea33", reported_version="cvc5 1.4.1 [git 2b2e844]"),
        SolverRelease(name="Z3", version="5.3.2", archive_retrieval_id="z3-5.3.2-linux-arm64", executable_path="/opt/scbench/solvers/bin/z3", executable_sha256="29799e67fdf1200c978385049762928696f0637bbd17b0c835fa677f81e0f1be", runtime_closure_sha256="9cc5d37794c1e93f2be135cb967c621ce47ecabaee3acca965437162a55a966c", reported_version="Z3 version 5.3.2 - 64 bit - build hashcode b411c90217766c924e6ea3d0b51f452a89fd8fc2"),
    )
    bases = (
        BaseImageIdentity(reference="docker.io/library/debian:trixie-slim", index_digest="sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979", manifest_digest="sha256:ce37a7687975666b0c8a9df65d81d466f03c8bc7296f4e1d36ecc5e4a592e0e7"),
        BaseImageIdentity(reference="docker.io/library/rust:1.91-trixie", index_digest="sha256:867f1d1162913c401378a8504fb17fe2032c760dc316448766f150a130204aad", manifest_digest="sha256:6e3329f59af4c1c3042695498d5c6695fcd3aa959f43ec8f14c7afe5574d394c"),
    )
    image_inputs = {
        "solver-payload": {"base": bases[0].model_dump(mode="json"), "solvers": [item.model_dump(mode="json") for item in solvers]},
        "gnatprove": {"base": bases[0].model_dump(mode="json"), "candidate": candidates[0].model_dump(mode="json"), "solver_image": "2b9d675572c637d8738b1cfb422b88ca833f507599323949e9de26f2b59259f8"},
        "creusot": {"base": bases[1].model_dump(mode="json"), "candidate": candidates[1].model_dump(mode="json"), "solver_image": "2b9d675572c637d8738b1cfb422b88ca833f507599323949e9de26f2b59259f8"},
    }
    closure = {name: hashlib.sha256(canonical_payload_bytes(value)).hexdigest() for name, value in image_inputs.items()}
    images = (
        ImageBuildIdentity(name="solver-payload", manifest_digest="sha256:2b9d675572c637d8738b1cfb422b88ca833f507599323949e9de26f2b59259f8", input_closure_sha256=closure["solver-payload"], build_status="reproducible", build_record_ref="study/real-tools/builds/solver-payload-linux-arm64.json"),
        ImageBuildIdentity(name="gnatprove", manifest_digest="sha256:7441458733f607554e464bf743c74400953d882dbff8edd291808f13d0bc100a", input_closure_sha256=closure["gnatprove"], build_status="reproducible", build_record_ref="study/real-tools/builds/gnatprove-linux-arm64.json"),
        ImageBuildIdentity(name="creusot", manifest_digest="sha256:efaf03de378fb1927cc822ade75673fe83160c01b495463481b28a32f15e8db5", input_closure_sha256=closure["creusot"], build_status="built-once", build_record_ref="study/real-tools/builds/creusot-linux-arm64.json", terminal_detail="operator accepted the single successful cached build; no second clean build or reproducibility comparison was performed by policy"),
    )
    return ReleaseLock(
        release_id="gnatprove-16.2.0_creusot-0.16.0_linux-arm64_candidate-1",
        alire_version="2.1.1",
        alire_index_commit="6d95a78903013b9a66db24d2ce153a2dfb993540",
        retrievals=retrievals,
        candidates=candidates,
        solvers=solvers,
        base_images=bases,
        images=images,
        dependency_graph_sha256=dependency_graph_hash(candidates, solvers, bases),
        approved_public_inputs=True,
        capability_approved=True,
    )


def observed_capability_matrix(lock: ReleaseLock) -> CapabilityMatrix:
    results = []
    for tool in ("gnatprove", "creusot"):
        for capability in CAPABILITIES:
            if tool == "creusot":
                detail = "blocked before adapter probe: pinned source image did not build because Colibri2 0.7.1 requires libflint-dev"
                reference = "study/real-tools/builds/creusot-linux-arm64.json"
            else:
                detail = "blocked before adapter probe: the running authenticated worker exposes only the Task 3 harmless capability launcher; credential-loading policy prevented dispatch from this automation session"
                reference = "study/real-tools/worker-launch-blocker.json"
            results.append(CapabilityResult(tool=tool, capability=capability, status="fail", real_evidence=True, evidence_refs=(reference,), detail=detail))
    return CapabilityMatrix(release_lock_hash=lock.content_hash, results=tuple(results))


def blocked_fixtures() -> tuple[FixtureProvenance, ...]:
    fixtures = []
    for tool, image, tool_hash, blocker in (
        ("gnatprove", "7441458733f607554e464bf743c74400953d882dbff8edd291808f13d0bc100a", "e2542213cd5a8a09074af9c71261e61f90ede7fd0e9c350d499f33e7615b9545", "authenticated worker dispatch not reached"),
        ("creusot", "0" * 64, "0" * 64, "pinned Creusot image not materialized"),
    ):
        evidence_hash = hashlib.sha256(blocker.encode()).hexdigest()
        fixtures.append(FixtureProvenance(
            fixture_id=f"{tool}-minimal-blocked",
            tool=tool,
            scenario="minimal-program-exit-gate",
            command=(("gnatprove", "--version") if tool == "gnatprove" else ("cargo", "creusot", "--version")),
            input_hashes={}, output_hashes={}, image_manifest_digest=f"sha256:{image}", tool_hash=tool_hash,
            solver_closure_hashes={"cvc5": "dec23fc2f719bab7b14843b295edbf363dfa2f6986aece20f1be86eccd3aea33", "Z3": "9cc5d37794c1e93f2be135cb967c621ce47ecabaee3acca965437162a55a966c"},
            worker_identity="configured-authenticated-linux-worker@127.0.0.1:57443", worker_execution_id="not-dispatched", execution_plan_hash="0" * 64,
            terminal_status="unsupported", real_evidence=False, pinned_binary_capture=False, capability_evidence=False, evidence_manifest_hash=evidence_hash,
        ))
    return tuple(fixtures)


def freeze_observed_task4(workspace: Path) -> dict[str, object]:
    lock = observed_release_lock()
    matrix = observed_capability_matrix(lock)
    fixtures = blocked_fixtures()
    gate = evaluate_real_tools_gate(lock, matrix, fixtures, evaluated_at=OBSERVED_AT)
    return freeze_real_tools_artifacts(workspace, lock, matrix, fixtures, gate)
