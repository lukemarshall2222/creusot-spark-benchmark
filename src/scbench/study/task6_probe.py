"""Prepare and dispatch immutable positive Task 6 corpus worker plans.

Task 6 probes only reference proofs, executable builds, and shared vectors. The
full cold negative-mutant sweep belongs to Task 7; mutant sources and hashes are
validated here but are not swept.
"""

from __future__ import annotations

import hashlib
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
from scbench.study.corpus import BASE_TASKS, task_root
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

TASK_IDS = tuple(task_id for task_id in BASE_TASKS if task_id != "T1-BINARY-SEARCH" and not task_id.startswith("T7-"))
WHY3_CONFIG = "/work/why3.conf"
WHY3_DETECT = ("why3", "-C", WHY3_CONFIG, "config", "detect")
WHY3FIND_RESET = (
    "/usr/bin/env", f"WHY3CONFIG={WHY3_CONFIG}",
    "why3find", "config", "--reset",
    "--prover", "cvc5,z3",
    "--no-autoload", "--no-autodetect", "--no-downloaded",
    "-j", "1",
)
WHY3FIND_FINALIZE = (
    "python3", "-c",
    (
        "import json; p='/work/why3find.json'; d=json.load(open(p)); "
        "d.update(packages=['creusot'], tactics=['compute_specified','split_vc'], "
        "depth=6, warnoff=['unused_variable','axiom_abstract']); "
        "open(p,'w').write(json.dumps(d,sort_keys=True,separators=(',',':'))+'\\n')"
    ),
)
CREUSOT_SETUP = (
    ("/bin/cp", "-a", "/opt/scbench/src/creusot/creusot-std/src", "/work/vendor/creusot-std/src"),
    ("/bin/cp", "-a", "/opt/scbench/src/creusot/creusot-std-proc/src", "/work/vendor/creusot-std-proc/src"),
    ("/bin/cp", "-a", "/opt/scbench/src/creusot/pearlite-syn/src", "/work/vendor/pearlite-syn/src"),
    ("/bin/rm", "-f", "/work/why3find.json", WHY3_CONFIG),
    WHY3_DETECT,
    WHY3FIND_RESET,
    WHY3FIND_FINALIZE,
)
VENDOR_FILES = (
    "vendor/creusot-std/Cargo.toml", "vendor/creusot-std-proc/Cargo.toml",
    "vendor/pearlite-syn/Cargo.toml", "vendor/uuid/Cargo.toml", "vendor/uuid/src/lib.rs",
)


@dataclass(frozen=True)
class Scenario:
    scenario_id: str
    task_id: str
    tool: str
    operation: str
    argv: tuple[str, ...]
    sources: tuple[tuple[str, str], ...]
    setup_argvs: tuple[tuple[str, ...], ...] = ()
    environment: tuple[tuple[str, str], ...] = ()
    timeout_seconds: int = 600


def _root(task_id: str) -> str:
    return task_root(Path("study/corpus"), task_id).as_posix()


def _slug(task_id: str) -> str:
    return task_id.lower().replace("-", "_")


def _unit(task_id: str) -> str:
    return "p_" + "_".join(part.lower() for part in task_id.split("-")[1:])


def _scenarios() -> tuple[Scenario, ...]:
    values: list[Scenario] = []
    for task_id in TASK_IDS:
        root = _root(task_id)
        slug = _slug(task_id)
        unit = _unit(task_id)
        spark = (
            (f"{root}/spark/{slug}.gpr", f"{slug}.gpr"),
            (f"{root}/spark/src/{unit}.ads", f"src/{unit}.ads"),
            (f"{root}/spark/src/{unit}.adb", f"src/{unit}.adb"),
            (f"{root}/spark/src/vector_checks.adb", "src/vector_checks.adb"),
        )
        creusot = (
            (f"{root}/creusot/Cargo.toml", "Cargo.toml"),
            (f"{root}/creusot/src/lib.rs", "src/lib.rs"),
            (f"{root}/creusot/src/main.rs", "src/main.rs"),
            *((f"{root}/creusot/{path}", path) for path in VENDOR_FILES),
        )
        values.append(Scenario(
            f"{task_id}-gnatprove-proof", task_id, "gnatprove", "automatic-proof-and-vector-assertions",
            ("gnatprove", "-P", f"{slug}.gpr", "--level=0", "--prover=cvc5", "--timeout=20", "--output=brief"), spark,
        ))
        values.append(Scenario(
            f"{task_id}-creusot-proof", task_id, "creusot", "automatic-proof",
            ("cargo", "creusot"), creusot, CREUSOT_SETUP,
            (("CARGO_NET_OFFLINE", "true"), ("WHY3CONFIG", WHY3_CONFIG)),
        ))
        values.append(Scenario(
            f"{task_id}-creusot-build-vectors", task_id, "creusot", "real-build-and-vector-driver",
            (f"/work/target/release/{task_id.lower()}-driver",), creusot,
            (*CREUSOT_SETUP, ("cargo", "build", "--offline", "--release", "--no-default-features", "--features", "executable")),
            (("CARGO_NET_OFFLINE", "true"), ("WHY3CONFIG", WHY3_CONFIG)),
        ))
    return tuple(values)


