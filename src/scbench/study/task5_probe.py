"""Prepare and dispatch immutable Task 5 binary-search worker plans."""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from scbench.config import CONFIGURATION_HASH_DOMAIN
from scbench.core import Hash, UtcInstant, canonical_payload_bytes, content_hash
from scbench.corpus.models import ConfigurationVersionReference
from scbench.run.models import (
    ExecutionPlan,
    ExecutionStage,
    InputObjectRef,
    MountPlan,
    WorkerExecutionId,
)
from scbench.study.runtime import StudySettings, open_authenticated_tls_socket
from scbench.study.task4_probe import CREUSOT_DIGEST, GNATPROVE_DIGEST, IMAGE_REFERENCES
from scbench.worker.approved_launcher import (
    ApprovedLaunchPolicy,
    ApprovedPlan,
    ApprovedStage,
)
from scbench.worker.models import (
    EvidenceRequest,
    RequestBinding,
    SubmitRequest,
    WorkerStatus,
)
from scbench.worker.service import AuthenticatedPeer
from scbench.worker.transport import SocketWorkerTransport

CORPUS = "study/corpus/track1/T1-BINARY-SEARCH"
CREUSOT_SETUP = (
    ("/bin/cp", "-a", "/opt/scbench/src/creusot/creusot-std/src", "/work/vendor/creusot-std/src"),
    ("/bin/cp", "-a", "/opt/scbench/src/creusot/creusot-std-proc/src", "/work/vendor/creusot-std-proc/src"),
    ("/bin/cp", "-a", "/opt/scbench/src/creusot/pearlite-syn/src", "/work/vendor/pearlite-syn/src"),
    ("/bin/cp", "/opt/scbench/src/creusot/why3find.json", "/work/why3find.json"),
)

SPARK_REFERENCE = (
    (f"{CORPUS}/spark/t1_binary_search.gpr", "t1_binary_search.gpr"),
    (f"{CORPUS}/spark/src/binary_search.ads", "src/binary_search.ads"),
    (f"{CORPUS}/spark/src/binary_search.adb", "src/binary_search.adb"),
    (f"{CORPUS}/spark/src/driver.adb", "src/driver.adb"),
    (f"{CORPUS}/spark/src/vector_checks.adb", "src/vector_checks.adb"),
)
CREUSOT_VENDOR = (
    (f"{CORPUS}/creusot/vendor/creusot-std/Cargo.toml", "vendor/creusot-std/Cargo.toml"),
    (f"{CORPUS}/creusot/vendor/creusot-std-proc/Cargo.toml", "vendor/creusot-std-proc/Cargo.toml"),
    (f"{CORPUS}/creusot/vendor/pearlite-syn/Cargo.toml", "vendor/pearlite-syn/Cargo.toml"),
    (f"{CORPUS}/creusot/vendor/uuid/Cargo.toml", "vendor/uuid/Cargo.toml"),
    (f"{CORPUS}/creusot/vendor/uuid/src/lib.rs", "vendor/uuid/src/lib.rs"),
)
CREUSOT_REFERENCE = (
    (f"{CORPUS}/creusot/Cargo.toml", "Cargo.toml"),
    (f"{CORPUS}/creusot/src/lib.rs", "src/lib.rs"),
    (f"{CORPUS}/creusot/src/main.rs", "src/main.rs"),
    *CREUSOT_VENDOR,
)
BASELINE = (
    (f"{CORPUS}/baseline/Cargo.toml", "Cargo.toml"),
    (f"{CORPUS}/baseline/src/main.rs", "src/main.rs"),
)


@dataclass(frozen=True)
class Scenario:
    scenario_id: str
    tool: str
    argv: tuple[str, ...]
    sources: tuple[tuple[str, str], ...]
    setup_argvs: tuple[tuple[str, ...], ...] = ()
    environment: tuple[tuple[str, str], ...] = ()
    timeout_seconds: int = 600
    expected_status: str = "succeeded"


def _spark(scenario_id: str, argv: tuple[str, ...], *, body: str | None = None, expected: str = "succeeded") -> Scenario:
    sources = tuple(
        (body, target) if target == "src/binary_search.adb" and body else (source, target)
        for source, target in SPARK_REFERENCE
    )
    return Scenario(scenario_id, "gnatprove", argv, sources, expected_status=expected)


