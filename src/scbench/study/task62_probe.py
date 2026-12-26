"""Immutable compiler regression and functional Track 2 worker plans."""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from scbench.adapters.gnatprove.parsers import parse_gnatprove_out
from scbench.config import CONFIGURATION_HASH_DOMAIN
from scbench.core import Hash, UtcInstant, canonical_payload_bytes, content_hash
from scbench.corpus.models import ConfigurationVersionReference
from scbench.run.models import ExecutionPlan, ExecutionStage, InputObjectRef, MountPlan, WorkerExecutionId
from scbench.study.runtime import StudySettings, open_authenticated_tls_socket
from scbench.study.task4_probe import CREUSOT_DIGEST, GNATPROVE_DIGEST
from scbench.study.task6_probe import CREUSOT_SETUP as BASE_CREUSOT_SETUP, VENDOR_FILES, WHY3_CONFIG
from scbench.worker.approved_launcher import ApprovedLaunchPolicy, ApprovedPlan, ApprovedStage
from scbench.worker.models import EvidenceRequest, RequestBinding, SubmitRequest, WorkerStatus
from scbench.worker.service import AuthenticatedPeer
from scbench.worker.transport import SocketWorkerTransport

ROOT = Path("study/corpus-evidence/task6.2-track2")
TRACK2 = (
    "T2-LIST-REVERSE", "T2-BST-INSERT", "T2-MUTATE-WHILE-ITERATING",
    "T2-RETURN-MUTABLE-REFERENCE", "T2-DOUBLY-LINKED-LIST",
)
TRACK1 = ("T1-BINARY-SEARCH", "T1-INSERTION-SORT", "T1-BINARY-HEAP", "T1-EUCLIDEAN-GCD")
COMPILER_DIGEST = "74536bfa86727865acf251d6a02a891d1cffd1cc356963367ceef7026eea6829"
IMAGE_REFERENCES = {
    "gnatprove": f"localhost/scbench-gnatprove@sha256:{GNATPROVE_DIGEST}",
    "creusot": f"localhost/scbench-creusot@sha256:{CREUSOT_DIGEST}",
    "ada-compiler": f"localhost/scbench-ada-compiler@sha256:{COMPILER_DIGEST}",
}
CREUSOT_SETUP = (
    *BASE_CREUSOT_SETUP,
    ("python3", "-c", "import json;p='/work/why3find.json';d=json.load(open(p));d.update(time=30.0,depth=15);open(p,'w').write(json.dumps(d,sort_keys=True,separators=(',',':'))+'\\n')"),
)
MUTANTS = {
    "T2-LIST-REVERSE": {"LR-2": {"creusot": "negative-mutants/creusot/LR-2/lib.rs"}, "LR-3": {"creusot": "negative-mutants/creusot/LR-3/lib.rs"}},
    "T2-BST-INSERT": {
        "BI-2": {"creusot": "negative-mutants/creusot/BI-2/lib.rs"},
        "BI-3": {"creusot": "negative-mutants/creusot/BI-3/lib.rs"},
    },
    "T2-MUTATE-WHILE-ITERATING": {"MWI-2": {"creusot": "negative-mutants/creusot/MWI-2/lib.rs"}, "MWI-3": {"creusot": "negative-mutants/creusot/MWI-3/lib.rs"}},
    "T2-RETURN-MUTABLE-REFERENCE": {"RMR-2": {"creusot": "negative-mutants/creusot/RMR-2/lib.rs"}, "RMR-3": {"creusot": "negative-mutants/creusot/RMR-3/lib.rs"}},
    "T2-DOUBLY-LINKED-LIST": {},
}
EXPRESSIBLE = {
    "T2-LIST-REVERSE": {"creusot"},
    "T2-BST-INSERT": {"creusot"},
    "T2-MUTATE-WHILE-ITERATING": {"creusot"},
    "T2-RETURN-MUTABLE-REFERENCE": {"creusot"},
    "T2-DOUBLY-LINKED-LIST": set(),
}


@dataclass(frozen=True)
class Scenario:
    scenario_id: str
    task_id: str
    tool: str
    operation: str
    expected: str
    argv: tuple[str, ...]
    sources: tuple[tuple[str, str], ...]
    setup_argvs: tuple[tuple[str, ...], ...] = ()
    environment: tuple[tuple[str, str], ...] = ()
    clause: str | None = None
    timeout_seconds: int = 900


