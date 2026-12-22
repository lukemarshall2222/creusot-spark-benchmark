"""Prepare and dispatch immutable Task 4 real-tool capability probes."""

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

GNATPROVE_DIGEST = "7441458733f607554e464bf743c74400953d882dbff8edd291808f13d0bc100a"
CREUSOT_DIGEST = "efaf03de378fb1927cc822ade75673fe83160c01b495463481b28a32f15e8db5"
IMAGE_REFERENCES = {
    "gnatprove": f"localhost/scbench-gnatprove@sha256:{GNATPROVE_DIGEST}",
    "creusot": f"localhost/scbench-creusot@sha256:{CREUSOT_DIGEST}",
}


@dataclass(frozen=True)
class Scenario:
    scenario_id: str
    tool: str
    argv: tuple[str, ...]
    sources: tuple[tuple[str, str], ...]
    environment: tuple[tuple[str, str], ...] = ()
    timeout_seconds: int = 300
    setup_argvs: tuple[tuple[str, ...], ...] = ()


GNAT_SOURCES = (
    ("study/real-tools/probes/gnatprove/probe.gpr", "probe.gpr"),
    ("study/real-tools/probes/gnatprove/src/probe.ads", "src/probe.ads"),
    ("study/real-tools/probes/gnatprove/src/probe.adb", "src/probe.adb"),
)
GNAT_MUTATION_SOURCES = (
    ("study/real-tools/probes/gnatprove/probe.gpr", "probe.gpr"),
    ("study/real-tools/probes/gnatprove/src/probe.ads", "src/probe.ads"),
    ("study/real-tools/probes/gnatprove/src/probe_mutated.adb", "src/probe.adb"),
)
GNAT_INVALID_SOURCES = (
    ("study/real-tools/probes/gnatprove/invalid.gpr", "invalid.gpr"),
    ("study/real-tools/probes/gnatprove/invalid-src/broken.adb", "invalid-src/broken.adb"),
)
CREUSOT_VENDOR_MANIFESTS = (
    ("study/real-tools/probes/creusot/vendor/creusot-std/Cargo.toml", "vendor/creusot-std/Cargo.toml"),
    ("study/real-tools/probes/creusot/vendor/creusot-std-proc/Cargo.toml", "vendor/creusot-std-proc/Cargo.toml"),
    ("study/real-tools/probes/creusot/vendor/pearlite-syn/Cargo.toml", "vendor/pearlite-syn/Cargo.toml"),
    ("study/real-tools/probes/creusot/vendor/uuid/Cargo.toml", "vendor/uuid/Cargo.toml"),
    ("study/real-tools/probes/creusot/vendor/uuid/src/lib.rs", "vendor/uuid/src/lib.rs"),
)
CREUSOT_SOURCES = (
    ("study/real-tools/probes/creusot/Cargo.toml", "Cargo.toml"),
    ("study/real-tools/probes/creusot/src/lib.rs", "src/lib.rs"),
    *CREUSOT_VENDOR_MANIFESTS,
)
CREUSOT_MUTATION_SOURCES = (
    ("study/real-tools/probes/creusot/Cargo.toml", "Cargo.toml"),
    ("study/real-tools/probes/creusot/src/lib_mutated.rs", "src/lib.rs"),
    *CREUSOT_VENDOR_MANIFESTS,
)
CREUSOT_INVALID_SOURCES = (
    ("study/real-tools/probes/creusot/invalid/Cargo.toml", "Cargo.toml"),
    ("study/real-tools/probes/creusot/invalid/src/lib.rs", "src/lib.rs"),
    *CREUSOT_VENDOR_MANIFESTS,
)

