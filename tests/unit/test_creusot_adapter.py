from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from pathlib import Path

import pytest

from scbench.adapters import Capability, CapabilityReport, ToolAdapter
from scbench.adapters.creusot import (
    DEFAULT_MANIFEST,
    CompilerResolvedAnalysisError,
    ControlledCreusotSettings,
    CreusotAdapter,
    StageCapabilityError,
    StrategyCapabilityError,
    Why3findCalibration,
    borrow_attribution,
    build_manifest,
    classify_lines,
    constrained_why3find_argv,
    cross_check_trusted_items,
    detect_escape_hatches,
    extract_specification,
    generate_source_mutation,
    inspect_cargo_build_policy,
    plan_controlled_strategy,
    plan_solver_sweep,
    plan_stage_layout,
    parse_why3_configuration,
    probe_configured_solvers,
    scan_construct_spans,
)
from scbench.adapters.protocol import ControlledStrategyModeKind
from scbench.core import Hash, MutationKind

GOLDEN = Path(__file__).parents[1] / "golden" / "creusot" / "parser-contract"


def digest(label: str) -> Hash:
    return Hash.from_hex(hashlib.sha256(label.encode()).hexdigest())


def proven_report(*, stage: bool = False) -> CapabilityReport:
    fixture = digest("real-pinned-fixture")
    evidence = {
        Capability.CONTROLLED_STRATEGY: fixture,
        Capability.EFFECTIVE_LIMITS: fixture,
        Capability.TOOL_NATIVE_SWEEP: fixture,
    }
    if stage:
        evidence[Capability.STAGE_SEPARATION] = fixture
    return CapabilityReport(
        controlled_strategy_modes=frozenset({
            ControlledStrategyModeKind.CONSTRAINED_WHY3FIND,
            ControlledStrategyModeKind.HARNESS_DRIVEN_WHY3,
        }),
        effective_limits=True,
        stage_separation=stage,
        tool_native_sweep=True,
        direct_execution_equivalence=False,
        runtime_closure=False,
        name_resolved_specification_extraction=False,
        tool_reported_justifications=False,
        tracer_support=False,
        fixture_evidence=evidence,
    )


def source_names() -> dict[str, list[str]]:
    return DEFAULT_MANIFEST.source_analysis_rule_definitions["names"]["creusot-release-manifest-names"]


def test_manifest_records_release_sensitive_commands_state_and_no_unproven_capabilities() -> None:
    adapter = CreusotAdapter()

    assert isinstance(adapter, ToolAdapter)
    assert DEFAULT_MANIFEST.capabilities.available() == frozenset()
    commands = {item.template_id: item.argv for item in DEFAULT_MANIFEST.command_templates}
    assert commands["cargo-creusot"] == ("cargo", "creusot")
    assert "--only=coma" in commands["only-coma"]
    assert "--only=prove" in commands["only-prove"]
    assert "--replay" in commands["replay"] and "-r" in commands["replay"]
    assert {"-u", "-f", "-r", "--no-cache", "-j", "-t"} <= {
        item.switch_name for item in DEFAULT_MANIFEST.proof_affecting_switch_sources
    }
    states = {item.location_id: item.kind for item in DEFAULT_MANIFEST.state_locations}
    assert states == {
        "why3find-cache": "proof-cache",
        "proof-json": "solution-certificate",
        "calibration": "source",
    }
    assert DEFAULT_MANIFEST.fixture_suite_hash.hex == hashlib.sha256(
        b"creusot-representative-parser-contract-v1"
    ).hexdigest()


def test_manifest_refuses_capability_claim_without_real_pinned_fixture_identity() -> None:
    with pytest.raises(ValueError, match="real pinned-binary fixture-suite hash"):
        build_manifest(tool_version="creusot-test", capabilities=proven_report())

    with pytest.raises(ValueError, match="concrete pinned Tool version"):
        build_manifest(
            capabilities=proven_report(),
            fixture_suite_hash=digest("captured-suite"),
        )


