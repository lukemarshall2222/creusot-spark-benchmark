from __future__ import annotations

import json
from pathlib import Path

import pytest

from scbench.adapters.capture import (
    CapabilityProbe,
    CapabilityProbeKind,
    FixtureCaptureError,
    FixtureExecution,
    FixtureScenario,
    FixtureSuite,
    capture_fixture_suite,
)
from scbench.adapters.protocol import Capability
from scbench.core import Hash, Tool


class FixedRunner:
    def __init__(self, results: dict[str, tuple[FixtureExecution, dict[str, bytes]]]) -> None:
        self.results = results
        self.calls: list[str] = []

    def run(self, image_reference, scenario, output_directory):
        del image_reference
        self.calls.append(scenario.scenario_id)
        execution, artifacts = self.results[scenario.scenario_id]
        for relative, payload in artifacts.items():
            path = output_directory / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(payload)
        return execution


def _probe_payload(*, passed: bool = True, secret: str | None = None) -> bytes:
    details: dict[str, str] = {
        "solver": "Colibri",
        "launch_form": "native",
        "executable_hash": "1" * 64,
        "closure_hash": "2" * 64,
    }
    if secret is not None:
        details["diagnostic"] = secret
    return json.dumps(
        {
            "probe_id": "colibri-closure",
            "passed": passed,
            "details": details,
        },
        sort_keys=True,
    ).encode()


def _suite(*, secret: str = "fixture-license-token") -> FixtureSuite:
    digest = Hash.from_hex("a" * 64)
    return FixtureSuite(
        suite_version="fixtures-v1",
        tool=Tool.CREUSOT,
        tool_version="0.16.0",
        adapter_version="1.0",
        image_reference=f"registry/creusot@sha256:{digest.hex}",
        image_manifest_digest=digest,
        shared_solvers=("Colibri",),
        scenarios=(
            FixtureScenario(
                scenario_id="closure",
                argv=("/fixtures/probe-closure",),
                environment={"SPARK_LICENSE_SECRET": secret},
                timeout_ms=1000,
                expected_artifacts=("probe.json", "raw.log"),
            ),
        ),
        capability_probes=(
            CapabilityProbe(
                probe_id="colibri-closure",
                kind=CapabilityProbeKind.SOLVER_RUNTIME_CLOSURE,
                scenario_id="closure",
                result_artifact="probe.json",
                solver="Colibri",
            ),
        ),
    )


def _runner(*, passed: bool = True, secret: str = "fixture-license-token") -> FixedRunner:
    return FixedRunner(
        {
            "closure": (
                FixtureExecution(
                    exit_status=0,
                    stdout=f"stdout {secret}".encode(),
                    stderr=f"stderr {secret}".encode(),
                ),
                {
                    "probe.json": _probe_payload(passed=passed, secret=secret),
                    "raw.log": f"artifact {secret}".encode(),
                },
            )
        }
    )


def test_fixture_capture_is_deterministic_and_requires_executed_probe(tmp_path: Path) -> None:
    suite = _suite()

    first = capture_fixture_suite(suite, _runner(), tmp_path / "first")
    second = capture_fixture_suite(suite, _runner(), tmp_path / "second")

    assert first.fixture_suite_hash == second.fixture_suite_hash
    assert (tmp_path / "first/bundle.json").read_bytes() == (
        tmp_path / "second/bundle.json"
    ).read_bytes()
    assert Capability.RUNTIME_CLOSURE in first.capability_report.available()
    assert first.capability_report.solver_launch_forms == {"Colibri": "native"}

    failed = capture_fixture_suite(suite, _runner(passed=False), tmp_path / "failed-probe")
    assert Capability.RUNTIME_CLOSURE not in failed.capability_report.available()
    assert failed.probe_outcomes[0].passed is False


def test_fixture_capture_runs_every_scenario_then_reports_all_failures(tmp_path: Path) -> None:
    suite_data = _suite().model_dump(mode="python")
    suite_data["scenarios"] = (
        FixtureScenario(
            scenario_id="first",
            argv=("false",),
            timeout_ms=10,
            expected_artifacts=(),
        ),
        FixtureScenario(
            scenario_id="closure",
            argv=("probe",),
            timeout_ms=10,
            expected_artifacts=("probe.json", "raw.log"),
        ),
    )
    suite = FixtureSuite.model_validate(suite_data)
    runner = _runner()
    runner.results["first"] = (FixtureExecution(exit_status=7), {})
    runner.results["closure"] = (FixtureExecution(timed_out=True), {})

    with pytest.raises(FixtureCaptureError) as captured:
        capture_fixture_suite(suite, runner, tmp_path / "bundle")

    assert runner.calls == ["first", "closure"]
    assert "first: exit status 7" in str(captured.value)
    assert "closure: timed out" in str(captured.value)
    assert "missing artifact 'probe.json'" in str(captured.value)
    assert not (tmp_path / "bundle").exists()


def test_fixture_bundle_redacts_outputs_artifacts_and_probe_details(tmp_path: Path) -> None:
    secret = "top-secret-license-value"

    bundle = capture_fixture_suite(
        _suite(secret=secret),
        _runner(secret=secret),
        tmp_path / "bundle",
    )

    all_bytes = b"".join(
        path.read_bytes() for path in (tmp_path / "bundle").rglob("*") if path.is_file()
    )
    assert secret.encode() not in all_bytes
    assert b"[REDACTED]" in all_bytes
    assert bundle.probe_outcomes[0].passed


def test_fixture_suite_requires_colibri_and_runtime_probe_for_every_solver() -> None:
    payload = _suite().model_dump(mode="python")
    payload["shared_solvers"] = ("cvc5",)

    with pytest.raises(ValueError, match="missing=.*cvc5"):
        FixtureSuite.model_validate(payload)

    payload = _suite().model_dump(mode="python")
    payload["shared_solvers"] = ("cvc5",)
    payload["capability_probes"][0]["solver"] = "cvc5"
    with pytest.raises(ValueError, match="must include Colibri"):
        FixtureSuite.model_validate(payload)