def _creusot(scenario_id: str, argv: tuple[str, ...], *, library: str | None = None, expected: str = "succeeded") -> Scenario:
    sources = tuple(
        (library, target) if target == "src/lib.rs" and library else (source, target)
        for source, target in CREUSOT_REFERENCE
    )
    return Scenario(
        scenario_id,
        "creusot",
        argv,
        sources,
        setup_argvs=CREUSOT_SETUP,
        environment=(("CARGO_NET_OFFLINE", "true"),),
        expected_status=expected,
    )


GNAT_CONTROLLED = ("gnatprove", "-P", "t1_binary_search.gpr", "--level=0", "--prover=cvc5", "--timeout=20", "--output=brief")
GNAT_OOTB = ("gnatprove", "-P", "t1_binary_search.gpr", "--level=0", "--timeout=20", "--output=brief")
CREUSOT_PROOF = ("cargo", "creusot")

_scenarios: list[Scenario] = [
    Scenario(
        "capability-gnat-compiler-tools", "gnatprove",
        ("/usr/bin/find", "/opt/scbench/gnatprove/bin", "-maxdepth", "1", "-type", "f", "-printf", "%f\\n"),
        (),
    ),
    _spark("proof-gnatprove-controlled", GNAT_CONTROLLED),
    _spark("proof-gnatprove-out-of-the-box", GNAT_OOTB),
    _creusot("proof-creusot-controlled", CREUSOT_PROOF),
    _creusot("proof-creusot-out-of-the-box", CREUSOT_PROOF),
    _spark("vectors-gnatprove", GNAT_CONTROLLED),
    _creusot("vectors-creusot", ("/work/target/release/t1-binary-search-driver",)),
]
# Creusot vectors compile with ordinary cargo; GNAT vectors are proved as SPARK assertions because compiler-linker tools are absent.
_scenarios[6] = Scenario(
    **{**_scenarios[6].__dict__, "setup_argvs": (*CREUSOT_SETUP, ("cargo", "build", "--offline", "--release", "--no-default-features", "--features", "executable"))}
)
for clause in ("BS-2", "BS-3", "BS-4"):
    _scenarios.append(_spark(
        f"mutant-gnatprove-{clause}",
        GNAT_CONTROLLED,
        body=f"{CORPUS}/negative-mutants/spark/{clause}/binary_search.adb",
        expected="failed",
    ))
    _scenarios.append(_creusot(
        f"mutant-creusot-{clause}",
        CREUSOT_PROOF,
        library=f"{CORPUS}/negative-mutants/creusot/{clause}/lib.rs",
        expected="failed",
    ))
_scenarios.extend((
    _spark("sweep-gnatprove-cvc5", GNAT_CONTROLLED),
    _spark("sweep-gnatprove-z3", ("gnatprove", "-P", "t1_binary_search.gpr", "--level=0", "--prover=z3", "--timeout=20", "--output=brief")),
))
for condition, gnat_command in (("controlled", GNAT_CONTROLLED), ("out-of-the-box", GNAT_OOTB)):
    _scenarios.extend((
        _spark(
            f"source-mutation-gnatprove-{condition}", gnat_command,
            body=f"{CORPUS}/mutations/spark/identifier-rename/binary_search.adb",
        ),
        _creusot(
            f"source-mutation-creusot-{condition}", CREUSOT_PROOF,
            library=f"{CORPUS}/mutations/creusot/identifier-rename/lib.rs",
        ),
        _spark(f"control-replay-gnatprove-{condition}", gnat_command),
        _creusot(f"control-replay-creusot-{condition}", CREUSOT_PROOF),
        _spark(f"reproduction-gnatprove-{condition}", gnat_command),
        _creusot(f"reproduction-creusot-{condition}", CREUSOT_PROOF),
    ))
    gnat_perf = _spark(f"performance-gnatprove-{condition}", ("/work/bin/driver", "workload"))
    _scenarios.append(Scenario(**{**gnat_perf.__dict__, "setup_argvs": (("gnatmake", "-P", "t1_binary_search.gpr", "-p"),)}))
    creusot_perf = _creusot(f"performance-creusot-{condition}", ("/work/target/release/t1-binary-search-driver", "workload"))
    _scenarios.append(Scenario(**{**creusot_perf.__dict__, "setup_argvs": (*CREUSOT_SETUP, ("cargo", "build", "--offline", "--release", "--no-default-features", "--features", "executable"))}))