def test_controlled_strategy_refuses_unproven_modes_and_encodes_one_round_without_tactics() -> None:
    settings = ControlledCreusotSettings(solver="cvc5", time_seconds=Decimal("2.5"))
    with pytest.raises(StrategyCapabilityError, match="unproven"):
        plan_controlled_strategy(
            ControlledStrategyModeKind.CONSTRAINED_WHY3FIND,
            settings,
            DEFAULT_MANIFEST.capabilities,
        )

    constrained = plan_controlled_strategy(
        ControlledStrategyModeKind.CONSTRAINED_WHY3FIND,
        settings,
        proven_report(),
    )
    proof = constrained.stages[0]
    assert proof.argv == constrained_why3find_argv(settings)
    assert proof.environment["SCBENCH_WHY3FIND_SOLVER"] == "cvc5"
    assert proof.environment["SCBENCH_WHY3FIND_ROUNDS"] == "1"
    assert proof.environment["SCBENCH_WHY3FIND_TACTICS"] == "disabled"
    assert proof.environment["SCBENCH_WHY3FIND_SPLITTING"] == "disabled"
    assert not constrained.transformations_enabled and not constrained.splitting_enabled


def test_both_controlled_modes_keep_fixed_limit_and_harness_mode_ignores_calibration_scaling() -> None:
    harness_settings = ControlledCreusotSettings(
        solver="z3",
        time_seconds=Decimal("3"),
        calibration_velocity=Decimal("2"),
    )
    harness = plan_controlled_strategy(
        ControlledStrategyModeKind.HARNESS_DRIVEN_WHY3,
        harness_settings,
        proven_report(),
    )
    assert [stage.stage_id for stage in harness.stages] == ["frontend", "proof"]
    assert harness.stages[0].argv[-1] == "--only=coma"
    assert harness.stages[1].argv[harness.stages[1].argv.index("--solver") + 1] == "z3"
    assert harness.stages[1].argv[harness.stages[1].argv.index("--limit") + 1] == "3"
    assert "--no-transform" in harness.stages[1].argv

    with pytest.raises(ValueError, match="velocity 1"):
        plan_controlled_strategy(
            ControlledStrategyModeKind.CONSTRAINED_WHY3FIND,
            harness_settings,
            proven_report(),
        )


def test_proof_json_modes_cache_plan_and_out_of_box_mode_are_explicit() -> None:
    assert constrained_why3find_argv(ControlledCreusotSettings("cvc5", Decimal(1), proof_mode="update"))[4] == "-u"
    assert constrained_why3find_argv(ControlledCreusotSettings("cvc5", Decimal(1), proof_mode="fresh"))[4] == "-f"
    assert constrained_why3find_argv(ControlledCreusotSettings("cvc5", Decimal(1), proof_mode="replay"))[4] == "-r"

    adapter = CreusotAdapter()
    cold = adapter.proof_cache_plan(".", "solver-sweep")
    warm = adapter.proof_cache_plan(".", "normal")
    assert cold.clear_locations == ("why3find-cache",) and cold.preserve_solution_state
    assert warm.clear_locations == () and warm.preserve_solution_state
    out_of_box = adapter.plan_verification(
        {"experimental_condition": "out-of-the-box"},
        {"proof_mode": "fresh"},
    )
    assert out_of_box.stages[0].argv == ("cargo", "creusot", "--", "-f")


def test_calibration_rounds_up_scaled_limits() -> None:
    calibration = Why3findCalibration(
        calibration_hash=digest("calibration"),
        local_velocity=Decimal("1.3333"),
        reference_velocity=Decimal("1"),
    )
    assert calibration.effective_seconds(Decimal("2")) == Decimal("2.667")


def test_why3_configuration_probe_resolves_executable_and_runtime_closure(tmp_path: Path) -> None:
    binary = tmp_path / "opt" / "solvers" / "cvc5"
    binary.parent.mkdir(parents=True)
    binary.write_text("#!/bin/sh\necho cvc5-1.2.3\n", encoding="utf-8")
    binary.chmod(0o755)
    definitions = parse_why3_configuration('''[prover]
name = "cvc5"
command = "/opt/solvers/cvc5 --lang smt2 %f"
driver = "cvc5.drv"
''')

    resolved = probe_configured_solvers(
        ("cvc5",), definitions,
        namespace_root=tmp_path,
        image_manifest_digest=digest("creusot-image"),
    )

    assert len(resolved) == 1
    assert resolved[0].reported_version == "cvc5-1.2.3"
    assert resolved[0].executable_path == "/opt/solvers/cvc5"
    assert resolved[0].runtime_closure.entries[0].role == "executable"
    assert resolved[0].runtime_closure.closure_hash != digest("creusot-image")