def _slug(task_id: str) -> str:
    return task_id.lower().replace("-", "_")


def _unit(task_id: str) -> str:
    return "p_" + "_".join(part.lower() for part in task_id.split("-")[1:])


def _spark_sources(track: str, task_id: str) -> tuple[tuple[str, str], ...]:
    root = f"study/corpus/{track}/{task_id}"
    slug, unit = _slug(task_id), _unit(task_id)
    if task_id == "T1-BINARY-SEARCH":
        return (
            (f"{root}/spark/{slug}.gpr", f"{slug}.gpr"),
            (f"{root}/spark/src/binary_search.ads", "src/binary_search.ads"),
            (f"{root}/spark/src/binary_search.adb", "src/binary_search.adb"),
            (f"{root}/spark/src/driver.adb", "src/driver.adb"),
            (f"{root}/spark/src/vector_checks.adb", "src/vector_checks.adb"),
        )
    return (
        (f"{root}/spark/{slug}.gpr", f"{slug}.gpr"),
        (f"{root}/spark/src/{unit}.ads", f"src/{unit}.ads"),
        (f"{root}/spark/src/{unit}.adb", f"src/{unit}.adb"),
        (f"{root}/spark/src/vector_checks.adb", "src/vector_checks.adb"),
    )


def _creusot_sources(task_id: str) -> tuple[tuple[str, str], ...]:
    root = f"study/corpus/track2/{task_id}"
    return (
        (f"{root}/creusot/Cargo.toml", "Cargo.toml"),
        (f"{root}/creusot/src/lib.rs", "src/lib.rs"),
        (f"{root}/creusot/src/main.rs", "src/main.rs"),
        *((f"{root}/creusot/{path}", path) for path in VENDOR_FILES),
    )


def scenarios() -> tuple[Scenario, ...]:
    result: list[Scenario] = []
    for task_id in TRACK1:
        sources = _spark_sources("track1", task_id)
        slug = _slug(task_id)
        frozen = task_id == "T1-BINARY-SEARCH"
        executable = "/work/bin/vector_checks" if frozen else "/work/obj/vector_checks"
        # The Task 5 project file is frozen and declares no Main, so the main
        # unit is named on the command line instead of editing the project.
        build = ("gprbuild", "-p", "-P", f"/work/{slug}.gpr", *(("vector_checks.adb",) if frozen else ()))
        result.append(Scenario(
            f"{task_id}-ada-compiler-vectors", task_id, "ada-compiler", "compiler-regression-vectors", "pass",
            (executable,), sources, (build,),
        ))
    for task_id in TRACK2:
        slug, unit = _slug(task_id), _unit(task_id)
        spark = _spark_sources("track2", task_id)
        creusot = _creusot_sources(task_id)
        for tool in ("gnatprove", "creusot"):
            sources = spark if tool == "gnatprove" else creusot
            argv = ("gnatprove", "-P", f"{slug}.gpr", "--level=1", "--prover=cvc5,z3", "--timeout=10", "--output=brief") if tool == "gnatprove" else ("cargo", "creusot")
            setup = () if tool == "gnatprove" else CREUSOT_SETUP
            env = () if tool == "gnatprove" else (("CARGO_NET_OFFLINE", "true"), ("WHY3CONFIG", WHY3_CONFIG))
            expected = "pass" if tool in EXPRESSIBLE[task_id] else "expressibility-rejection"
            result.append(Scenario(f"{task_id}-{tool}-proof", task_id, tool, "automatic-functional-proof" if expected == "pass" else "construct-expressibility-probe", expected, argv, sources, setup, env))
            if expected == "pass" and tool == "creusot":
                result.append(Scenario(
                    f"{task_id}-creusot-vectors", task_id, tool, "shared-executable-vectors", "pass",
                    (f"/work/target/release/{task_id.lower()}-driver",), sources,
                    (*CREUSOT_SETUP, ("cargo", "build", "--offline", "--release", "--no-default-features", "--features", "executable")), env,
                ))
            if expected == "pass" and tool == "gnatprove":
                result.append(Scenario(
                    f"{task_id}-ada-compiler-vectors", task_id, "ada-compiler", "shared-executable-vectors", "pass",
                    ("/work/obj/vector_checks",), spark, (("gprbuild", "-p", "-P", f"/work/{slug}.gpr"),),
                ))
        for clause, tools in MUTANTS[task_id].items():
            for tool, relative in tools.items():
                if tool == "gnatprove":
                    sources = tuple((f"study/corpus/track2/{task_id}/{relative}", f"src/{unit}.adb") if target == f"src/{unit}.adb" else (source, target) for source, target in spark)
                    result.append(Scenario(f"{task_id}-gnatprove-mutant-{clause}", task_id, tool, "cold-negative-mutant", "reject", ("gnatprove", "-P", f"{slug}.gpr", "--level=1", "--prover=cvc5,z3", "--timeout=10", "--output=brief"), sources, clause=clause))
                else:
                    sources = tuple((f"study/corpus/track2/{task_id}/{relative}", "src/lib.rs") if target == "src/lib.rs" else (source, target) for source, target in creusot)
                    result.append(Scenario(f"{task_id}-creusot-mutant-{clause}", task_id, tool, "cold-negative-mutant", "reject", ("cargo", "creusot"), sources, CREUSOT_SETUP, (("CARGO_NET_OFFLINE", "true"), ("WHY3CONFIG", WHY3_CONFIG)), clause))
    return tuple(result)