_scenarios.append(Scenario(
    "performance-plain-rust-baseline", "creusot",
    ("/work/target/release/t1-binary-search-baseline",), BASELINE,
    setup_argvs=(("cargo", "build", "--offline", "--release"),),
    environment=(("CARGO_NET_OFFLINE", "true"),),
))
SCENARIOS = tuple(_scenarios)


def _configuration(workspace: Path, worker_root: Path) -> ConfigurationVersionReference:
    lock_bytes = (workspace / "study/configuration/study-configuration-lock.json").read_bytes()
    (worker_root / "configuration-lock.bin").write_bytes(lock_bytes)
    return ConfigurationVersionReference(
        version="task5-binary-search-v1",
        content_hash=Hash.from_hex(content_hash(CONFIGURATION_HASH_DOMAIN, lock_bytes)),
    )


def _input(workspace: Path, worker_root: Path, source: str) -> InputObjectRef:
    payload = (workspace / source).read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    destination = worker_root / "objects/inputs" / digest
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and destination.read_bytes() != payload:
        raise ValueError(f"content-addressed input collision: {digest}")
    destination.write_bytes(payload)
    return InputObjectRef(object_id=digest, role=f"task5-source:{source}", content_hash=Hash.from_hex(digest))


def prepare_task5_plans(workspace: Path, *, worker_identity: str) -> tuple[ExecutionPlan, ...]:
    worker_root = workspace / "study/vertical-slice/worker"
    worker_root.mkdir(parents=True, exist_ok=True)
    configuration = _configuration(workspace, worker_root)
    plans: list[ExecutionPlan] = []
    approvals: list[ApprovedPlan] = []
    plan_dir = worker_root / "plans"
    plan_dir.mkdir(parents=True, exist_ok=True)
    for scenario in SCENARIOS:
        inputs_by_source = {source: _input(workspace, worker_root, source) for source, _ in scenario.sources}
        mounts = tuple(
            MountPlan(source=inputs_by_source[source].object_id, target=f"/work/{target}", read_only=True)
            for source, target in scenario.sources
        )
        setup = tuple(ExecutionStage(stage_id=f"{scenario.scenario_id}-setup-{index}", argv=argv) for index, argv in enumerate(scenario.setup_argvs, 1))
        environment = dict(scenario.environment)
        final = ExecutionStage(stage_id=scenario.scenario_id, argv=scenario.argv, environment=environment, mounts=mounts)
        stages = (*setup, final)
        digest = GNATPROVE_DIGEST if scenario.tool == "gnatprove" else CREUSOT_DIGEST
        plan = ExecutionPlan.create(
            request_id=uuid5(NAMESPACE_URL, f"scbench-task5-v23-request:{scenario.scenario_id}"),
            worker_execution_id=WorkerExecutionId(uuid5(NAMESPACE_URL, f"scbench-task5-v23-worker:{scenario.scenario_id}")),
            assigned_worker_identity=worker_identity,
            configuration=configuration,
            platform="linux/arm64",
            image_manifest_digest=Hash.from_hex(digest),
            input_objects=tuple(sorted(inputs_by_source.values(), key=lambda item: item.object_id)),
            stages=stages,
            tracer="none",
            network_allowed=False,
            environment_allowlist=frozenset(environment),
        )
        plans.append(plan)
        approvals.append(ApprovedPlan(
            plan_hash=plan.plan_hash.hex,
            image_manifest_digest=digest,
            image_reference=IMAGE_REFERENCES[scenario.tool],
            stages=tuple(ApprovedStage(stage_id=item.stage_id, argv=item.argv, environment=item.environment, mounts=item.mounts) for item in stages),
            timeout_seconds=scenario.timeout_seconds,
        ))
        plan_payload = canonical_payload_bytes({
            "scenario_id": scenario.scenario_id,
            "tool": scenario.tool,
            "expected_status": scenario.expected_status,
            "plan_hash": plan.plan_hash.hex,
            "execution_plan": plan.model_dump(mode="json"),
        })
        (plan_dir / f"{scenario.scenario_id}.json").write_bytes(plan_payload)
        (plan_dir / f"{scenario.scenario_id}.{plan.plan_hash.hex}.json").write_bytes(plan_payload)
    policy = ApprovedLaunchPolicy(plans=tuple(approvals))
    (worker_root / "approved-plan-policy.json").write_bytes(canonical_payload_bytes(policy.model_dump(mode="json")))
    closure = {
        "schema_version": "task5-probe-plan-set-v1",
        "configuration_hash": configuration.content_hash.hex,
        "worker_identity": worker_identity,
        "policy_sha256": policy.policy_sha256,
        "plans": [
            {"scenario_id": scenario.scenario_id, "tool": scenario.tool, "plan_hash": plan.plan_hash.hex,
             "image_manifest_digest": plan.image_manifest_digest.hex,
             "input_hashes": [item.content_hash.hex for item in plan.input_objects]}
            for scenario, plan in zip(SCENARIOS, plans, strict=True)
        ],
    }
    payload = canonical_payload_bytes(closure)
    digest = hashlib.sha256(payload).hexdigest()
    (worker_root / "plan-set.json").write_bytes(payload)
    (worker_root / f"plan-set.{digest}.json").write_bytes(payload)
    return tuple(plans)