SCENARIOS = _scenarios()


def _configuration(workspace: Path, worker_root: Path) -> ConfigurationVersionReference:
    payload = (workspace / "study/configuration/study-configuration-lock.json").read_bytes()
    (worker_root / "configuration-lock.bin").write_bytes(payload)
    return ConfigurationVersionReference(
        version="task6-corpus-positive-v1",
        content_hash=Hash.from_hex(content_hash(CONFIGURATION_HASH_DOMAIN, payload)),
    )


def _input(workspace: Path, worker_root: Path, source: str) -> InputObjectRef:
    payload = (workspace / source).read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    destination = worker_root / "objects/inputs" / digest
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(payload)
    return InputObjectRef(object_id=digest, role=f"task6-source:{source}", content_hash=Hash.from_hex(digest))


def prepare_task6_plans(
    workspace: Path,
    *,
    worker_identity: str,
    worker_root: Path | None = None,
) -> tuple[ExecutionPlan, ...]:
    worker_root = worker_root or workspace / "study/corpus-evidence/worker"
    worker_root.mkdir(parents=True, exist_ok=True)
    configuration = _configuration(workspace, worker_root)
    plans: list[ExecutionPlan] = []
    approvals: list[ApprovedPlan] = []
    plan_dir = worker_root / "plans"
    plan_dir.mkdir(parents=True, exist_ok=True)
    for scenario in SCENARIOS:
        inputs = {source: _input(workspace, worker_root, source) for source, _ in scenario.sources}
        mounts = tuple(MountPlan(source=inputs[source].object_id, target=f"/work/{target}", read_only=True) for source, target in scenario.sources)
        environment = dict(scenario.environment)
        setup = tuple(ExecutionStage(stage_id=f"{scenario.scenario_id}-setup-{index}", argv=argv) for index, argv in enumerate(scenario.setup_argvs, 1))
        final = ExecutionStage(stage_id=scenario.scenario_id, argv=scenario.argv, environment=environment, mounts=mounts)
        stages = (*setup, final)
        digest = GNATPROVE_DIGEST if scenario.tool == "gnatprove" else CREUSOT_DIGEST
        plan = ExecutionPlan.create(
            request_id=uuid5(NAMESPACE_URL, f"scbench-task6-positive-v6-request:{scenario.scenario_id}"),
            worker_execution_id=WorkerExecutionId(uuid5(NAMESPACE_URL, f"scbench-task6-positive-v6-worker:{scenario.scenario_id}")),
            assigned_worker_identity=worker_identity,
            configuration=configuration,
            platform="linux/arm64",
            image_manifest_digest=Hash.from_hex(digest),
            input_objects=tuple(sorted(inputs.values(), key=lambda item: item.object_id)),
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
            stages=tuple(ApprovedStage(stage_id=stage.stage_id, argv=stage.argv, environment=stage.environment, mounts=stage.mounts) for stage in stages),
            timeout_seconds=scenario.timeout_seconds,
        ))
        document = {"scenario_id": scenario.scenario_id, "task_id": scenario.task_id, "tool": scenario.tool, "operation": scenario.operation, "plan_hash": plan.plan_hash.hex, "execution_plan": plan.model_dump(mode="json")}
        payload = canonical_payload_bytes(document)
        (plan_dir / f"{scenario.scenario_id}.json").write_bytes(payload)
        (plan_dir / f"{scenario.scenario_id}.{plan.plan_hash.hex}.json").write_bytes(payload)
    policy = ApprovedLaunchPolicy(plans=tuple(approvals))
    (worker_root / "approved-plan-policy.json").write_bytes(canonical_payload_bytes(policy.model_dump(mode="json")))
    closure = {"schema_version": "task6-positive-plan-set-v1", "configuration_hash": configuration.content_hash.hex, "worker_identity": worker_identity, "policy_sha256": policy.policy_sha256, "plans": [{"scenario_id": scenario.scenario_id, "task_id": scenario.task_id, "tool": scenario.tool, "operation": scenario.operation, "plan_hash": plan.plan_hash.hex, "image_manifest_digest": plan.image_manifest_digest.hex, "input_hashes": [item.content_hash.hex for item in plan.input_objects]} for scenario, plan in zip(SCENARIOS, plans, strict=True)]}
    payload = canonical_payload_bytes(closure)
    digest = hashlib.sha256(payload).hexdigest()
    (worker_root / "plan-set.json").write_bytes(payload)
    (worker_root / f"plan-set.{digest}.json").write_bytes(payload)
    return tuple(plans)


