from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

from scbench.adapters import AdapterRegistry
from scbench.adapters.fake import FakeToolAdapter
from scbench.archive.fs import FilesystemArchive
from scbench.archive.manifest import archive_solution_commit, build_manifest, commit_manifest
from scbench.config.lock import ConfigurationLock, ResultsStoreConfigurationRegistry, expand_configuration
from scbench.config.models import CONFIGURATION_HASH_DOMAIN, SolverDriverReference, Tolerance
from scbench.core import (
    EvidenceRef,
    Hash,
    ProofCacheState,
    Tool,
    Unavailable,
    UtcInstant,
    canonical_payload_bytes,
    content_hash,
)
from scbench.corpus.models import ConfigurationVersionReference, TaskVersionReference
from scbench.corpus.registry import ResultsStoreTaskRegistry
from scbench.reproduce.compare import compare_run_records, comparison_matches, finalize_reproduction_record
from scbench.reproduce.planner import ReproductionInventory, ReproductionPlanner
from scbench.run.models import (
    AssignedSettings,
    EnvironmentRecord,
    RunRequester,
    RequesterKind,
    SolverEnvironment,
)
from scbench.store.client import InMemoryResultsStore, RecordType
from scbench.store.corrections import CorrectionChange, CorrectionRecordPayload, CorrectionService, original_value_hash
from tests.gate_helpers import digest, gate_run, gate_task
from tests.run_helpers import run_configuration


def _configuration_with_driver():
    configuration = run_configuration()
    driver = SolverDriverReference(
        tool=Tool.CREUSOT,
        tool_version="1.0",
        solver="z3",
        driver_name="z3.drv",
        bundle_hash=digest("driver"),
    )
    return configuration.model_copy(
        update={
            "solvers": configuration.solvers.model_copy(update={"drivers": [driver]})
        }
    )


def _lock(configuration) -> ConfigurationLock:
    document = canonical_payload_bytes(expand_configuration(configuration))
    return ConfigurationLock(
        source_yaml="configuration_version: study-1",
        source_yaml_hash=digest("yaml"),
        lock_document=document,
        schema_version=configuration.schema_version,
        configuration_version=configuration.configuration_version,
        configuration_hash=Hash.from_hex(content_hash(CONFIGURATION_HASH_DOMAIN, document)),
    )


def _environment(record, configuration, image: Hash) -> EnvironmentRecord:
    assigned = record.assigned_settings
    return EnvironmentRecord(
        tool_version=Unavailable.with_value("1.0"),
        why3_version=Unavailable.with_value("why3-1"),
        why3find_version=Unavailable.with_value("why3find-1"),
        gnat_compiler_version=Unavailable.not_applicable("creusot"),
        rust_toolchain_version=Unavailable.with_value("rust-1"),
        solvers=(
            SolverEnvironment(
                name="z3",
                reported_version=Unavailable.with_value("1.0"),
                executable_hash=Unavailable.with_value(assigned.solver_identities["z3"].executable_hash),
            ),
        ),
        image_manifest_digest=Unavailable.with_value(image),
        image_index_digest=Unavailable.not_applicable("not-used"),
        hardware_id=Unavailable.with_value("host-1"),
        hardware_attributes={"cpu_model": Unavailable.with_value("cpu-a")},
        assigned_settings=assigned,
        solution_commit="a" * 40,
        system_version="test",
        corpus_version="test",
        configuration_version=configuration.configuration_version,
    )


