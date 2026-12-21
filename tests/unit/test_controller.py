from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from scbench import cli
from scbench.config import ExperimentConfiguration, ServiceEndpointDescriptor
from scbench.controller import (
    CONTROLLER_OPERATIONS,
    SCIENTIFIC_PROCESS_ROLES,
    ControllerDiagnosticResult,
    ControllerDiagnosticService,
    ControllerHostPair,
    ControllerOperation,
    DependencyObservation,
    DiagnosticCategory,
    EndpointObservation,
    PathPortabilityService,
    PortableSourceFile,
    ProcessLaunchRequest,
    ProcessLaunchTarget,
    ProcessRoleDenied,
    WorkerObservation,
    build_portable_snapshot,
    guard_controller_process_launch,
    verify_portable_snapshot_round_trip,
)
from scbench.config import ApprovalRunKind, check_configuration_approval
from tests.unit.test_config import configuration_data


def _controller_configuration(*, with_worker: bool = True) -> ExperimentConfiguration:
    data = configuration_data()
    data["controller"]["dependencies"] = [
        {
            "dependency_id": "git",
            "executable": "git",
            "version_arguments": ["--version"],
            "supported_version_pattern": r"git version 2\.",
            "required_for_operations": ["run-submit"],
        }
    ]
    if with_worker:
        data["controller"]["service_endpoints"].append(
            {
                "endpoint_id": "worker-1",
                "service_type": "execution-worker",
                "location_kind": "local_linux_service",
                "transport": "diagnostic-placeholder",
                "endpoint_identity": "worker://local/one",
                "authenticated_peer_identity": "spiffe://scbench/worker-1",
                "credential_reference": {"reference_id": "keychain/worker-1"},
            }
        )
        data["controller"]["workers"] = [
            {
                "worker_id": "worker-1",
                "endpoint_id": "worker-1",
                "authenticated_peer_identity": "spiffe://scbench/worker-1",
                "supported_protocol_versions": ["worker-v1"],
                "linux_architecture": "arm64",
                "required_image_platforms": ["linux/arm64"],
                "required_capabilities": ["execute"],
            }
        ]
    return ExperimentConfiguration.model_validate(data)


def test_endpoint_models_support_all_locations_and_structurally_reject_secrets() -> None:
    base = {
        "endpoint_id": "endpoint",
        "service_type": "results-store",
        "transport": "postgresql",
        "endpoint_identity": "postgresql://service",
        "authenticated_peer_identity": "spiffe://scbench/results",
        "credential_reference": {
            "reference_id": "vault/results",
            "rotation_policy_ref": "rotation/quarterly",
        },
    }
    for location in ("macos", "local_linux_service", "remote"):
        endpoint = ServiceEndpointDescriptor.model_validate({**base, "location_kind": location})
        dumped = endpoint.model_dump(mode="json")
        assert dumped["location_kind"] == location
        assert "password" not in dumped and "token" not in dumped and "private_key" not in dumped

    for forbidden in ("password", "access_token", "private_key", "api_key"):
        with pytest.raises(ValidationError):
            ServiceEndpointDescriptor.model_validate(
                {**base, "location_kind": "remote", forbidden: "secret"}
            )


def test_controller_open_questions_remain_approvable_and_refuse_study_use() -> None:
    data = configuration_data()
    data["controller"]["macos_support_pairs"]["status"] = "proposed"
    data["controller"]["local_worker_providers"]["status"] = "proposed"
    data["controller"]["default_data_services"]["status"] = "proposed"
    data["controller"]["worker_trust_policy"]["status"] = "proposed"
    configuration = ExperimentConfiguration.model_validate(data)

    result = check_configuration_approval(
        configuration, ApprovalRunKind.STUDY, ["controller"]
    )

    assert not result.allowed
    assert result.proposed_fields == (
        "controller.default_data_services",
        "controller.local_worker_providers",
        "controller.macos_support_pairs",
        "controller.worker_trust_policy",
    )


def test_controller_diagnostic_reports_every_check_and_actionable_failures() -> None:
    configuration = _controller_configuration()
    service = ControllerDiagnosticService(
        host_probe=lambda: ControllerHostPair(
            operating_system="Darwin", macos_release="15.0", architecture="x86_64"
        ),
        dependency_probe=lambda _dependency: DependencyObservation(
            present=False, detail="not found"
        ),
        endpoint_probe=lambda _endpoint: EndpointObservation(
            reachable=False, detail="connection refused"
        ),
        worker_probe=lambda _worker: WorkerObservation(
            available=True,
            authenticated_peer_identity="spiffe://wrong",
            protocol_version="worker-v0",
            operating_system="Darwin",
            architecture="x86_64",
        ),
    )

    result = service.check(configuration)

    assert not result.passed and result.no_run_started
    assert {item.category for item in result.findings} >= {
        DiagnosticCategory.HOST,
        DiagnosticCategory.DEPENDENCY,
        DiagnosticCategory.DATA_SERVICE,
        DiagnosticCategory.WORKER,
    }
    assert all(item.correction for item in result.findings if item.status.value == "failed")
    assert len([item for item in result.findings if item.category == DiagnosticCategory.DATA_SERVICE]) == 2
    assert result.detected_host.macos_release == "15.0"
    assert [(item.macos_release, item.architecture.value) for item in result.supported_pairs] == [
        ("14.0", "arm64")
    ]