def _now() -> UtcInstant:
    value = datetime.now(UTC)
    return UtcInstant(value.replace(microsecond=(value.microsecond // 1000) * 1000))


def dispatch_task6_plans(workspace: Path, plans: tuple[ExecutionPlan, ...], settings: StudySettings) -> dict[str, object]:
    assert settings.worker_identity and settings.controller_identity
    peer = AuthenticatedPeer(identity=settings.worker_identity, mechanism="mutual-tls", issuer_reference=str(settings.worker_ca_file), credential_rotation_reference="environment-managed-worker-certificate", revocation_policy_reference="system-and-configured-ca-policy")
    transport = SocketWorkerTransport(lambda: open_authenticated_tls_socket(settings))
    sequence = int(time.time() * 1_000_000)
    root = workspace / "study/corpus-evidence/worker-results"
    root.mkdir(parents=True, exist_ok=True)
    by_id = {scenario.scenario_id: scenario for scenario in SCENARIOS}
    results = []
    for plan in plans:
        sequence += 1
        binding = RequestBinding(controller_identity=settings.controller_identity, worker_identity=settings.worker_identity, worker_execution_id=plan.worker_execution_id, plan_hash=plan.plan_hash, request_sequence=sequence, sent_at=_now())
        response = transport.submit(SubmitRequest.from_plan_bytes(binding=binding, plan_bytes=plan.canonical_bytes()), peer)
        sequence += 1
        evidence = transport.evidence(EvidenceRequest(binding=binding.model_copy(update={"request_sequence": sequence, "sent_at": _now()})), peer)
        scenario = by_id[plan.stages[-1].stage_id]
        record = {"schema_version": "task6-worker-positive-result-v1", "scenario_id": scenario.scenario_id, "task_id": scenario.task_id, "tool": scenario.tool, "operation": scenario.operation, "plan_hash": plan.plan_hash.hex, "worker_execution_id": str(plan.worker_execution_id), "worker_identity": settings.worker_identity, "status": response.status.value, "evidence_manifest_hash": evidence.manifest.manifest_digest().hex, "evidence_manifest": evidence.manifest.model_dump(mode="json")}
        payload = canonical_payload_bytes(record)
        digest = hashlib.sha256(payload).hexdigest()
        (root / f"{scenario.scenario_id}.json").write_bytes(payload)
        (root / f"{scenario.scenario_id}.{digest}.json").write_bytes(payload)
        results.append(record)
    summary = {"schema_version": "task6-worker-positive-summary-v1", "worker_identity": settings.worker_identity, "results": results, "counts": {status: sum(item["status"] == status for item in results) for status in (WorkerStatus.SUCCEEDED.value, WorkerStatus.FAILED.value, WorkerStatus.REFUSED.value)}}
    payload = canonical_payload_bytes(summary)
    digest = hashlib.sha256(payload).hexdigest()
    (root / "summary.json").write_bytes(payload)
    (root / f"summary.{digest}.json").write_bytes(payload)
    return summary