CREUSOT_SETUP = (
    ("/bin/cp", "-a", "/opt/scbench/src/creusot/creusot-std/src", "/work/vendor/creusot-std/src"),
    ("/bin/cp", "-a", "/opt/scbench/src/creusot/creusot-std-proc/src", "/work/vendor/creusot-std-proc/src"),
    ("/bin/cp", "-a", "/opt/scbench/src/creusot/pearlite-syn/src", "/work/vendor/pearlite-syn/src"),
    ("/bin/cp", "/opt/scbench/src/creusot/why3find.json", "/work/why3find.json"),
)

SCENARIOS = (
    Scenario("gnatprove-success", "gnatprove", ("gnatprove", "-P", "probe.gpr", "--level=0", "--prover=cvc5", "--timeout=10", "--output=brief"), GNAT_SOURCES),
    Scenario("gnatprove-failure", "gnatprove", ("gnatprove", "-P", "invalid.gpr", "--level=0", "--prover=cvc5", "--timeout=10"), GNAT_INVALID_SOURCES),
    Scenario("gnatprove-sweep-cvc5", "gnatprove", ("gnatprove", "-P", "probe.gpr", "--level=0", "--prover=cvc5", "--timeout=10", "--output=brief"), GNAT_SOURCES),
    Scenario("gnatprove-sweep-z3", "gnatprove", ("gnatprove", "-P", "probe.gpr", "--level=0", "--prover=z3", "--timeout=10", "--output=brief"), GNAT_SOURCES),
    Scenario("gnatprove-test-build", "gnatprove", ("gprbuild", "-P", "probe.gpr"), GNAT_SOURCES),
    Scenario("gnatprove-performance-build", "gnatprove", ("gprbuild", "-P", "probe.gpr", "-O2"), GNAT_SOURCES),
    Scenario("gnatprove-mutation", "gnatprove", ("gnatprove", "-P", "probe.gpr", "--level=0", "--prover=cvc5", "--timeout=10", "--output=brief"), GNAT_MUTATION_SOURCES),
    Scenario("gnatprove-cache-replay", "gnatprove", ("gnatprove", "-P", "probe.gpr", "--level=0", "--prover=cvc5", "--timeout=10", "--output=brief"), GNAT_SOURCES),
    Scenario("gnatprove-reproduction", "gnatprove", ("gnatprove", "-P", "probe.gpr", "--level=0", "--prover=cvc5", "--timeout=10", "--output=brief"), GNAT_SOURCES),
    Scenario("gnatprove-timeout", "gnatprove", ("gnatprove", "-P", "probe.gpr", "--level=0", "--prover=cvc5", "--timeout=10", "--output=brief"), GNAT_SOURCES, timeout_seconds=1),
    Scenario("creusot-success", "creusot", ("cargo", "creusot"), CREUSOT_SOURCES, (("CARGO_NET_OFFLINE", "true"),), setup_argvs=CREUSOT_SETUP),
    Scenario("creusot-coma", "creusot", ("cargo", "creusot", "--only=coma"), CREUSOT_SOURCES, (("CARGO_NET_OFFLINE", "true"),), setup_argvs=CREUSOT_SETUP),
    Scenario("creusot-failure", "creusot", ("cargo", "creusot", "--only=coma"), CREUSOT_INVALID_SOURCES, (("CARGO_NET_OFFLINE", "true"),), setup_argvs=CREUSOT_SETUP),
    Scenario("creusot-test-build", "creusot", ("cargo", "test", "--offline", "--no-run"), CREUSOT_SOURCES, (("CARGO_NET_OFFLINE", "true"),), setup_argvs=CREUSOT_SETUP),
    Scenario("creusot-performance-build", "creusot", ("cargo", "build", "--offline", "--release"), CREUSOT_SOURCES, (("CARGO_NET_OFFLINE", "true"),), setup_argvs=CREUSOT_SETUP),
    Scenario("creusot-mutation", "creusot", ("cargo", "creusot"), CREUSOT_MUTATION_SOURCES, (("CARGO_NET_OFFLINE", "true"),), setup_argvs=CREUSOT_SETUP),
    Scenario("creusot-cache-replay", "creusot", ("cargo", "creusot"), CREUSOT_SOURCES, (("CARGO_NET_OFFLINE", "true"),), setup_argvs=CREUSOT_SETUP),
    Scenario("creusot-reproduction", "creusot", ("cargo", "creusot"), CREUSOT_SOURCES, (("CARGO_NET_OFFLINE", "true"),), setup_argvs=CREUSOT_SETUP),
)


