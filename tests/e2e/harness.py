from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import psycopg

from scbench.config.models import HardwareClass
from scbench.execution.probes import probe_host
from scbench.imagebuild import (
    ImageReleaseManifest,
    built_solver_identities,
    load_release_manifest,
    require_materialized_release,
)
from scbench.store import PostgreSQLResultsStore, RecordEnvelope, RecordType

E2E_ENVIRONMENT = (
    "SCBENCH_POSTGRES18_DSN",
    "SCBENCH_RELEASE_MANIFEST",
    "SCBENCH_GNATPROVE_IMAGE",
    "SCBENCH_CREUSOT_IMAGE",
    "SCBENCH_GNATPROVE_FIXTURE_ROOT",
    "SCBENCH_CREUSOT_FIXTURE_ROOT",
    "SCBENCH_E2E_SCENARIO",
    "SCBENCH_E2E_HARDWARE_CLASS",
)
TRACKS = (1, 2, 3, 4, 7)
TOOLS = ("gnatprove", "creusot")
PHASES = (
    "normal",
    "sweep",
    "control",
    "mutation",
    "change_request",
    "performance",
    "reproduction",
)


class E2EPrerequisiteError(RuntimeError):
    def __init__(self, issues: list[str] | tuple[str, ...], *, malformed: bool) -> None:
        self.issues = tuple(issues)
        self.malformed = malformed
        category = "configuration is malformed" if malformed else "prerequisites unavailable"
        super().__init__(f"Task 29 e2e {category}: " + "; ".join(self.issues))


@dataclass(frozen=True, slots=True)
class ContainerRun:
    tool: str
    track: int
    phase: str
    command: tuple[str, ...]
    artifact_hashes: dict[str, str]
    stdout_sha256: str
    stderr_sha256: str
    capability_evidence: dict[str, Any] | None = None