def _successful_planner(tmp_path: Path, *, is_solver_sweep: bool = False):
    store = InMemoryResultsStore()
    configuration = _configuration_with_driver()
    locked = _lock(configuration)
    configurations = ResultsStoreConfigurationRegistry(store)
    configurations.store(locked)
    task = gate_task()
    store.append(
        RecordType.TASK_VERSION,
        "task-version-record-v1",
        task,
        idempotency_key=f"task-version:{task.task_id}:{task.version}",
    )
    tasks = ResultsStoreTaskRegistry(store)
    adapters = AdapterRegistry()
    adapter = FakeToolAdapter()
    adapters.register(adapter.manifest, adapter)
    archive = FilesystemArchive(tmp_path / "archive")

    repository = tmp_path / "repo"
    repository.mkdir()
    import subprocess

    subprocess.run(["git", "init", "-q", str(repository)], check=True)
    subprocess.run(["git", "-C", str(repository), "config", "user.name", "P001"], check=True)
    subprocess.run(["git", "-C", str(repository), "config", "user.email", "P001"], check=True)
    (repository / "main.rs").write_text("fn main() {}\n")
    subprocess.run(["git", "-C", str(repository), "add", "main.rs"], check=True)
    subprocess.run(["git", "-C", str(repository), "commit", "-q", "-m", "source"], check=True)
    commit = subprocess.run(
        ["git", "-C", str(repository), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    record = gate_run(task)
    request = record.request.model_copy(update={"solution_commit": commit})
    image = configuration.tools[Tool.CREUSOT].images[0].manifest_digest
    environment = _environment(record, configuration, image).model_copy(
        update={"solution_commit": commit}
    )
    full_commit, timestamp, entries = archive_solution_commit(archive, repository, commit)
    manifest = build_manifest(
        str(record.execution_id),
        entries,
        solution_commit_hash=full_commit,
        solution_committer_timestamp_utc=timestamp,
    )
    manifest_ref = commit_manifest(archive, manifest)
    evidence = record.execution_evidence.model_copy(
        update={
            "artifact_manifest_ref": EvidenceRef(
                artifact_hash=manifest_ref.content_hash,
                artifact_path=f"manifests/{record.execution_id}.canonical.json",
            )
        }
    )
    record = record.model_copy(
        update={
            "request": request,
            "task_version": TaskVersionReference(
                task_id=task.task_id,
                version=task.version,
                content_hash=task.content_hash,
            ),
            "configuration": ConfigurationVersionReference(
                version=locked.configuration_version,
                content_hash=locked.configuration_hash,
            ),
            "solution_commit": commit,
            "solution_committer_timestamp_utc": timestamp,
            "environment": environment,
            "execution_evidence": evidence,
            "is_solver_sweep": is_solver_sweep,
        }
    )
    envelope = store.append(
        RecordType.RUN,
        "run-record-v1",
        record,
        idempotency_key=f"execution:{record.execution_id}",
    )
    identity = record.assigned_settings.solver_identities["z3"]
    adapter_package = configuration.adapters[configuration.tools[Tool.CREUSOT].adapter_id].package_hash
    planner = ReproductionPlanner(
        results=store,
        configurations=configurations,
        tasks=tasks,
        adapters=adapters,
        archive=archive,
        inventory=ReproductionInventory(
            image_manifest_digests=frozenset({image.hex}),
            solver_identities=frozenset(
                {("z3", identity.executable_hash.hex, identity.runtime_closure_hash.hex)}
            ),
            driver_bundle_hashes=frozenset({digest("driver").hex}),
            adapter_package_hashes=frozenset({adapter_package.hex}),
        ),
    )
    return planner, store, envelope, record


def test_reproduction_plan_ignores_current_configuration_drift_and_keeps_sweep(tmp_path: Path) -> None:
    planner, _store, envelope, record = _successful_planner(
        tmp_path, is_solver_sweep=True
    )
    requester = RunRequester(kind=RequesterKind.EXPERIMENTER, identifier="reviewer")
    request_id = uuid4()

    first = planner.plan(envelope.record_id, requester, request_id=request_id)
    drifted_current_configuration = run_configuration().model_copy(
        update={"configuration_version": "current-drift"}
    )
    second = planner.plan(envelope.record_id, requester, request_id=request_id)

    assert drifted_current_configuration.configuration_version == "current-drift"
    assert first.plan == second.plan
    assert first.plan is not None
    assert first.plan.cold_run
    assert first.plan.request.is_solver_sweep
    assert first.plan.configuration.configuration_version == record.configuration.version
    assert first.plan.expected_pre_start_values["image_manifest_digest"] == first.plan.image_manifest_digest.hex


def test_reproduction_uses_corrected_original_settings(tmp_path: Path) -> None:
    planner, store, envelope, record = _successful_planner(tmp_path)
    prover = record.assigned_settings.prover_settings.model_copy(
        update={"proof_affecting_switch_values": {"overflow-checks": False}}
    )
    corrected = AssignedSettings.create(
        prover_settings=prover,
        solver_identities=record.assigned_settings.solver_identities,
        controlled_strategy_mode=record.assigned_settings.controlled_strategy_mode,
        controlled_strategy_fixture_hash=record.assigned_settings.controlled_strategy_fixture_hash,
        proof_certificate_mode=record.assigned_settings.proof_certificate_mode,
        value_sources=record.assigned_settings.value_sources,
    )
    CorrectionService(store).submit(
        CorrectionRecordPayload(
            target_record_id=envelope.record_id,
            changes=(
                CorrectionChange(
                    field="/assigned_settings",
                    original_value_hash=original_value_hash(record.assigned_settings.model_dump(mode="json")),
                    replacement=corrected.model_dump(mode="json"),
                ),
            ),
            reason="correct recorded switch",
            corrector="reviewer",
        ),
        idempotency_key="correction:settings",
    )

    outcome = planner.plan(
        envelope.record_id,
        RunRequester(kind=RequesterKind.EXPERIMENTER, identifier="reviewer"),
    )

    assert outcome.plan is not None
    assert outcome.plan.assigned_settings.prover_settings.proof_affecting_switch_values["overflow-checks"] is False
    assert len(outcome.plan.applied_correction_ids) == 1


def test_reproduction_refusal_lists_all_missing_dependencies(tmp_path: Path) -> None:
    store = InMemoryResultsStore()
    record = gate_run()
    envelope = store.append(
        RecordType.RUN,
        "run-record-v1",
        record,
        idempotency_key=f"execution:{record.execution_id}",
    )
    planner = ReproductionPlanner(
        results=store,
        configurations=ResultsStoreConfigurationRegistry(store),
        tasks=ResultsStoreTaskRegistry(store),
        adapters=AdapterRegistry(),
        archive=FilesystemArchive(tmp_path / "archive"),
        inventory=ReproductionInventory(),
    )

    outcome = planner.plan(
        envelope.record_id,
        RunRequester(kind=RequesterKind.EXPERIMENTER, identifier="reviewer"),
    )

    assert outcome.refused_record is not None
    codes = {reason.code for reason in outcome.refused_record.failed_checks[0].reasons}
    assert {
        "configuration-lock-unavailable",
        "task-version-unavailable",
        "artifact-manifest-missing",
        "environment-missing",
        "solver-identity-unavailable",
    } <= codes
    assert len(store.records(RecordType.REFUSED_RUN)) == 1


def _timed(record, *, wall: int, solver: int, cache=ProofCacheState.NOT_AVAILABLE):
    timings = {
        "wall_clock": {"milliseconds": {"state": "value", "value": wall}},
        "total_solver_cpu": {"milliseconds": {"state": "value", "value": solver}},
    }
    evidence = record.execution_evidence.model_copy(update={"proof_cache_state": cache})
    return record.model_copy(update={"collection_summary": {"timings": timings}, "execution_evidence": evidence})


def test_comparison_tracks_root_additions_removals_and_exact_tolerance_boundary() -> None:
    configuration = run_configuration()
    original = _timed(gate_run(), wall=1000, solver=500)
    reproduced = _timed(gate_run(), wall=1010, solver=505)
    comparison = compare_run_records(
        original,
        reproduced,
        recorded_root_goals={"same": "proved", "changed": "proved", "removed": "timeout"},
        reproduced_root_goals={"same": "proved", "changed": "timeout", "added": "proved"},
        wall_clock_tolerance=Tolerance(absolute="10", relative="0"),
        solver_cpu_tolerance=Tolerance(absolute="5", relative="0"),
    )

    assert comparison.wall_clock.difference_ms == 10
    assert comparison.wall_clock.within_tolerance is True
    assert comparison.total_solver_cpu.within_tolerance is True
    assert [item.goal_id for item in comparison.differing_root_goals] == ["changed"]
    assert [item.goal_id for item in comparison.recorded_only_root_goals] == ["removed"]
    assert [item.goal_id for item in comparison.reproduced_only_root_goals] == ["added"]
    assert not comparison_matches(comparison)


def test_cache_and_host_difference_make_timing_not_comparable() -> None:
    original = _timed(gate_run(), wall=100, solver=50, cache=ProofCacheState.AVAILABLE)
    reproduced = _timed(gate_run(), wall=101, solver=51)
    original_environment = _environment(original, run_configuration(), digest("image")).model_copy(
        update={"hardware_attributes": {"cpu_model": Unavailable.with_value("a")}}
    )
    reproduced_environment = _environment(reproduced, run_configuration(), digest("image")).model_copy(
        update={"hardware_attributes": {"cpu_model": Unavailable.with_value("b")}}
    )
    original = original.model_copy(update={"environment": original_environment})
    reproduced = reproduced.model_copy(update={"environment": reproduced_environment})

    comparison = compare_run_records(
        original,
        reproduced,
        recorded_root_goals={},
        reproduced_root_goals={},
        wall_clock_tolerance=None,
        solver_cpu_tolerance=None,
    )

    assert not comparison.wall_clock.comparable
    assert set(comparison.wall_clock.not_comparable_reasons) == {
        "hardware-class-attribute-mismatch",
        "original-proof-cache-available",
    }
    assert comparison.host_attribute_differences[0].attribute == "cpu_model"


def test_finalization_is_idempotent_for_reproduction_flag() -> None:
    record = gate_run()
    comparison = compare_run_records(
        record,
        record,
        recorded_root_goals={},
        reproduced_root_goals={},
        wall_clock_tolerance=None,
        solver_cpu_tolerance=None,
    )
    requester = RunRequester(kind=RequesterKind.EXPERIMENTER, identifier="reviewer")
    original_id = uuid4()

    once = finalize_reproduction_record(
        record,
        original_run_record_id=original_id,
        requester=requester,
        applied_correction_ids=(),
        comparison=comparison,
    )
    twice = finalize_reproduction_record(
        once,
        original_run_record_id=original_id,
        requester=requester,
        applied_correction_ids=(),
        comparison=comparison,
    )

    flags = [flag for flag in twice.exclusion_flags if flag.reason_code.value == "reproduction"]
    assert len(flags) == 1
    assert twice.reproduction_metadata is not None