def test_controller_diagnostic_passes_supported_complete_bootstrap() -> None:
    configuration = _controller_configuration()
    service = ControllerDiagnosticService(
        host_probe=lambda: ControllerHostPair(
            operating_system="Darwin", macos_release="14.0", architecture="arm64"
        ),
        dependency_probe=lambda _dependency: DependencyObservation(
            present=True, version_output="git version 2.47.0"
        ),
        endpoint_probe=lambda endpoint: EndpointObservation(
            reachable=True,
            authenticated_peer_identity=endpoint.authenticated_peer_identity,
        ),
        worker_probe=lambda worker: WorkerObservation(
            available=True,
            authenticated_peer_identity=worker.authenticated_peer_identity,
            protocol_version="worker-v1",
            operating_system="Linux",
            architecture="arm64",
            image_platforms=frozenset({"linux/arm64"}),
            capabilities=frozenset({"execute"}),
        ),
    )

    result = service.check(configuration)

    assert result.passed
    assert all(item.correction is None for item in result.findings)


def test_path_service_reports_all_case_normalization_and_rule_violations() -> None:
    rules = _controller_configuration(with_worker=False).controller.path_portability
    service = PathPortabilityService(rules)
    decomposed = "cafe\u0301.rs"
    composed = "CAFÉ.RS"

    result = service.validate(
        [
            "src/Main.rs",
            "SRC/main.RS",
            decomposed,
            composed,
            "/absolute.rs",
            "a\\b.rs",
            "a/../b.rs",
            "lost+found/data",
            "a//b",
        ]
    )

    assert not result.valid
    by_code = {item.code for item in result.violations}
    assert {
        "portable-path-collision",
        "path-absolute",
        "path-backslash",
        "path-traversal-segment",
        "linux-incompatible-name",
        "path-empty-segment",
    } <= by_code
    collisions = [item for item in result.violations if item.code == "portable-path-collision"]
    assert len(collisions) == 4
    assert all(item.counterparts for item in collisions)
    assert {item.path for item in collisions} == {
        "src/Main.rs", "SRC/main.RS", decomposed, composed
    }


def test_portable_snapshot_round_trip_preserves_unicode_bytes_and_executable_bit() -> None:
    rules = _controller_configuration(with_worker=False).controller.path_portability
    source = (
        PortableSourceFile(original_path="src/naïve.rs", content=b"fn main() {}\n"),
        PortableSourceFile(original_path="bin/run", content=b"#!/bin/sh\n", executable=True),
    )
    snapshot = build_portable_snapshot(source, rules)

    exact = verify_portable_snapshot_round_trip(snapshot.manifest, snapshot.files, rules)
    changed = tuple(
        item.model_copy(update={"executable": False}) if item.original_path == "bin/run" else item
        for item in snapshot.files
    )
    mismatch = verify_portable_snapshot_round_trip(snapshot.manifest, changed, rules)

    assert exact.valid
    assert [item.original_path for item in snapshot.manifest.entries] == ["bin/run", "src/naïve.rs"]
    assert all(item.canonical_key for item in snapshot.manifest.entries)
    assert {item.code for item in mismatch.violations} == {"executable-mismatch"}


def test_controller_operation_catalogue_and_process_guard_cover_required_boundaries() -> None:
    assert {
        ControllerOperation.CORPUS_INITIALIZE,
        ControllerOperation.CONFIGURATION_REGISTER,
        ControllerOperation.TASK_REGISTER,
        ControllerOperation.PROTOCOL_RECORD_REGISTER,
        ControllerOperation.RUN_SUBMIT,
        ControllerOperation.RUN_CANCEL,
        ControllerOperation.RUN_STATUS,
        ControllerOperation.RECORD_INSPECT,
        ControllerOperation.INTEGRITY_CHECK,
        ControllerOperation.REPORT_GENERATE,
        ControllerOperation.EXPORT_CSV,
        ControllerOperation.EXPORT_JSON,
        ControllerOperation.REPRODUCTION_REQUEST,
    } == CONTROLLER_OPERATIONS

    for role in SCIENTIFIC_PROCESS_ROLES:
        with pytest.raises(ProcessRoleDenied, match=role.value):
            guard_controller_process_launch(ProcessLaunchRequest(
                process_role=role,
                executable_identity=f"test:{role.value}",
                target=ProcessLaunchTarget.CONTROLLER_HOST,
                controller_operating_system="Darwin",
            ))
        guard_controller_process_launch(ProcessLaunchRequest(
            process_role=role,
            executable_identity=f"test:{role.value}",
            target=ProcessLaunchTarget.EXECUTION_WORKER,
            controller_operating_system="Darwin",
        ))


class _DiagnosticCliServices:
    def __init__(self, result: ControllerDiagnosticResult) -> None:
        self.result = result
        self.documents: list[Path] = []

    def diagnose_controller(self, document: Path) -> ControllerDiagnosticResult:
        self.documents.append(document)
        return self.result


def test_controller_diagnose_cli_names_detected_and_supported_pairs(tmp_path: Path) -> None:
    document = tmp_path / "configuration.yaml"
    document.write_text("configuration: placeholder\n", encoding="utf-8")
    configuration = _controller_configuration()
    result = ControllerDiagnosticService(
        host_probe=lambda: ControllerHostPair(
            operating_system="Darwin", macos_release="15.0", architecture="arm64"
        )
    ).check(configuration)
    services = _DiagnosticCliServices(result)

    invocation = CliRunner().invoke(
        cli.app,
        ["controller", "diagnose", str(document)],
        obj=services,
    )

    assert invocation.exit_code == 1
    assert "detected: Darwin 15.0/arm64" in invocation.stdout
    assert "supported: 14.0/arm64" in invocation.stdout
    assert "correction:" in invocation.stdout
    assert services.documents == [document]