def _configuration(workspace: Path, worker_root: Path) -> ConfigurationVersionReference:
    lock_bytes = (workspace / "study/configuration/study-configuration-lock.json").read_bytes()
    (worker_root / "configuration-lock.bin").write_bytes(lock_bytes)
    return ConfigurationVersionReference(
        version="task4-real-tools-v2",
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
    return InputObjectRef(object_id=digest, role=f"probe-source:{source}", content_hash=Hash.from_hex(digest))


def prepare_task4_plans(workspace: Path, *, worker_identity: str) -> tuple[ExecutionPlan, ...]:
    worker_root = workspace / "study/real-tools/worker"
    worker_root.mkdir(parents=True, exist_ok=True)
    configuration = _configuration(workspace, worker_root)
    plans: list[ExecutionPlan] = []
    approvals: list[ApprovedPlan] = []
    plan_dir = worker_root / "plans"
    plan_dir.mkdir(parents=True, exist_ok=True)
    for scenario in SCENARIOS:
        inputs_by_source = {
            source: _input(workspace, worker_root, source) for source, _target in scenario.sources
        }
        mounts = tuple(
            MountPlan(source=inputs_by_source[source].object_id, target=f"/work/{target}", read_only=True)
            for source, target in scenario.sources
        )
        environment = dict(scenario.environment)
        setup_stages = tuple(
            ExecutionStage(
                stage_id=f"{scenario.scenario_id}-setup-{index}",
                argv=argv,
            )
            for index, argv in enumerate(scenario.setup_argvs, 1)
        )
        stage = ExecutionStage(
            stage_id=scenario.scenario_id,
            argv=scenario.argv,
            environment=environment,
            mounts=mounts,
        )
        stages = (*setup_stages, stage)
        digest = GNATPROVE_DIGEST if scenario.tool == "gnatprove" else CREUSOT_DIGEST
        plan_version = "v2" if scenario.tool == "gnatprove" else "v11"
        plan = ExecutionPlan.create(
            request_id=uuid5(NAMESPACE_URL, f"scbench-task4-{plan_version}-request:{scenario.scenario_id}"),
            worker_execution_id=WorkerExecutionId(uuid5(NAMESPACE_URL, f"scbench-task4-{plan_version}-worker:{scenario.scenario_id}")),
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
        approvals.append(
            ApprovedPlan(
                plan_hash=plan.plan_hash.hex,
                image_manifest_digest=digest,
                image_reference=IMAGE_REFERENCES[scenario.tool],
                stages=tuple(
                    ApprovedStage(
                        stage_id=item.stage_id,
                        argv=item.argv,
                        environment=item.environment,
                        mounts=item.mounts,
                    )
                    for item in stages
                ),
                timeout_seconds=scenario.timeout_seconds,
            )
        )
        payload = {
            "scenario_id": scenario.scenario_id,
            "tool": scenario.tool,
            "plan_hash": plan.plan_hash.hex,
            "execution_plan": plan.model_dump(mode="json"),
        }
        (plan_dir / f"{scenario.scenario_id}.json").write_bytes(canonical_payload_bytes(payload))
    policy = ApprovedLaunchPolicy(plans=tuple(approvals))
    (worker_root / "approved-plan-policy.json").write_bytes(canonical_payload_bytes(policy.model_dump(mode="json")))
    closure = {
        "schema_version": "task4-probe-plan-set-v1",
        "configuration_hash": configuration.content_hash.hex,
        "worker_identity": worker_identity,
        "policy_sha256": policy.policy_sha256,
        "plans": [
            {
                "scenario_id": scenario.scenario_id,
                "tool": scenario.tool,
                "plan_hash": plan.plan_hash.hex,
                "image_manifest_digest": plan.image_manifest_digest.hex,
                "input_hashes": [item.content_hash.hex for item in plan.input_objects],
            }
            for scenario, plan in zip(SCENARIOS, plans, strict=True)
        ],
    }
    closure_bytes = canonical_payload_bytes(closure)
    closure_hash = hashlib.sha256(closure_bytes).hexdigest()
    (worker_root / "plan-set.json").write_bytes(closure_bytes)
    (worker_root / f"plan-set.{closure_hash}.json").write_bytes(closure_bytes)
    return tuple(plans)


def _now() -> UtcInstant:
    value = datetime.now(UTC)
    return UtcInstant(value.replace(microsecond=(value.microsecond // 1000) * 1000))


def dispatch_task4_plans(workspace: Path, plans: tuple[ExecutionPlan, ...], settings: StudySettings) -> dict[str, object]:
    assert settings.worker_identity is not None
    assert settings.controller_identity is not None
    peer = AuthenticatedPeer(
        identity=settings.worker_identity,
        mechanism="mutual-tls",
        issuer_reference=str(settings.worker_ca_file),
        credential_rotation_reference="environment-managed-worker-certificate",
        revocation_policy_reference="system-and-configured-ca-policy",
    )
    transport = SocketWorkerTransport(lambda: open_authenticated_tls_socket(settings))
    sequence = int(time.time() * 1_000_000)
    results = []
    raw_root = workspace / "study/real-tools/worker-results"
    raw_root.mkdir(parents=True, exist_ok=True)
    scenarios = {item.scenario_id: item for item in SCENARIOS}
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
        response = transport.submit(
            SubmitRequest.from_plan_bytes(binding=binding, plan_bytes=plan.canonical_bytes()),
            peer,
        )
        sequence += 1
        evidence = transport.evidence(
            EvidenceRequest(binding=binding.model_copy(update={"request_sequence": sequence, "sent_at": _now()})),
            peer,
        )
        scenario_id = plan.stages[-1].stage_id
        scenario = scenarios[scenario_id]
        record = {
            "schema_version": "task4-worker-probe-result-v1",
            "scenario_id": scenario_id,
            "tool": scenario.tool,
            "plan_hash": plan.plan_hash.hex,
            "worker_execution_id": str(plan.worker_execution_id),
            "worker_identity": settings.worker_identity,
            "status": response.status.value,
            "evidence_manifest_hash": evidence.manifest.manifest_digest().hex,
            "evidence_manifest": evidence.manifest.model_dump(mode="json"),
        }
        payload = canonical_payload_bytes(record)
        digest = hashlib.sha256(payload).hexdigest()
        (raw_root / f"{scenario_id}.json").write_bytes(payload)
        (raw_root / f"{scenario_id}.{digest}.json").write_bytes(payload)
        results.append(record)
    summary = {
        "schema_version": "task4-worker-probe-summary-v1",
        "worker_identity": settings.worker_identity,
        "results": results,
        "counts": {
            status: sum(item["status"] == status for item in results)
            for status in (WorkerStatus.SUCCEEDED.value, WorkerStatus.FAILED.value, WorkerStatus.REFUSED.value)
        },
    }
    payload = canonical_payload_bytes(summary)
    digest = hashlib.sha256(payload).hexdigest()
    (raw_root / "summary.json").write_bytes(payload)
    (raw_root / f"summary.{digest}.json").write_bytes(payload)
    return summary


def load_prepared_plans(workspace: Path) -> tuple[ExecutionPlan, ...]:
    plans = []
    for scenario in SCENARIOS:
        decoded = json.loads((workspace / "study/real-tools/worker/plans" / f"{scenario.scenario_id}.json").read_bytes())
        plans.append(ExecutionPlan.model_validate(decoded["execution_plan"]))
    return tuple(plans)
