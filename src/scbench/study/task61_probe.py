"""Targeted immutable worker plans for functional Track 1 Task 6.1 evidence."""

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
from scbench.run.models import (
    ExecutionPlan,
    ExecutionStage,
    InputObjectRef,
    MountPlan,
    WorkerExecutionId,
)
from scbench.study.corpus import canonical_hash, validate_task
from scbench.study.runtime import StudySettings, open_authenticated_tls_socket
from scbench.study.task4_probe import CREUSOT_DIGEST, GNATPROVE_DIGEST, IMAGE_REFERENCES
from scbench.study.task6_probe import CREUSOT_SETUP as BASE_CREUSOT_SETUP
from scbench.study.task6_probe import VENDOR_FILES, WHY3_CONFIG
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

TASK_IDS = ("T1-INSERTION-SORT", "T1-BINARY-HEAP", "T1-EUCLIDEAN-GCD")
ROOT = Path("study/corpus-evidence/task6.1-track1")
CREUSOT_TUNING = (
    "python3", "-c",
    (
        "import json; p='/work/why3find.json'; d=json.load(open(p)); "
        "d.update(time=10.0, depth=10); "
        "open(p,'w').write(json.dumps(d,sort_keys=True,separators=(',',':'))+'\\n')"
    ),
)
CREUSOT_SETUP = (*BASE_CREUSOT_SETUP, CREUSOT_TUNING)
MUTANTS = {
    "T1-INSERTION-SORT": {
        "IS-3": {"gnatprove": "negative-mutants/gnatprove/IS-2/t1_insertion_sort.adb", "creusot": "negative-mutants/creusot/IS-2/lib.rs"},
        "IS-4": {"gnatprove": "negative-mutants/gnatprove/IS-3/t1_insertion_sort.adb", "creusot": "negative-mutants/creusot/IS-3/lib.rs"},
    },
    "T1-BINARY-HEAP": {
        "BH-3": {"gnatprove": "negative-mutants/gnatprove/BH-2/t1_binary_heap.adb", "creusot": "negative-mutants/creusot/BH-2/lib.rs"},
        "BH-4": {"gnatprove": "negative-mutants/gnatprove/BH-3/t1_binary_heap.adb", "creusot": "negative-mutants/creusot/BH-3/lib.rs"},
        "BH-5": {"gnatprove": "negative-mutants/gnatprove/BH-5/t1_binary_heap.adb", "creusot": "negative-mutants/creusot/BH-5/lib.rs"},
    },
    "T1-EUCLIDEAN-GCD": {
        "EG-2": {"gnatprove": "negative-mutants/gnatprove/EG-2/t1_euclidean_gcd.adb", "creusot": "negative-mutants/creusot/EG-2/lib.rs"},
        "EG-3": {"gnatprove": "negative-mutants/gnatprove/EG-3/t1_euclidean_gcd.adb", "creusot": "negative-mutants/creusot/EG-3/lib.rs"},
    },
}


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
    expected_clause: str | None = None
    expected_check: str | None = None
    timeout_seconds: int = 600


def _slug(task_id: str) -> str:
    return task_id.lower().replace("-", "_")


def _unit(task_id: str) -> str:
    return "p_" + "_".join(part.lower() for part in task_id.split("-")[1:])


def _task_root(task_id: str) -> str:
    return f"study/corpus/track1/{task_id}"