def test_solver_sweep_preserves_solver_order_and_one_independent_pass_per_solver() -> None:
    plans = plan_solver_sweep(
        ("cvc5", "z3", "alt-ergo"),
        mode=ControlledStrategyModeKind.HARNESS_DRIVEN_WHY3,
        time_seconds=Decimal("2"),
        capabilities=proven_report(),
    )

    assert [plan.plan_id for plan in plans] == [
        "creusot-sweep-000-cvc5",
        "creusot-sweep-001-z3",
        "creusot-sweep-002-alt-ergo",
    ]
    assert [plan.stages[-1].argv[plan.stages[-1].argv.index("--solver") + 1] for plan in plans] == [
        "cvc5", "z3", "alt-ergo"
    ]
    assert all(plan.stages[-1].argv[plan.stages[-1].argv.index("--limit") + 1] == "2" for plan in plans)


def test_compiler_resolved_extraction_fails_closed_and_syntax_only_is_pilot_only() -> None:
    source = {"src/lib.rs": "#[requires(x > 0)]\nfn f(x: i32) {}\n"}
    with pytest.raises(CompilerResolvedAnalysisError, match="syntax-only extraction is forbidden"):
        extract_specification(source, names=source_names())

    pilot = extract_specification(source, pilot_run=True, names=source_names())
    assert pilot.extraction_mode == "syntax-only"
    assert len(pilot.elements) == 1
    assert pilot.specification_hash.state == "value"


def test_compiler_resolved_extraction_requires_transitively_selected_or_declared_dependencies() -> None:
    source = {"src/lib.rs": "fn f() {}\n"}
    unresolved = {
        "schema_version": "creusot-resolved-source-v1",
        "tool_version": "creusot-pinned",
        "elements": [{
            "identity": "crate::contract",
            "kind": "requires",
            "resolved_tokens": "requires(crate::helper())",
            "span": {"file": "src/lib.rs", "line": 1},
            "dependencies": [{"identity": "crate::helper", "resolved": True}],
        }],
    }
    missing = extract_specification(source, resolved_output=unresolved, expected_tool_version="creusot-pinned")
    assert missing.unresolved_dependencies == ("crate::helper",)
    assert missing.specification_hash.state == "unavailable"

    complete = dict(unresolved)
    complete["declared_specification_dependencies"] = ["crate::helper"]
    extracted = extract_specification(source, resolved_output=complete, expected_tool_version="creusot-pinned")
    assert extracted.unresolved_dependencies == ()
    assert extracted.specification_hash.state == "value"


def test_manifest_driven_construct_escape_borrow_and_trusted_item_evidence() -> None:
    source = {
        "src/lib.rs": """#[creusot::requires(x > 0)]
#[creusot::trusted]
fn trusted(x: i32) { prophecy!(x); }
#[creusot::extern_spec]
fn external();
#[cfg(feature = \"hidden\")]
unsafe fn hidden() {}
end_borrow!(x);
"""
    }
    spans = scan_construct_spans(source, names=source_names())
    escapes = detect_escape_hatches(source, names=source_names())
    classified = classify_lines(source, names=source_names())

    assert {span.construct_kind for span in spans} >= {"requires", "borrow:prophecy", "borrow:end_borrow"}
    assert {item.kind for item in escapes} == {
        "trusted-item", "external-specification", "configuration-excluded", "unsafe-code"
    }
    assert classified.line_classes["src/lib.rs"][2].value == "trusted escape hatch"
    goals, locations = borrow_attribution(
        spans,
        {"G1": "prophecy final value", "G2": "ordinary postcondition"},
        names=("prophecy", "end-borrow"),
    )
    assert goals == frozenset({"G1"}) and len(locations) == 2

    trusted, unmatched = cross_check_trusted_items(
        escapes,
        ({"file": "src/lib.rs", "line": 2, "kind": "trusted"}, {"file": "src/lib.rs", "line": 99}),
    )
    assert trusted[0].matched_candidate_id is not None
    assert trusted[1].matched_candidate_id is None
    assert "src/lib.rs:99" in unmatched


