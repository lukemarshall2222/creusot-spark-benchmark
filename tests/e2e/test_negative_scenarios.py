from __future__ import annotations

import hashlib
import subprocess
import uuid
from pathlib import Path

from scbench.adapters.evidence import ToolReportedTrustedItem
from scbench.config.models import HardwareClass
from scbench.core import EvidenceRef, ExclusionFlagReason, Hash, SourceLocation, VersionedRuleRef, content_hash
from scbench.execution.probes import HostProbeResult, ImageProbeResult, environment_failures, probe_host
from scbench.run.models import CheckFailure, CheckStatus
from scbench.run.prestart import CheckRegistry, PreStartContext, PreStartEngine
from scbench.source import EscapeHatchInventory, crosscheck_tool_reports
from scbench.store import RecordType
from tests.e2e.harness import _validate_solver_payload
from tests.run_helpers import configuration_hash, request, run_configuration


def test_combined_prestart_failures_are_complete_and_launch_nothing(e2e_harness) -> None:
    """Requirements 10.7: independent failures and blocked checks are all retained."""

    registry = CheckRegistry()

    @registry.check("request-and-configuration")
    def request_and_configuration(_context: PreStartContext):
        return (
            CheckFailure(code="missing-task-version", message="Task version is absent"),
            CheckFailure(code="missing-run-budget", message="Run budget is absent"),
        )

    @registry.check("solver-and-host")
    def solver_and_host(_context: PreStartContext):
        return (
            CheckFailure(code="solver-closure-mismatch", message="Solver closures differ"),
            CheckFailure(code="unsupported-scored-host", message="Scored Runs require Linux"),
        )

    @registry.check("launch-plan", depends_on=("request-and-configuration", "solver-and-host"))
    def launch_plan(_context: PreStartContext):  # pragma: no cover - fail-closed invariant
        raise AssertionError("blocked launch-plan check executed")

    context = PreStartContext(
        request=request(),
        configuration=run_configuration(),
        configuration_hash=configuration_hash(),
        results_store=e2e_harness.store,
    )
    launches_before = e2e_harness.launch_count
    started: list[str] = []
    outcome = PreStartEngine(registry).evaluate(
        context,
        process_starter=lambda _context: started.append("started"),
    )

    assert not outcome.passed
    assert started == []
    assert e2e_harness.launch_count == launches_before
    assert len(outcome.refused_record.failed_checks) == 2
    assert {reason.code for check in outcome.refused_record.failed_checks for reason in check.reasons} == {
        "missing-task-version",
        "missing-run-budget",
        "solver-closure-mismatch",
        "unsupported-scored-host",
    }
    blocked = next(item for item in outcome.results if item.check_name == "launch-plan")
    assert blocked.status == CheckStatus.NOT_EVALUATED
    assert blocked.failed_prerequisites == ("request-and-configuration", "solver-and-host")
    assert outcome.refused_record.no_verification_process_started


def test_real_closure_mismatch_and_scored_host_refusals(e2e_harness, tmp_path: Path) -> None:
    """Requirements 7.3 and 9.5: closure and scored-host checks refuse exactly."""

    selected = next(
        entry
        for solver in e2e_harness.manifest.solver_payload.solvers
        for entry in solver.closure
    )
    replacement = tmp_path / "replacement"
    replacement.write_bytes(b"Task 29 deliberate Solver closure mismatch\n")
    containerfile = tmp_path / "Containerfile"
    containerfile.write_text(
        f"FROM {e2e_harness.images['gnatprove']}\nCOPY replacement {selected.path}\n",
        encoding="utf-8",
    )
    tag = f"localhost/scbench-task29-mismatch-{uuid.uuid4().hex}"
    built = subprocess.run(
        [
            "podman", "build", "--pull=never", "--platform", e2e_harness.platform,
            "--tag", tag, "--file", str(containerfile), str(tmp_path),
        ],
        check=False,
        capture_output=True,
        timeout=600,
    )
    assert built.returncode == 0, built.stderr.decode(errors="replace")
    try:
        issues = _validate_solver_payload(
            e2e_harness.manifest,
            {"gnatprove": tag, "creusot": e2e_harness.images["creusot"]},
            e2e_harness.platform,
        )
        assert any("closure mismatch" in issue or "executable mismatch" in issue for issue in issues)
    finally:
        subprocess.run(["podman", "image", "rm", tag], check=False, capture_output=True)

    hardware = HardwareClass.model_validate(e2e_harness.hardware_class)
    image_hash = Hash.from_hex(e2e_harness.images["gnatprove"].rsplit("@sha256:", 1)[1])
    image = ImageProbeResult(
        available=True,
        expected_digest=image_hash,
        reported_digest={"state": "value", "value": image_hash},
        component_versions={},
    )
    measured = probe_host()
    for hostile in (
        measured.model_copy(update={"operating_system": "Darwin", "podman_machine_vm": True}),
        measured.model_copy(update={"emulated_architecture": True}),
    ):
        failures = environment_failures(
            image=image,
            expected_versions={},
            host=hostile,
            hardware_class=hardware,
            scored_run=True,
            pilot_capability_run=False,
        )
        assert any(item.code in {"unsupported-scored-host", "podman-machine-scored-host", "emulated-scored-host"} for item in failures)


def test_cold_caches_build_forgery_and_uncataloged_justification_fail_closed(e2e_harness) -> None:
    """Requirements 11.2, 21.1 and 34.1: isolated evidence and exclusion."""

    for tool in ("gnatprove", "creusot"):
        cold = e2e_harness.run_phase(1, tool, "sweep", prepopulate_cache=True)
        assert cold.capability_evidence is not None
        assert cold.capability_evidence["prepopulated_cache_read"] is False

    build_artifacts, proving_artifacts = e2e_harness.run_forged_proof_scenario()
    forged = {path: digest for path, digest in build_artifacts.items() if path.endswith("proof.json")}
    assert forged, "malicious build fixture did not create its forged proof.json"
    assert not set(forged.values()) & set(proving_artifacts.values())
    assert any(path.endswith("proof.json") for path in proving_artifacts), "proving stage produced no independent proof.json"

    raw = e2e_harness.run_uncataloged_justification()
    report = ToolReportedTrustedItem.model_validate(raw)
    inventory = EscapeHatchInventory(
        catalog=VersionedRuleRef(
            id="task29-catalog",
            version="1",
            content_hash=Hash.from_hex(content_hash("task29-catalog-v1", b"catalog")),
        ),
        counts_by_kind={"uncataloged": 0},
    )
    checked = crosscheck_tool_reports(inventory, (report,))
    uncataloged = tuple(item for item in checked.detections if item.kind == "uncataloged")
    assert uncataloged and all(not item.declared for item in uncataloged)
    envelope = e2e_harness.store.append(
        RecordType.RUN,
        "task29-negative-run-v1",
        {
            "task_id": "e2e-track-1",
            "experimental_condition": "controlled",
            "escape_hatches": [item.model_dump(mode="json") for item in uncataloged],
            "exclusion_reason_codes": [ExclusionFlagReason.UNDECLARED_ESCAPE_HATCH.value],
        },
        idempotency_key="task29:uncataloged-justification",
    )
    assert envelope.decoded_payload()["exclusion_reason_codes"] == ["undeclared-escape-hatch"]
