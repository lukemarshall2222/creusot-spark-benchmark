from __future__ import annotations

import hashlib
import json
from pathlib import Path

from scbench.study.releases import (
    CapabilityMatrix,
    FixtureProvenance,
    RealToolsPhaseGateRecord,
    ReleaseLock,
)
from scbench.study.task4_probe import SCENARIOS, load_prepared_plans
from scbench.worker.approved_launcher import load_approved_launch_policy

ROOT = Path(__file__).parents[2]
WORKER_ROOT = ROOT / "study" / "real-tools" / "worker"


def test_final_approved_plans_bind_exact_images_inputs_and_configuration() -> None:
    plans = load_prepared_plans(ROOT)
    policy = load_approved_launch_policy(WORKER_ROOT / "approved-plan-policy.json")

    assert len(plans) == len(SCENARIOS) == 18
    assert {plan.plan_hash.hex for plan in plans} == {item.plan_hash for item in policy.plans}
    for plan in plans:
        assert plan.verify_hash()
        assert not plan.network_allowed
        assert policy.plan(plan.plan_hash.hex) is not None
        for reference in plan.input_objects:
            payload = (WORKER_ROOT / "objects" / "inputs" / reference.object_id).read_bytes()
            assert hashlib.sha256(payload).hexdigest() == reference.content_hash.hex
        assert all(
            mount.read_only and mount.target.startswith("/work/")
            for stage in plan.stages
            for mount in stage.mounts
        )


def test_final_real_records_are_complete_and_gate_passes_with_terminal_cells() -> None:
    lock = ReleaseLock.model_validate_json((ROOT / "study/releases/release-lock.json").read_bytes())
    matrix = CapabilityMatrix.model_validate_json((ROOT / "study/real-tools/capability-matrix.json").read_bytes())
    gate = RealToolsPhaseGateRecord.model_validate_json((ROOT / "study/real-tools/phase-gate.json").read_bytes())

    counts = {status: sum(item.status == status for item in matrix.results) for status in ("pass", "fail", "unsupported")}
    assert counts == {"pass": 16, "fail": 2, "unsupported": 4}
    assert matrix.release_lock_hash == lock.content_hash
    assert gate.status == "passed" and gate.evaluation_number == 2
    assert gate.unmet == ()
    assert next(item for item in lock.images if item.name == "creusot").build_status == "built-once"


def test_fixture_claims_are_true_only_for_successful_authenticated_probes() -> None:
    fixture_root = ROOT / "study/real-tools/fixtures"
    fixtures = [
        FixtureProvenance.model_validate_json((fixture_root / f"{scenario.scenario_id}.json").read_bytes())
        for scenario in SCENARIOS
    ]

    assert {item.tool for item in fixtures if item.scenario == "minimal-program-success"} == {"gnatprove", "creusot"}
    for fixture in fixtures:
        assert fixture.real_evidence
        assert fixture.pinned_binary_capture == (fixture.terminal_status == "succeeded")
        assert fixture.capability_evidence == (fixture.terminal_status == "succeeded")


def test_creusot_image_record_disclaims_unperformed_rebuild() -> None:
    record = json.loads((ROOT / "study/real-tools/builds/creusot-linux-arm64.json").read_bytes())

    assert record["manifest_digest"] == "sha256:efaf03de378fb1927cc822ade75673fe83160c01b495463481b28a32f15e8db5"
    assert record["config_digest"] == "sha256:571a9594561c222cc238524198cf30c70ebe2a5b85e38ef0f1a160ca8c859b30"
    assert record["pinned_build_inputs"]["libflint_dev"] == "3.1.3-2"
    assert record["acceptance"]["successful_cached_builds_accepted"] == 1
    assert record["acceptance"]["clean_rebuild_performed"] is False
    assert record["acceptance"]["reproducibility_comparison_performed"] is False