def _now() -> UtcInstant:
    value = datetime.now(UTC)
    return UtcInstant(value.replace(microsecond=(value.microsecond // 1000) * 1000))


def dispatch_task5_plans(workspace: Path, plans: tuple[ExecutionPlan, ...], settings: StudySettings) -> dict[str, object]:
    assert settings.worker_identity and settings.controller_identity
    peer = AuthenticatedPeer(
        identity=settings.worker_identity,
        mechanism="mutual-tls",
        issuer_reference=str(settings.worker_ca_file),
        credential_rotation_reference="environment-managed-worker-certificate",
        revocation_policy_reference="system-and-configured-ca-policy",
    )
    transport = SocketWorkerTransport(lambda: open_authenticated_tls_socket(settings))
    sequence = int(time.time() * 1_000_000)
    root = workspace / "study/vertical-slice/worker-results"
    root.mkdir(parents=True, exist_ok=True)
    results = []
    by_id = {item.scenario_id: item for item in SCENARIOS}
    for plan in plans:
        sequence += 1
        binding = RequestBinding(
            controller_identity=settings.controller_identity,
            worker_identity=settings.worker_identity,
            worker_execution_id=plan.worker_execution_id,
            plan_hash=plan.plan_hash,
            request_sequence=sequence,
            sent_at=_now(),
        )
        response = transport.submit(SubmitRequest.from_plan_bytes(binding=binding, plan_bytes=plan.canonical_bytes()), peer)
        sequence += 1
        evidence = transport.evidence(EvidenceRequest(binding=binding.model_copy(update={"request_sequence": sequence, "sent_at": _now()})), peer)
        scenario = by_id[plan.stages[-1].stage_id]
        record = {
            "schema_version": "task5-worker-probe-result-v1",
            "scenario_id": scenario.scenario_id,
            "tool": scenario.tool,
            "expected_status": scenario.expected_status,
            "plan_hash": plan.plan_hash.hex,
            "worker_execution_id": str(plan.worker_execution_id),
            "worker_identity": settings.worker_identity,
            "status": response.status.value,
            "evidence_manifest_hash": evidence.manifest.manifest_digest().hex,
            "evidence_manifest": evidence.manifest.model_dump(mode="json"),
        }
        payload = canonical_payload_bytes(record)
        digest = hashlib.sha256(payload).hexdigest()
        (root / f"{scenario.scenario_id}.json").write_bytes(payload)
        (root / f"{scenario.scenario_id}.{digest}.json").write_bytes(payload)
        results.append(record)
    summary = {
        "schema_version": "task5-worker-probe-summary-v1",
        "worker_identity": settings.worker_identity,
        "results": results,
        "counts": {status: sum(item["status"] == status for item in results) for status in (WorkerStatus.SUCCEEDED.value, WorkerStatus.FAILED.value, WorkerStatus.REFUSED.value)},
    }
    payload = canonical_payload_bytes(summary)
    digest = hashlib.sha256(payload).hexdigest()
    (root / "summary.json").write_bytes(payload)
    (root / f"summary.{digest}.json").write_bytes(payload)
    return summary


def load_prepared_task5_plans(workspace: Path) -> tuple[ExecutionPlan, ...]:
    return tuple(
        ExecutionPlan.model_validate(json.loads((workspace / "study/vertical-slice/worker/plans" / f"{scenario.scenario_id}.json").read_bytes())["execution_plan"])
        for scenario in SCENARIOS
    )