SCENARIOS = scenarios()


def _configuration(workspace: Path, worker_root: Path) -> ConfigurationVersionReference:
    payload = (workspace / "study/configuration/study-configuration-lock.json").read_bytes()
    (worker_root / "configuration-lock.bin").write_bytes(payload)
    return ConfigurationVersionReference(version="task6.2-functional-track2-v1", content_hash=Hash.from_hex(content_hash(CONFIGURATION_HASH_DOMAIN, payload)))


def _input(workspace: Path, worker_root: Path, source: str) -> InputObjectRef:
    payload = (workspace / source).read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    destination = worker_root / "objects/inputs" / digest
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(payload)
    return InputObjectRef(object_id=digest, role=f"task6.2-source:{source}", content_hash=Hash.from_hex(digest))


def prepare_plans(workspace: Path, *, worker_identity: str) -> tuple[ExecutionPlan, ...]:
    worker_root = workspace / "study/real-tools/worker"
    plan_root = workspace / ROOT / "worker-plans"
    plan_root.mkdir(parents=True, exist_ok=True)
    configuration = _configuration(workspace, worker_root)
    plans: list[ExecutionPlan] = []
    approvals: list[ApprovedPlan] = []
    for scenario in SCENARIOS:
        inputs = {source: _input(workspace, worker_root, source) for source, _ in scenario.sources}
        mounts = tuple(MountPlan(source=inputs[source].object_id, target=f"/work/{target}", read_only=True) for source, target in scenario.sources)
        setup = tuple(ExecutionStage(stage_id=f"{scenario.scenario_id}-setup-{index}", argv=argv) for index, argv in enumerate(scenario.setup_argvs, 1))
        environment = dict(scenario.environment)
        final = ExecutionStage(stage_id=scenario.scenario_id, argv=scenario.argv, environment=environment, mounts=mounts)
        stages = (*setup, final)
        digest = {"gnatprove": GNATPROVE_DIGEST, "creusot": CREUSOT_DIGEST, "ada-compiler": COMPILER_DIGEST}[scenario.tool]
        identity = f"scbench-task6.2-v13:{scenario.scenario_id}"
        plan = ExecutionPlan.create(
            request_id=uuid5(NAMESPACE_URL, identity + ":request"), worker_execution_id=WorkerExecutionId(uuid5(NAMESPACE_URL, identity + ":worker")),
            assigned_worker_identity=worker_identity, configuration=configuration, platform="linux/arm64", image_manifest_digest=Hash.from_hex(digest),
            input_objects=tuple(sorted(inputs.values(), key=lambda item: item.object_id)), stages=stages, tracer="none", network_allowed=False,
            environment_allowlist=frozenset(environment),
        )
        plans.append(plan)
        approvals.append(ApprovedPlan(plan_hash=plan.plan_hash.hex, image_manifest_digest=digest, image_reference=IMAGE_REFERENCES[scenario.tool], stages=tuple(ApprovedStage(stage_id=stage.stage_id, argv=stage.argv, environment=stage.environment, mounts=stage.mounts) for stage in stages), timeout_seconds=scenario.timeout_seconds))
        document = {"scenario_id": scenario.scenario_id, "task_id": scenario.task_id, "tool": scenario.tool, "operation": scenario.operation, "expected": scenario.expected, "clause": scenario.clause, "plan_hash": plan.plan_hash.hex, "execution_plan": plan.model_dump(mode="json")}
        payload = canonical_payload_bytes(document)
        (plan_root / f"{scenario.scenario_id}.json").write_bytes(payload)
        (plan_root / f"{scenario.scenario_id}.{plan.plan_hash.hex}.json").write_bytes(payload)
    policy = ApprovedLaunchPolicy(plans=tuple(approvals))
    policy_bytes = canonical_payload_bytes(policy.model_dump(mode="json"))
    (worker_root / "approved-plan-policy.json").write_bytes(policy_bytes)
    (workspace / ROOT / "approved-plan-policy.json").write_bytes(policy_bytes)
    closure = {"schema_version": "task6.2-track2-plan-set-v1", "configuration_hash": configuration.content_hash.hex, "worker_identity": worker_identity, "policy_sha256": policy.policy_sha256, "plans": [{"scenario_id": s.scenario_id, "task_id": s.task_id, "tool": s.tool, "operation": s.operation, "expected": s.expected, "clause": s.clause, "plan_hash": p.plan_hash.hex, "image_manifest_digest": p.image_manifest_digest.hex, "input_hashes": [item.content_hash.hex for item in p.input_objects]} for s, p in zip(SCENARIOS, plans, strict=True)]}
    payload = canonical_payload_bytes(closure)
    digest = hashlib.sha256(payload).hexdigest()
    (workspace / ROOT / "plan-set.json").write_bytes(payload)
    (workspace / ROOT / f"plan-set.{digest}.json").write_bytes(payload)
    return tuple(plans)