def scenarios() -> tuple[Scenario, ...]:
    result: list[Scenario] = []
    for task_id in TASK_IDS:
        root = _task_root(task_id)
        slug = _slug(task_id)
        unit = _unit(task_id)
        spark_sources = (
            (f"{root}/spark/{slug}.gpr", f"{slug}.gpr"),
            (f"{root}/spark/src/{unit}.ads", f"src/{unit}.ads"),
            (f"{root}/spark/src/{unit}.adb", f"src/{unit}.adb"),
            (f"{root}/spark/src/vector_checks.adb", "src/vector_checks.adb"),
        )
        creusot_sources = (
            (f"{root}/creusot/Cargo.toml", "Cargo.toml"),
            (f"{root}/creusot/src/lib.rs", "src/lib.rs"),
            (f"{root}/creusot/src/main.rs", "src/main.rs"),
            *((f"{root}/creusot/{path}", path) for path in VENDOR_FILES),
        )
        result.extend((
            Scenario(
                f"{task_id}-gnatprove-proof-vectors", task_id, "gnatprove",
                "automatic-functional-proof-and-vector-assertions",
                ("gnatprove", "-P", f"{slug}.gpr", "--level=1", "--prover=cvc5,z3", "--timeout=10", "--output=brief"),
                spark_sources,
            ),
            Scenario(
                f"{task_id}-creusot-proof", task_id, "creusot", "automatic-functional-proof",
                ("cargo", "creusot"), creusot_sources, CREUSOT_SETUP,
                (("CARGO_NET_OFFLINE", "true"), ("WHY3CONFIG", WHY3_CONFIG)),
            ),
            Scenario(
                f"{task_id}-creusot-vectors", task_id, "creusot", "shared-executable-vectors",
                (f"/work/target/release/{task_id.lower()}-driver",), creusot_sources,
                (*CREUSOT_SETUP, ("cargo", "build", "--offline", "--release", "--no-default-features", "--features", "executable")),
                (("CARGO_NET_OFFLINE", "true"), ("WHY3CONFIG", WHY3_CONFIG)),
            ),
        ))
        for clause, tools in MUTANTS[task_id].items():
            for tool, mutant_relative in tools.items():
                if tool == "gnatprove":
                    sources = tuple(
                        (f"{root}/{mutant_relative}", f"src/{unit}.adb") if target == f"src/{unit}.adb" else (source, target)
                        for source, target in spark_sources
                    )
                    result.append(Scenario(
                        f"{task_id}-gnatprove-mutant-{clause}", task_id, tool,
                        "cold-negative-mutant",
                        ("gnatprove", "-P", f"{slug}.gpr", "--level=1", "--prover=cvc5,z3", "--timeout=10", "--output=brief"),
                        sources, expected_clause=clause, expected_check="postcondition",
                    ))
                else:
                    sources = tuple(
                        (f"{root}/{mutant_relative}", "src/lib.rs") if target == "src/lib.rs" else (source, target)
                        for source, target in creusot_sources
                    )
                    result.append(Scenario(
                        f"{task_id}-creusot-mutant-{clause}", task_id, tool,
                        "cold-negative-mutant", ("cargo", "creusot"), sources,
                        CREUSOT_SETUP,
                        (("CARGO_NET_OFFLINE", "true"), ("WHY3CONFIG", WHY3_CONFIG)),
                        clause, "ensures",
                    ))
    return tuple(result)


SCENARIOS = scenarios()


def _configuration(workspace: Path, worker_root: Path) -> ConfigurationVersionReference:
    payload = (workspace / "study/configuration/study-configuration-lock.json").read_bytes()
    (worker_root / "configuration-lock.bin").write_bytes(payload)
    return ConfigurationVersionReference(
        version="task6.1-functional-track1-v52",
        content_hash=Hash.from_hex(content_hash(CONFIGURATION_HASH_DOMAIN, payload)),
    )


def _input(workspace: Path, worker_root: Path, source: str) -> InputObjectRef:
    payload = (workspace / source).read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    destination = worker_root / "objects/inputs" / digest
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(payload)
    return InputObjectRef(object_id=digest, role=f"task6.1-source:{source}", content_hash=Hash.from_hex(digest))