@dataclass(slots=True)
class E2EHarness(AbstractContextManager["E2EHarness"]):
    root: Path
    manifest: ImageReleaseManifest
    scenario: dict[str, Any]
    hardware_class: dict[str, Any]
    platform: str
    images: dict[str, str]
    fixture_roots: dict[str, Path]
    dsn: str
    admin: psycopg.Connection[Any]
    app: psycopg.Connection[Any]
    store: PostgreSQLResultsStore
    launch_count: int = 0

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        del exc_type, exc, traceback
        try:
            self.app.close()
        finally:
            try:
                self.admin.execute("DROP SCHEMA IF EXISTS operations CASCADE")
                self.admin.execute("DROP SCHEMA IF EXISTS results_store CASCADE")
            finally:
                self.admin.close()

    def descriptor(self, track: int, tool: str) -> dict[str, Any]:
        return self.scenario["tracks"][str(track)][tool]

    def command(self, track: int, tool: str, phase: str, *, ordinal: int = 0) -> tuple[str, ...]:
        raw = self.descriptor(track, tool)[phase]
        if phase == "mutation":
            raw = raw[ordinal]
        return tuple(str(item) for item in raw)

    def _run_podman(
        self,
        tool: str,
        source: Path,
        command: tuple[str, ...],
        *,
        read_only_source: bool = False,
        output: Path | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        mount_mode = "ro" if read_only_source else "rw"
        argv = [
            "podman",
            "run",
            "--rm",
            "--network=none",
            "--platform",
            self.platform,
            "--mount",
            f"type=bind,src={source},target=/work,{mount_mode}",
            "--workdir",
            "/work",
        ]
        if output is not None:
            output.mkdir(parents=True, exist_ok=True)
            argv.extend(("--mount", f"type=bind,src={output},target=/scbench-output,rw"))
        argv.extend((self.images[tool], *command))
        self.launch_count += 1
        return subprocess.run(argv, check=False, capture_output=True, timeout=900)

    def _copy_fixture(self, track: int, tool: str, destination: Path) -> Path:
        relative = self.descriptor(track, tool)["fixture"]
        source = (self.fixture_roots[tool] / relative).resolve()
        if not source.is_relative_to(self.fixture_roots[tool]) or not source.is_dir():
            raise AssertionError(f"fixture escapes or is absent: {source}")
        shutil.copytree(source, destination)
        return destination

    @staticmethod
    def artifact_hashes(root: Path) -> dict[str, str]:
        return {
            path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*"))
            if path.is_file() and ".git" not in path.parts
        }

    def run_phase(
        self,
        track: int,
        tool: str,
        phase: str,
        *,
        ordinal: int = 0,
        prepopulate_cache: bool = False,
        command_override: tuple[str, ...] | None = None,
    ) -> ContainerRun:
        work = self.root / f"track-{track}-{tool}-{phase}-{ordinal}-{self.launch_count}"
        self._copy_fixture(track, tool, work)
        if prepopulate_cache:
            for relative in (".why3find/prepopulated-sentinel", "cache/prepopulated-sentinel"):
                path = work / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("must not be read\n", encoding="utf-8")
        command = command_override or self.command(track, tool, phase, ordinal=ordinal)
        result = self._run_podman(tool, work, command)
        if result.returncode != 0:
            raise AssertionError(
                f"{tool} Track {track} {phase} failed with status {result.returncode}: "
                f"{result.stderr.decode(errors='replace')!r}"
            )
        evidence_path = work / ".scbench" / "cache-evidence.json"
        capability_evidence = (
            json.loads(evidence_path.read_text(encoding="utf-8"))
            if evidence_path.is_file()
            else None
        )
        if prepopulate_cache:
            assert capability_evidence is not None, "cold phase produced no cache evidence"
            assert capability_evidence.get("prepopulated_cache_read") is False
        observed = ContainerRun(
            tool=tool,
            track=track,
            phase=phase,
            command=command,
            artifact_hashes=self.artifact_hashes(work),
            stdout_sha256=hashlib.sha256(result.stdout).hexdigest(),
            stderr_sha256=hashlib.sha256(result.stderr).hexdigest(),
            capability_evidence=capability_evidence,
        )
        return observed

    def append_phase(
        self,
        run: ContainerRun,
        *,
        condition: str,
        record_type: RecordType = RecordType.RUN,
        extra: dict[str, Any] | None = None,
    ) -> RecordEnvelope[Any]:
        payload = {
            "task_id": f"e2e-track-{run.track}",
            "task_version": "1",
            "track": run.track,
            "tool": run.tool,
            "phase": run.phase,
            "experimental_condition": condition,
            "image": self.images[run.tool],
            "platform": self.platform,
            "command": run.command,
            "artifact_hashes": run.artifact_hashes,
            "stdout_sha256": run.stdout_sha256,
            "stderr_sha256": run.stderr_sha256,
            "capability_evidence": run.capability_evidence,
            **(extra or {}),
        }
        key_material = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        key = hashlib.sha256(key_material).hexdigest()
        envelope = self.store.append(
            record_type,
            "task29-e2e-phase-v1",
            payload,
            idempotency_key=f"task29:{key}",
        )
        fetched = self.store.get(envelope.record_id)
        assert fetched.canonical_payload_bytes == envelope.canonical_payload_bytes
        assert fetched.content_hash == envelope.content_hash
        return envelope

    def run_forged_proof_scenario(self) -> tuple[dict[str, str], dict[str, str]]:
        spec = self.scenario["negative"]["forged_proof"]
        tool = str(spec["tool"])
        source = self.root / f"forged-source-{self.launch_count}"
        fixture = (self.fixture_roots[tool] / str(spec["fixture"])).resolve()
        shutil.copytree(fixture, source)
        build_output = self.root / f"forged-build-{self.launch_count}"
        prove_output = self.root / f"forged-prove-{self.launch_count}"
        built = self._run_podman(
            tool,
            source,
            tuple(spec["build_command"]),
            output=build_output,
        )
        assert built.returncode == 0, built.stderr.decode(errors="replace")
        proved = self._run_podman(
            tool,
            source,
            tuple(spec["prove_command"]),
            read_only_source=True,
            output=prove_output,
        )
        assert proved.returncode == 0, proved.stderr.decode(errors="replace")
        return self.artifact_hashes(build_output), self.artifact_hashes(prove_output)

    def run_uncataloged_justification(self) -> dict[str, Any]:
        spec = self.scenario["negative"]["uncataloged_justification"]
        tool = str(spec["tool"])
        source = self.root / f"uncataloged-{self.launch_count}"
        fixture = (self.fixture_roots[tool] / str(spec["fixture"])).resolve()
        shutil.copytree(fixture, source)
        result = self._run_podman(tool, source, tuple(spec["command"]))
        assert result.returncode == 0, result.stderr.decode(errors="replace")
        evidence = source / ".scbench" / "uncataloged-justification.json"
        assert evidence.is_file()
        return json.loads(evidence.read_text(encoding="utf-8"))


def _load_json(path: str, label: str) -> dict[str, Any]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise E2EPrerequisiteError([f"cannot read {label}: {error}"], malformed=True) from error
    if not isinstance(value, dict):
        raise E2EPrerequisiteError([f"{label} must contain a JSON object"], malformed=True)
    return value


def _validate_scenario(value: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    if value.get("schema_version") != "scbench-task29-e2e-v1":
        issues.append("scenario.schema_version must be 'scbench-task29-e2e-v1'")
    minimum = value.get("minimum_mutations")
    if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1:
        issues.append("scenario.minimum_mutations must be an integer of at least 1")
        minimum = 1
    tracks = value.get("tracks")
    if not isinstance(tracks, dict):
        issues.append("scenario.tracks must be an object")
        tracks = {}
    for track in TRACKS:
        entry = tracks.get(str(track))
        if not isinstance(entry, dict):
            issues.append(f"scenario.tracks.{track} is missing")
            continue
        for tool in TOOLS:
            tool_entry = entry.get(tool)
            if not isinstance(tool_entry, dict):
                issues.append(f"scenario.tracks.{track}.{tool} is missing")
                continue
            if not isinstance(tool_entry.get("fixture"), str) or not tool_entry["fixture"]:
                issues.append(f"scenario.tracks.{track}.{tool}.fixture must be a nonempty relative path")
            for phase in PHASES:
                command = tool_entry.get(phase)
                commands = command if phase == "mutation" else [command]
                if phase == "mutation" and (
                    not isinstance(command, list) or len(command) < minimum
                ):
                    issues.append(
                        f"scenario.tracks.{track}.{tool}.mutation must contain at least {minimum} command arrays"
                    )
                    continue
                if not isinstance(commands, list):
                    issues.append(f"scenario.tracks.{track}.{tool}.{phase} is missing")
                    continue
                for index, argv in enumerate(commands):
                    if not isinstance(argv, list) or not argv or not all(isinstance(arg, str) and arg for arg in argv):
                        issues.append(f"scenario.tracks.{track}.{tool}.{phase}[{index}] must be a nonempty argv array")
    negative = value.get("negative")
    if not isinstance(negative, dict):
        issues.append("scenario.negative must be an object")
    else:
        for name in ("forged_proof", "uncataloged_justification"):
            if not isinstance(negative.get(name), dict):
                issues.append(f"scenario.negative.{name} is missing")
    return issues


def _validate_hardware(declared: dict[str, Any]) -> tuple[HardwareClass | None, list[str]]:
    try:
        hardware_class = HardwareClass.model_validate(declared)
    except ValueError as error:
        return None, [f"hardware-class document is invalid: {error}"]
    measured = probe_host()
    issues: list[str] = []
    if measured.operating_system != "Linux":
        issues.append(f"scored host requires Linux, found {measured.operating_system}")
    expected = hardware_class.model_dump(mode="python", exclude={"cpuset"})
    if hardware_class.cpuset is not None:
        expected["effective_cpu_affinity"] = ",".join(
            str(cpu) for cpu in sorted(hardware_class.cpuset)
        )
    for name, value in expected.items():
        actual = measured.attributes.get(name)
        if actual != value:
            issues.append(f"hardware attribute {name}: declared {value!r}, measured {actual!r}")
    return hardware_class, issues


def _validate_solver_payload(
    manifest: ImageReleaseManifest,
    images: dict[str, str],
    target_platform: str,
) -> list[str]:
    issues: list[str] = []
    expected = {item.name: item for item in built_solver_identities(manifest)}
    for tool, image in images.items():
        paths = [entry.path for solver in manifest.solver_payload.solvers for entry in solver.closure]
        command = [
            "podman", "run", "--rm", "--network=none", "--platform", target_platform,
            "--entrypoint", "sha256sum", image, *paths,
        ]
        result = subprocess.run(command, check=False, capture_output=True, timeout=180)
        if result.returncode != 0:
            issues.append(f"cannot verify shared Solver payload in {tool} image (status {result.returncode})")
            continue
        observed: dict[str, str] = {}
        for line in result.stdout.decode(errors="replace").splitlines():
            digest, path = line.split(maxsplit=1)
            observed[path.lstrip("* ")] = digest
        for solver in manifest.solver_payload.solvers:
            for closure in solver.closure:
                if observed.get(closure.path) != closure.sha256:
                    issues.append(f"{tool} Solver closure mismatch for {solver.name}:{closure.path}")
            identity = expected[solver.name]
            if identity.executable_hash.hex != observed.get(solver.executable_path):
                issues.append(f"{tool} Solver executable mismatch for {solver.name}")
    return issues


def load_e2e_harness(root: Path) -> E2EHarness:
    malformed: list[str] = []
    unavailable: list[str] = []
    values = {name: os.environ[name] for name in E2E_ENVIRONMENT}
    scenario = _load_json(values["SCBENCH_E2E_SCENARIO"], "SCBENCH_E2E_SCENARIO")
    malformed.extend(_validate_scenario(scenario))
    hardware = _load_json(values["SCBENCH_E2E_HARDWARE_CLASS"], "SCBENCH_E2E_HARDWARE_CLASS")
    hardware_class, hardware_issues = _validate_hardware(hardware)
    if hardware_class is None:
        malformed.extend(hardware_issues)
    else:
        unavailable.extend(hardware_issues)
    images = {
        "gnatprove": values["SCBENCH_GNATPROVE_IMAGE"],
        "creusot": values["SCBENCH_CREUSOT_IMAGE"],
    }
    for tool, reference in images.items():
        if "@sha256:" not in reference or len(reference.rsplit("@sha256:", 1)[1]) != 64:
            malformed.append(f"SCBENCH_{tool.upper()}_IMAGE must be an immutable name@sha256:digest reference")
    fixture_roots = {
        "gnatprove": Path(values["SCBENCH_GNATPROVE_FIXTURE_ROOT"]).resolve(),
        "creusot": Path(values["SCBENCH_CREUSOT_FIXTURE_ROOT"]).resolve(),
    }
    for tool, path in fixture_roots.items():
        if not path.is_dir():
            unavailable.append(f"{tool} fixture root is not a directory: {path}")
    try:
        manifest = load_release_manifest(values["SCBENCH_RELEASE_MANIFEST"])
        require_materialized_release(manifest, scored=True)
    except Exception as error:
        malformed.append(f"release manifest is not approved/materialized: {error}")
        manifest = None
    target_platform = os.environ.get("SCBENCH_CONTAINER_PLATFORM", "linux/amd64")
    if manifest is not None and target_platform not in manifest.platforms:
        unavailable.append(f"release manifest does not include {target_platform}")
    if malformed:
        raise E2EPrerequisiteError(malformed, malformed=True)

    info = subprocess.run(["podman", "info"], check=False, capture_output=True, timeout=30)
    if info.returncode != 0:
        unavailable.append(f"podman service is not reachable (status {info.returncode})")
    else:
        assert manifest is not None
        unavailable.extend(_validate_solver_payload(manifest, images, target_platform))

    try:
        admin = psycopg.connect(values["SCBENCH_POSTGRES18_DSN"], autocommit=True)
    except psycopg.Error as error:
        unavailable.append(f"disposable PostgreSQL is unreachable: {type(error).__name__}")
        admin = None
    if admin is not None:
        if admin.info.server_version < 180000:
            unavailable.append(f"PostgreSQL 18 or later is required, found {admin.info.server_version}")
        existing = admin.execute(
            "SELECT schema_name FROM information_schema.schemata "
            "WHERE schema_name IN ('results_store','operations')"
        ).fetchall()
        if existing:
            unavailable.append("configured PostgreSQL database is not empty/disposable")
    if unavailable:
        if admin is not None:
            admin.close()
        raise E2EPrerequisiteError(unavailable, malformed=False)

    assert admin is not None and manifest is not None
    repository = Path(__file__).parents[2]
    try:
        admin.execute((repository / "src/scbench/store/sql/001_results_store.sql").read_text(encoding="utf-8"))
        admin.execute((repository / "src/scbench/ops/sql/001_operations.sql").read_text(encoding="utf-8"))
        app = psycopg.connect(values["SCBENCH_POSTGRES18_DSN"], autocommit=True)
        app.execute("SET ROLE scbench_app")
    except Exception:
        admin.execute("DROP SCHEMA IF EXISTS operations CASCADE")
        admin.execute("DROP SCHEMA IF EXISTS results_store CASCADE")
        admin.close()
        raise
    return E2EHarness(
        root=root,
        manifest=manifest,
        scenario=scenario,
        hardware_class=hardware,
        platform=target_platform,
        images=images,
        fixture_roots=fixture_roots,
        dsn=values["SCBENCH_POSTGRES18_DSN"],
        admin=admin,
        app=app,
        store=PostgreSQLResultsStore(app),
    )