def _now() -> UtcInstant:
    value = datetime.now(UTC)
    return UtcInstant(value.replace(microsecond=(value.microsecond // 1000) * 1000))


def dispatch_plans(workspace: Path, plans: tuple[ExecutionPlan, ...], settings: StudySettings) -> dict[str, object]:
    assert settings.worker_identity and settings.controller_identity
    peer = AuthenticatedPeer(identity=settings.worker_identity, mechanism="mutual-tls", issuer_reference=str(settings.worker_ca_file), credential_rotation_reference="environment-managed-worker-certificate", revocation_policy_reference="system-and-configured-ca-policy")
    def worker_socket():
        connection = open_authenticated_tls_socket(settings)
        connection.settimeout(1200)
        return connection
    transport = SocketWorkerTransport(worker_socket)
    sequence = int(time.time() * 1_000_000)
    result_root = workspace / ROOT / "worker-results"
    result_root.mkdir(parents=True, exist_ok=True)
    by_id = {scenario.scenario_id: scenario for scenario in SCENARIOS}
    records = []
    for plan in plans:
        sequence += 1
        binding = RequestBinding(controller_identity=settings.controller_identity, worker_identity=settings.worker_identity, worker_execution_id=plan.worker_execution_id, plan_hash=plan.plan_hash, request_sequence=sequence, sent_at=_now())
        response = transport.submit(SubmitRequest.from_plan_bytes(binding=binding, plan_bytes=plan.canonical_bytes()), peer)
        sequence += 1
        evidence = transport.evidence(EvidenceRequest(binding=binding.model_copy(update={"request_sequence": sequence, "sent_at": _now()})), peer)
        scenario = by_id[plan.stages[-1].stage_id]
        record = {"schema_version": "task6.2-track2-result-v1", "scenario_id": scenario.scenario_id, "task_id": scenario.task_id, "tool": scenario.tool, "operation": scenario.operation, "expected": scenario.expected, "clause": scenario.clause, "plan_hash": plan.plan_hash.hex, "worker_execution_id": str(plan.worker_execution_id), "worker_identity": settings.worker_identity, "status": response.status.value, "evidence_manifest_hash": evidence.manifest.manifest_digest().hex, "evidence_manifest": evidence.manifest.model_dump(mode="json")}
        payload = canonical_payload_bytes(record)
        digest = hashlib.sha256(payload).hexdigest()
        (result_root / f"{scenario.scenario_id}.json").write_bytes(payload)
        (result_root / f"{scenario.scenario_id}.{digest}.json").write_bytes(payload)
        records.append(record)
    summary = {"schema_version": "task6.2-track2-summary-v1", "worker_identity": settings.worker_identity, "results": records, "counts": {status: sum(item["status"] == status for item in records) for status in (WorkerStatus.SUCCEEDED.value, WorkerStatus.FAILED.value, WorkerStatus.REFUSED.value)}}
    payload = canonical_payload_bytes(summary)
    digest = hashlib.sha256(payload).hexdigest()
    (result_root / "summary.json").write_bytes(payload)
    (result_root / f"summary.{digest}.json").write_bytes(payload)
    return summary


def evaluate_results(workspace: Path) -> dict[str, object]:
    result_root = workspace / ROOT / "worker-results"
    object_root = workspace / "study/real-tools/worker/objects/sha256"
    outcomes = []
    failure_markers = ("might fail", "not proved", "unproved", "unsolved goals", "verification failed", "error:")
    for scenario in SCENARIOS:
        result = json.loads((result_root / f"{scenario.scenario_id}.json").read_bytes())
        output = b"\n".join((object_root / item["content_hash"]["hex"]).read_bytes() for item in result["evidence_manifest"]["output_objects"] if item["role"] in {"process-stdout", "process-stderr"}).decode("utf-8", errors="replace")
        lowered = output.lower()
        parsed = None
        if scenario.tool == "gnatprove":
            summaries = [item for item in result["evidence_manifest"]["output_objects"] if item["role"].endswith("gnatprove.out")]
            if len(summaries) == 1:
                parsed = parse_gnatprove_out((object_root / summaries[0]["content_hash"]["hex"]).read_bytes(), artifact="gnatprove.out")
        strict_gnat_success = parsed is not None and parsed.summary_total_checks is not None and parsed.summary_unproved_checks == 0 and parsed.summary_justified_checks == 0 and not parsed.issues
        strict_gnat_reject = parsed is not None and parsed.summary_unproved_checks is not None and parsed.summary_unproved_checks > 0
        if scenario.expected == "pass":
            passed = result["status"] == "succeeded" and (strict_gnat_success if scenario.tool == "gnatprove" else not any(marker in lowered for marker in failure_markers))
            disposition = "passed" if passed else "failed"
        elif scenario.expected == "reject":
            passed = result["status"] in {"failed", "succeeded"} and (strict_gnat_reject if scenario.tool == "gnatprove" else any(marker in lowered for marker in failure_markers))
            disposition = "rejected-at-expected-check" if passed else "unexpected-mutant-outcome"
        else:
            construct_markers = ("unsupported", "not allowed in spark", "cannot be used in spark", "permission", "borrow", "refcell", "rc<", "not have a contract", "could not resolve", "error:")
            passed = result["status"] in {"failed", "succeeded"} and any(marker in lowered for marker in construct_markers)
            disposition = "evidence-backed-not-expressible" if passed else "unexpected-probe-outcome"
        outcomes.append({"scenario_id": scenario.scenario_id, "task_id": scenario.task_id, "tool": scenario.tool, "operation": scenario.operation, "expected": scenario.expected, "clause": scenario.clause, "passed": passed, "disposition": disposition, "result_ref": f"{ROOT.as_posix()}/worker-results/{scenario.scenario_id}.json", "result_sha256": hashlib.sha256((result_root / f"{scenario.scenario_id}.json").read_bytes()).hexdigest(), "output_sha256": hashlib.sha256(output.encode()).hexdigest()})
    evaluation = {"schema_version": "task6.2-track2-evaluation-v1", "approved": all(item["passed"] for item in outcomes), "compiler_image_manifest_digest": f"sha256:{COMPILER_DIGEST}", "release_lock_ref": "study/releases/compiler-release-lock.json", "outcomes": outcomes}
    payload = canonical_payload_bytes(evaluation)
    digest = hashlib.sha256(payload).hexdigest()
    (workspace / ROOT / "evaluation.json").write_bytes(payload)
    (workspace / ROOT / f"evaluation.{digest}.json").write_bytes(payload)
    return evaluation
