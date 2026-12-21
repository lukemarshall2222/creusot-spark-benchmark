from __future__ import annotations

from datetime import datetime, timezone

from scbench.core import ExclusionFlagReason, UtcInstant, Unavailable
from scbench.gates import GateContext, GateIncomplete, GateRegistry, headline_eligible
from scbench.gates.engine import default_gate_registry
from scbench.gates.test_gate import store_specification_review_alert
from scbench.run.models import EnvironmentRecord, SolverEnvironment
from scbench.store import (
    CorrectionChange,
    CorrectionRecordPayload,
    CorrectionService,
    InMemoryResultsStore,
    RecordType,
    original_value_hash,
)
from tests.gate_helpers import digest, gate_run, gate_task


def test_dependency_failure_blocks_dependent_gate_and_records_both() -> None:
    registry = GateRegistry()
    called: list[str] = []

    @registry.register("root", "Requirement 1.1")
    def root(context):  # type: ignore[no-untyped-def]
        raise GateIncomplete("root evidence unavailable")

    @registry.register("child", "Requirement 1.2", dependencies=("root",))
    def child(context):  # type: ignore[no-untyped-def]
        called.append("child")
        return ()

    store = InMemoryResultsStore()
    result = registry.evaluate(GateContext(run=gate_run(), task=gate_task(), store=store))
    assert called == []
    assert result.incomplete_gates == ("root", "child")
    assert [flag.reason_code for flag in result.flags] == [
        ExclusionFlagReason.GATE_INCOMPLETE,
        ExclusionFlagReason.GATE_INCOMPLETE,
    ]


def test_more_specific_incomplete_reason_takes_precedence() -> None:
    registry = GateRegistry()

    @registry.register("tests", "Requirement 32.2")
    def tests(context):  # type: ignore[no-untyped-def]
        raise GateIncomplete(
            "test result absent",
            reason_code=ExclusionFlagReason.TESTS_NOT_EXECUTED,
            evidence={"test_vector_ids": ("v1",)},
        )

    result = registry.evaluate(
        GateContext(run=gate_run(), task=gate_task(), store=InMemoryResultsStore())
    )
    assert len(result.flags) == 1
    assert result.flags[0].reason_code == ExclusionFlagReason.TESTS_NOT_EXECUTED
    assert ExclusionFlagReason.GATE_INCOMPLETE not in {
        flag.reason_code for flag in result.flags
    }


def test_headline_eligibility_uses_only_corrections_before_determination() -> None:
    instants = iter(
        (
            datetime(2025, 1, 1, tzinfo=timezone.utc),
            datetime(2025, 1, 2, tzinfo=timezone.utc),
        )
    )
    store = InMemoryResultsStore(clock=lambda: next(instants))
    run = gate_run(exclusion_flags=())
    envelope = store.append(RecordType.RUN, "run-record-v1", run, idempotency_key="run")
    flag = {
        "reason_code": "pilot",
        "gate": "pilot",
        "criterion": "Requirement 38.2",
        "evidence": {"corrected": True},
        "record_refs": [],
        "artifact_refs": [],
    }
    CorrectionService(store).submit(
        CorrectionRecordPayload(
            target_record_id=envelope.record_id,
            changes=(
                CorrectionChange(
                    field="/exclusion_flags",
                    original_value_hash=original_value_hash([]),
                    replacement=[flag],
                ),
            ),
            reason="late Pilot correction",
            corrector="designer",
        ),
        idempotency_key="correction",
    )
    assert headline_eligible(
        envelope,
        UtcInstant(datetime(2025, 1, 1, 12, tzinfo=timezone.utc)),
        store=store,
    )
    assert not headline_eligible(
        envelope,
        UtcInstant(datetime(2025, 1, 3, tzinfo=timezone.utc)),
        store=store,
    )
    assert run.eligibility_snapshot_at_finalization.headline_eligible


def test_environment_gate_emits_one_flag_naming_concurrent_missing_fields() -> None:
    base = gate_run()
    missing = lambda code: Unavailable[str].unavailable(code)  # noqa: E731
    environment = EnvironmentRecord(
        tool_version=missing("tool-version-missing"),
        why3_version=missing("why3-version-missing"),
        why3find_version=Unavailable[str].not_applicable("not-creusot"),
        gnat_compiler_version=Unavailable[str].not_applicable("not-gnatprove"),
        rust_toolchain_version=missing("rust-version-missing"),
        solvers=(
            SolverEnvironment(
                name="z3",
                reported_version=missing("solver-version-missing"),
                executable_hash=Unavailable.not_applicable("hash-not-applicable"),
            ),
        ),
        image_manifest_digest=Unavailable.with_value(digest("image")),
        image_index_digest=Unavailable.not_applicable("no-index"),
        hardware_id=missing("hardware-id-missing"),
        hardware_attributes={},
        assigned_settings=base.assigned_settings,
        solution_commit="a" * 40,
        system_version="1",
        corpus_version="1",
        configuration_version="study-1",
    )
    run = base.model_copy(update={"environment": environment})
    result = default_gate_registry().evaluate(
        GateContext(run=run, task=gate_task(), store=InMemoryResultsStore())
    )
    flags = [
        flag
        for flag in result.flags
        if flag.reason_code == ExclusionFlagReason.INCOMPLETE_ENVIRONMENT
    ]
    assert len(flags) == 1
    fields = {item["field"] for item in flags[0].evidence["missing_fields"]}
    assert {
        "/environment/tool_version",
        "/environment/why3_version",
        "/environment/rust_toolchain_version",
        "/environment/hardware_id",
    } <= fields


def test_specification_review_alert_is_suppressed_on_duplicate_store_attempt() -> None:
    task = gate_task(vector_ids=("bad", "good"))
    run = gate_run(
        task,
        test_results=(
            {"test_vector_id": "bad", "status": "fail", "reason": "mismatch"},
            {"test_vector_id": "good", "status": "pass", "reason": None},
        ),
    )
    store = InMemoryResultsStore()
    run_envelope = store.append(
        RecordType.RUN, "run-record-v1", run, idempotency_key="run"
    )
    first = store_specification_review_alert(store, run_envelope, run, task)
    second = store_specification_review_alert(store, run_envelope, run, task)
    assert first is not None and second is not None
    assert first.record_id == second.record_id
    alerts = store.records(RecordType.SPECIFICATION_REVIEW_ALERT)
    assert len(alerts) == 1
    assert alerts[0].decoded_payload()["failing_test_vector_ids"] == ["bad"]