def test_compiler_resolved_source_mutations_are_deterministic() -> None:
    resolved = {
        "schema_version": "creusot-resolved-source-v1",
        "elements": [],
        "renameable_identifiers": ["alpha"],
        "reorderable_declarations": [[
            {"file": "src/lib.rs", "line": 1},
            {"file": "src/lib.rs", "line": 2},
        ]],
    }
    source = {
        "src/lib.rs": "fn alpha() {}\nfn beta() {}\n",
        ".scbench/creusot-resolved-source.json": json.dumps(resolved),
    }
    renamed = generate_source_mutation(source, MutationKind.SOURCE_IDENTIFIER_RENAMING, 7)
    reordered = generate_source_mutation(source, MutationKind.SOURCE_DECLARATION_REORDERING, 7)

    assert "alpha_scbench_7" in renamed.files["src/lib.rs"]
    assert reordered.files["src/lib.rs"].splitlines() == ["fn beta() {}", "fn alpha() {}"]


def test_build_inspection_reports_scripts_proc_macros_sources_lock_and_vendor_hashes(tmp_path: Path) -> None:
    (tmp_path / "vendor" / "derive-me" / "src").mkdir(parents=True)
    (tmp_path / ".scbench").mkdir()
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "lib.rs").write_text("pub fn f() {}\n", encoding="utf-8")
    (tmp_path / "build.rs").write_text("fn main() {}\n", encoding="utf-8")
    (tmp_path / "Cargo.toml").write_text(
        '[package]\nname="fixture"\nversion="0.1.0"\nbuild="build.rs"\n\n[dependencies]\nderive-me={path="vendor/derive-me", version="1.2.3"}\n',
        encoding="utf-8",
    )
    (tmp_path / "vendor" / "derive-me" / "Cargo.toml").write_text(
        '[package]\nname="derive-me"\nversion="1.2.3"\n[lib]\nproc-macro=true\n',
        encoding="utf-8",
    )
    (tmp_path / "vendor" / "derive-me" / "src" / "lib.rs").write_text("extern crate proc_macro;\n", encoding="utf-8")
    lock = 'version = 3\n\n[[package]]\nname = "derive-me"\nversion = "1.2.3"\n'
    (tmp_path / "Cargo.lock").write_text(lock, encoding="utf-8")
    lock_hash = hashlib.sha256(lock.encode()).hexdigest()
    (tmp_path / ".scbench" / "cargo-lock.sha256").write_text(lock_hash + "\n", encoding="utf-8")
    (tmp_path / "proof.json").write_text('{"mode":"update","goals":[]}\n', encoding="utf-8")

    inspection = inspect_cargo_build_policy(tmp_path)

    assert {item.repo_path for item in inspection.build_scripts} >= {"build.rs", "Cargo.toml"}
    dependency = inspection.dependencies[0]
    assert dependency.name == "derive-me" and dependency.version == "1.2.3"
    assert dependency.inside_source_snapshot and dependency.procedural_macro
    assert dependency.vendored_content_hash is not None
    assert inspection.lockfile is not None
    assert inspection.lockfile.content_hash == inspection.lockfile.expected_content_hash
    assert inspection.lockfile.matches_vendored_snapshot
    assert inspection.proof_affecting_settings[0].value == "update"


def test_stage_layout_refuses_unproven_scored_run_and_keeps_coma_read_only_for_proof() -> None:
    with pytest.raises(StageCapabilityError, match="only Pilot"):
        plan_stage_layout(
            ("cargo", "creusot", "--only=coma"),
            ("cargo", "creusot", "--only=prove"),
            DEFAULT_MANIFEST.capabilities,
            pilot_run=False,
        )

    plan = plan_stage_layout(
        ("cargo", "creusot", "--only=coma"),
        ("cargo", "creusot", "--only=prove"),
        proven_report(stage=True),
        pilot_run=False,
    )
    frontend, proof = plan.stages
    assert frontend.stage_id == "frontend" and proof.stage_id == "proof"
    assert "/scbench/output/coma" in frontend.writable_outputs
    assert "/scbench/output/coma" in proof.read_only_inputs
    assert "/scbench/output/coma" not in proof.writable_outputs