def prepare_plans(workspace: Path, *, worker_identity: str) -> tuple[ExecutionPlan, ...]:
    worker_root = workspace / "study/real-tools/worker"
    worker_root.mkdir(parents=True, exist_ok=True)
    worker_plan_dir = worker_root / "plans"
    worker_plan_dir.mkdir(parents=True, exist_ok=True)
    plan_dir = workspace / ROOT / "worker-plans"
    plan_dir.mkdir(parents=True, exist_ok=True)
    configuration = _configuration(workspace, worker_root)
    plans: list[ExecutionPlan] = []
    approvals: list[ApprovedPlan] = []
    for scenario in SCENARIOS:
        inputs = {source: _input(workspace, worker_root, source) for source, _ in scenario.sources}
        mounts = tuple(MountPlan(source=inputs[source].object_id, target=f"/work/{target}", read_only=True) for source, target in scenario.sources)
        environment = dict(scenario.environment)
        setup = tuple(ExecutionStage(stage_id=f"{scenario.scenario_id}-setup-{index}", argv=argv) for index, argv in enumerate(scenario.setup_argvs, 1))
        final = ExecutionStage(stage_id=scenario.scenario_id, argv=scenario.argv, environment=environment, mounts=mounts)
        stages = (*setup, final)
        digest = GNATPROVE_DIGEST if scenario.tool == "gnatprove" else CREUSOT_DIGEST
        identity = f"scbench-task6.1-functional-track1-v52:{scenario.scenario_id}"
        if scenario.scenario_id == "T1-INSERTION-SORT-creusot-mutant-IS-4":
            identity += ":compile-fix-1"
        if scenario.tool == "gnatprove":
            identity += ":level1-cvc5-z3-timeout10"
        if scenario.scenario_id.endswith("mutant-BH-5"):
            identity += ":controller-timeout-recovery-1"
        plan = ExecutionPlan.create(
            request_id=uuid5(NAMESPACE_URL, identity + ":request"),
            worker_execution_id=WorkerExecutionId(uuid5(NAMESPACE_URL, identity + ":worker")),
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
        document = {
            "scenario_id": scenario.scenario_id, "task_id": scenario.task_id,
            "tool": scenario.tool, "operation": scenario.operation,
            "expected_clause": scenario.expected_clause, "expected_check": scenario.expected_check,
            "cold_run": scenario.operation in {
                "automatic-functional-proof",
                "automatic-functional-proof-and-vector-assertions",
                "cold-negative-mutant",
            },
            "plan_hash": plan.plan_hash.hex, "execution_plan": plan.model_dump(mode="json"),
        }
        payload = canonical_payload_bytes(document)
        (plan_dir / f"{scenario.scenario_id}.json").write_bytes(payload)
        (plan_dir / f"{scenario.scenario_id}.{plan.plan_hash.hex}.json").write_bytes(payload)
    policy = ApprovedLaunchPolicy(plans=tuple(approvals))
    policy_bytes = canonical_payload_bytes(policy.model_dump(mode="json"))
    (worker_root / "approved-plan-policy.json").write_bytes(policy_bytes)
    (workspace / ROOT / "approved-plan-policy.json").write_bytes(policy_bytes)
    closure = {
        "schema_version": "task6.1-functional-track1-plan-set-v1",
        "configuration_hash": configuration.content_hash.hex,
        "worker_identity": worker_identity,
        "policy_sha256": policy.policy_sha256,
        "plans": [{"scenario_id": s.scenario_id, "task_id": s.task_id, "tool": s.tool, "operation": s.operation, "expected_clause": s.expected_clause, "plan_hash": p.plan_hash.hex, "input_hashes": [item.content_hash.hex for item in p.input_objects]} for s, p in zip(SCENARIOS, plans, strict=True)],
    }
    payload = canonical_payload_bytes(closure)
    digest = hashlib.sha256(payload).hexdigest()
    (worker_root / "plan-set.json").write_bytes(payload)
    (worker_root / f"plan-set.{digest}.json").write_bytes(payload)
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
        connection.settimeout(900)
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
        record = {
            "schema_version": "task6.1-functional-track1-result-v1",
            "scenario_id": scenario.scenario_id, "task_id": scenario.task_id,
            "tool": scenario.tool, "operation": scenario.operation,
            "expected_clause": scenario.expected_clause, "expected_check": scenario.expected_check,
            "cold_run": scenario.operation in {
                "automatic-functional-proof",
                "automatic-functional-proof-and-vector-assertions",
                "cold-negative-mutant",
            },
            "plan_hash": plan.plan_hash.hex,
            "worker_execution_id": str(plan.worker_execution_id),
            "worker_identity": settings.worker_identity,
            "status": response.status.value,
            "evidence_manifest_hash": evidence.manifest.manifest_digest().hex,
            "evidence_manifest": evidence.manifest.model_dump(mode="json"),
        }
        payload = canonical_payload_bytes(record)
        digest = hashlib.sha256(payload).hexdigest()
        (result_root / f"{scenario.scenario_id}.json").write_bytes(payload)
        (result_root / f"{scenario.scenario_id}.{digest}.json").write_bytes(payload)
        records.append(record)
    summary = {
        "schema_version": "task6.1-functional-track1-summary-v1",
        "worker_identity": settings.worker_identity,
        "results": records,
        "counts": {status: sum(item["status"] == status for item in records) for status in (WorkerStatus.SUCCEEDED.value, WorkerStatus.FAILED.value, WorkerStatus.REFUSED.value)},
    }
    payload = canonical_payload_bytes(summary)
    digest = hashlib.sha256(payload).hexdigest()
    (result_root / "summary.json").write_bytes(payload)
    (result_root / f"summary.{digest}.json").write_bytes(payload)
    return summary


def evaluate_results(workspace: Path) -> dict[str, object]:
    result_root = workspace / ROOT / "worker-results"
    object_root = workspace / "study/real-tools/worker/objects/sha256"
    outcomes = []
    for scenario in SCENARIOS:
        result = json.loads((result_root / f"{scenario.scenario_id}.json").read_bytes())
        output = b"\n".join(
            (object_root / item["content_hash"]["hex"]).read_bytes()
            for item in result["evidence_manifest"]["output_objects"]
            if item["role"] in {"process-stdout", "process-stderr"}
        ).decode("utf-8", errors="replace")
        lowered = output.lower()
        gnatprove_summary = None
        if scenario.tool == "gnatprove":
            summary_objects = [
                item for item in result["evidence_manifest"]["output_objects"]
                if item["role"].endswith("gnatprove.out")
            ]
            if len(summary_objects) == 1:
                summary_payload = (
                    object_root / summary_objects[0]["content_hash"]["hex"]
                ).read_bytes()
                gnatprove_summary = parse_gnatprove_out(
                    summary_payload, artifact="gnatprove.out"
                )
        if scenario.operation == "cold-negative-mutant":
            rejection_markers = (
                "might fail", "proof failed", "not proved", "unproved",
                "unsolved goals", "verification failed",
            )
            strict_gnat_rejection = (
                gnatprove_summary is not None
                and gnatprove_summary.summary_unproved_checks is not None
                and gnatprove_summary.summary_unproved_checks > 0
            )
            passed = (
                result["status"] in {"succeeded", "failed"}
                and scenario.expected_check in lowered
                and (
                    strict_gnat_rejection
                    if scenario.tool == "gnatprove"
                    else any(marker in lowered for marker in rejection_markers)
                )
                and "error:" not in lowered.split(scenario.expected_check, 1)[0]
            )
            disposition = "rejected-at-expected-check" if passed else "unexpected-mutant-outcome"
        else:
            failure_markers = ("might fail", "not proved", "unproved", "unsolved goals", "verification failed")
            strict_gnat_success = (
                gnatprove_summary is not None
                and gnatprove_summary.summary_total_checks is not None
                and gnatprove_summary.summary_unproved_checks == 0
                and gnatprove_summary.summary_justified_checks == 0
                and not gnatprove_summary.issues
            )
            passed = (
                result["status"] == "succeeded"
                and not any(marker in lowered for marker in failure_markers)
                and (strict_gnat_success if scenario.tool == "gnatprove" else True)
            )
            disposition = "passed" if passed else "failed"
        outcomes.append({
            "scenario_id": scenario.scenario_id, "task_id": scenario.task_id,
            "tool": scenario.tool, "operation": scenario.operation,
            "expected_clause": scenario.expected_clause, "expected_check": scenario.expected_check,
            "passed": passed, "disposition": disposition,
            "result_ref": f"{ROOT.as_posix()}/worker-results/{scenario.scenario_id}.json",
            "result_sha256": hashlib.sha256((result_root / f"{scenario.scenario_id}.json").read_bytes()).hexdigest(),
            "output_sha256": hashlib.sha256(output.encode()).hexdigest(),
        })
    evaluation = {
        "schema_version": "task6.1-functional-track1-evaluation-v1",
        "approved": all(item["passed"] for item in outcomes),
        "release_lock_ref": "study/releases/release-lock.json",
        "outcomes": outcomes,
    }
    payload = canonical_payload_bytes(evaluation)
    digest = hashlib.sha256(payload).hexdigest()
    (workspace / ROOT / "evaluation.json").write_bytes(payload)
    (workspace / ROOT / f"evaluation.{digest}.json").write_bytes(payload)
    return evaluation


def finalize_track1_records(workspace: Path) -> dict[str, object]:
    evaluation = evaluate_results(workspace)
    if not evaluation["approved"]:
        raise ValueError("strict Track 1 evidence is not approved")

    evidence_root = workspace / ROOT
    checks_root = evidence_root / "automated-checks"
    checks_root.mkdir(parents=True, exist_ok=True)
    corpus_root = workspace / "study/corpus"
    outcomes = evaluation["outcomes"]
    check_refs: list[dict[str, str]] = []
    task_validations = {}
    for task_id in TASK_IDS:
        task_root = corpus_root / "track1" / task_id
        validation = validate_task(corpus_root, task_id)
        task_validations[task_id] = validation
        manifest = json.loads((task_root / "manifest.json").read_bytes())
        task_outcomes = [item for item in outcomes if item["task_id"] == task_id]
        mutant_hashes = sorted(item["sha256"] for item in manifest["mutants"])
        record = {
            "schema_version": "task6.1-automated-specification-check-v1",
            "task_id": task_id,
            "task_version": manifest["task_version"],
            "status": "approved",
            "release_lock_ref": "study/releases/release-lock.json",
            "manifest_sha256": validation.manifest_hash,
            "neutral_sha256": manifest["files"]["neutral"]["sha256"],
            "clause_map_sha256": manifest["files"]["clause-map"]["sha256"],
            "spark_spec_sha256": manifest["files"]["spark-spec"]["sha256"],
            "spark_body_sha256": manifest["files"]["spark-body"]["sha256"],
            "creusot_spec_sha256": manifest["files"]["creusot-library"]["sha256"],
            "test_vector_sha256": manifest["files"]["vectors"]["sha256"],
            "negative_mutant_set_sha256": hashlib.sha256(
                canonical_payload_bytes(mutant_hashes)
            ).hexdigest(),
            "strict_gnatprove_outcome_policy": {
                "exit_code_alone_is_success": False,
                "requires_summary_total": True,
                "unproved_must_equal": 0,
                "justified_must_equal": 0,
            },
            "outcomes": task_outcomes,
        }
        record["content_hash"] = canonical_hash(record)
        payload = canonical_payload_bytes(record)
        digest = hashlib.sha256(payload).hexdigest()
        path = checks_root / f"{task_id}.json"
        path.write_bytes(payload)
        (checks_root / f"{task_id}.{digest}.json").write_bytes(payload)
        check_refs.append({"task_id": task_id, "path": path.relative_to(workspace).as_posix(), "sha256": digest, "content_hash": record["content_hash"]})

    checks = {
        "schema_version": "task6.1-track1-automated-check-set-v1",
        "status": "approved",
        "checks": check_refs,
    }
    checks["content_hash"] = canonical_hash(checks)
    checks_payload = canonical_payload_bytes(checks)
    checks_digest = hashlib.sha256(checks_payload).hexdigest()
    (evidence_root / "automated-checks.json").write_bytes(checks_payload)
    (evidence_root / f"automated-checks.{checks_digest}.json").write_bytes(checks_payload)

    index_path = corpus_root / "index.json"
    index = json.loads(index_path.read_bytes())
    for item in index["tasks"]:
        validation = task_validations.get(item["task_id"])
        if validation is not None:
            item.update(
                manifest_sha256=validation.manifest_hash,
                executable_lines=validation.executable_lines,
                mutant_counts=validation.mutant_counts,
                expressibility=validation.dispositions,
            )
    index.pop("content_hash", None)
    index["content_hash"] = canonical_hash(index)
    index_path.write_bytes(canonical_payload_bytes(index))

    targeted = {
        "schema_version": "task6.1-track1-targeted-validation-v1",
        "status": "passed",
        "strict_evaluation_sha256": hashlib.sha256((evidence_root / "evaluation.json").read_bytes()).hexdigest(),
        "automated_check_set_sha256": checks_digest,
        "corpus_index_sha256": hashlib.sha256(index_path.read_bytes()).hexdigest(),
        "task_manifest_sha256": {task_id: task_validations[task_id].manifest_hash for task_id in TASK_IDS},
        "scenario_count": len(SCENARIOS),
        "passed_scenario_count": sum(bool(item["passed"]) for item in outcomes),
    }
    targeted["content_hash"] = canonical_hash(targeted)
    targeted_payload = canonical_payload_bytes(targeted)
    targeted_digest = hashlib.sha256(targeted_payload).hexdigest()
    (evidence_root / "targeted-validation.json").write_bytes(targeted_payload)
    (evidence_root / f"targeted-validation.{targeted_digest}.json").write_bytes(targeted_payload)
    return targeted
