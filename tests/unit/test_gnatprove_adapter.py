from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from scbench.adapters import Capability, CapabilityReport, ToolAdapter
from scbench.adapters.gnatprove import (
    DEFAULT_MANIFEST,
    GnatproveAdapter,
    GnatproveExplicitLimits,
    LibadalangUnavailableError,
    ProverDefinition,
    StageCapabilityError,
    configured_aliases_from_why3_conf,
    controlled_argv,
    detect_escape_hatches,
    inspect_project_switches,
    parse_gnatprove_out,
    parse_spark,
    plan_solver_sweep,
    plan_stage_layout,
    resolve_prover_definition,
    resolve_switch_precedence,
    scan_construct_spans,
    verify_archived_inputs_were_sent,
)
from scbench.adapters.gnatprove.parsers import discover_solver_inputs
from scbench.adapters.gnatprove.source import SourceAnalysisError, extract_specification
from scbench.adapters.protocol import ControlledStrategyModeKind
from scbench.core import GoalCategory, GoalOutcome, Hash

GOLDEN = Path(__file__).parents[1] / "golden" / "gnatprove" / "parser-contract"


def test_default_manifest_is_explicit_but_every_concrete_capability_is_unproven() -> None:
    adapter = GnatproveAdapter()

    assert isinstance(adapter, ToolAdapter)
    assert DEFAULT_MANIFEST.capabilities.available() == frozenset()
    assert DEFAULT_MANIFEST.normal_exit_statuses == frozenset({0})
    argv = next(item.argv for item in DEFAULT_MANIFEST.command_templates if item.template_id == "controlled-verify")
    assert not any(argument.startswith("--level") for argument in argv)
    for required in ("--proof=per_check", "--debug-save-vcs", "--report=statistics"):
        assert required in argv
    assert "--why3-conf={why3_conf}" in argv
    assert {item.kind for item in DEFAULT_MANIFEST.state_locations} >= {"proof-cache", "solution-session", "manifest"}
    replay_sources = [item for item in DEFAULT_MANIFEST.proof_affecting_switch_sources if item.switch_name == "--replay"]
    assert {item.source_kind for item in replay_sources} == {"command-line", "project-file"}
    assert {item.precedence for item in replay_sources} == {50, 100}


def test_controlled_command_has_one_prover_equal_explicit_limits_and_no_level() -> None:
    argv = controlled_argv(
        project_file="fixture.gpr",
        prover="scbench-cvc5",
        limits=GnatproveExplicitLimits(timeout_seconds=3, steps=400, memlimit_mb=512, jobs=2),
        why3_conf="/scbench/config/why3.conf",
        cache_dir="/scbench/cache/cold",
    )

    assert argv.count("--prover=scbench-cvc5") == 1
    assert "--timeout=3" in argv
    assert "--steps=400" in argv
    assert "--memlimit=512" in argv
    assert argv[argv.index("-j") + 1] == "2"
    assert not any(item.startswith("--level") for item in argv)
    assert "--memcached-server=file:/scbench/cache/cold" in argv


@pytest.mark.parametrize("path", ["~/.why3.conf", "/root/.why3.conf", "/home/user/.config/why3/why3.conf", "relative.conf"])
def test_controlled_command_rejects_home_or_implicit_why3_configuration(path: str) -> None:
    with pytest.raises(ValueError, match="Why3 configuration|absolute path"):
        controlled_argv(
            project_file="fixture.gpr", prover="solver",
            limits=GnatproveExplicitLimits(1, 1, 1, 1),
            why3_conf=path, cache_dir="/cache",
        )


def test_controlled_adapter_plan_requires_explicit_pilot_fallback_when_stage_fixture_is_unproven() -> None:
    adapter = GnatproveAdapter()
    settings = {
        "prover_settings": {"solvers": ("scbench-cvc5",)},
        "pilot_run": False,
    }

    with pytest.raises(StageCapabilityError, match="only Pilot"):
        adapter.plan_controlled_strategy(None, settings)

    pilot = adapter.plan_controlled_strategy(None, {**settings, "pilot_run": True})
    assert pilot.capability_fixture_hash == Hash.from_hex("0" * 64)


def test_project_switches_are_inspected_and_command_line_has_documented_precedence() -> None:
    source = {
        "fixture.gpr": '''project Fixture is
   package Prove is
      for Proof_Switches ("Ada") use
        ("--prover=project-z3", "--timeout=9", "--replay", "-j", "4");
   end Prove;
end Fixture;
'''
    }
    project = inspect_project_switches(source)
    effective = resolve_switch_precedence(project, ("--prover=cli-cvc5", "--timeout=3", "-j", "2"))

    assert effective["--prover"] == "cli-cvc5"
    assert effective["--timeout"] == 3
    assert effective["-j"] == 2
    assert effective["--replay"] is True
    assert all(item.location.repo_path == "fixture.gpr" for item in project)


def test_built_in_alias_cannot_be_replaced_by_explicit_why3_configuration() -> None:
    builtin = ProverDefinition("z3", "/opt/spark/z3", ("/opt/spark/z3", "--version"), builtin=True)
    configured = ProverDefinition("z3", "/opt/scbench/solvers/bin/z3", ("/opt/scbench/solvers/bin/z3", "--version"))

    assert resolve_prover_definition("z3", builtins={"z3": builtin}, configured={"z3": configured}) is builtin

    aliases = configured_aliases_from_why3_conf('''[prover]
name = "scbench-z3"
command = "/opt/scbench/solvers/bin/z3 -smt2 %f"
driver = "z3_471"
''')
    assert aliases["scbench-z3"].executable_path == "/opt/scbench/solvers/bin/z3"
    assert not aliases["scbench-z3"].builtin


def test_cold_cache_plan_preserves_committed_state_and_replay_is_proof_affecting() -> None:
    adapter = GnatproveAdapter()
    cold = adapter.proof_cache_plan(".", "solver-sweep")
    warm = adapter.proof_cache_plan(".", "normal")

    assert cold.clear_locations == ("file-memcached-cache",)
    assert cold.preserve_solution_state
    assert warm.clear_locations == ()
    assert any(item.switch_name == "--replay" for item in adapter.manifest.proof_affecting_switch_sources)


def test_sweep_preserves_solver_order_equal_limits_and_isolates_each_cache() -> None:
    limits = GnatproveExplicitLimits(2, 100, 256, 1)
    plans = plan_solver_sweep(
        ("scbench-cvc5", "scbench-z3"), project_file="fixture.gpr",
        limits=limits, why3_conf="/scbench/config/why3.conf",
    )

    assert [plan.plan_id for plan in plans] == [
        "gnatprove-sweep-000-scbench-cvc5",
        "gnatprove-sweep-001-scbench-z3",
    ]
    first, second = (plan.stages[0].argv for plan in plans)
    assert "--prover=scbench-cvc5" in first and "--prover=scbench-z3" in second
    common = {"--timeout=2", "--steps=100", "--memlimit=256", "--debug-save-vcs", "--report=statistics"}
    assert common <= set(first) and common <= set(second)
    assert next(item for item in first if item.startswith("--memcached-server=")) != next(item for item in second if item.startswith("--memcached-server="))

    inputs, issues = discover_solver_inputs(GOLDEN / "solver-inputs")
    assert not issues
    assert verify_archived_inputs_were_sent(inputs) == ()


def test_construct_spans_and_escape_hatches_cover_required_gnatprove_constructs() -> None:
    source = {
        "unit.ads": '''package Unit with
  Global => (Input => X),
  Depends => (Y => X)
is
  procedure P (X : Integer) with Pre => X > 0;
end Unit;
''',
        "unit.adb": '''procedure Unit is
begin
   pragma Assume (X > 0);
   pragma Annotate (GNATprove, False_Positive, "reviewed");
   pragma Annotate (GNATprove, Intentional, "reviewed");
   pragma SPARK_Mode (Off);
   Hidden_Call;
   pragma SPARK_Mode (On);
end Unit;
''',
    }
    spans = scan_construct_spans(source)
    escapes = detect_escape_hatches(source)

    assert {span.construct_kind for span in spans} >= {"global", "depends", "pre"}
    assert {span.selected_line_class.value for span in spans} >= {"flow contract", "specification"}
    assert {item.kind for item in escapes} == {
        "pragma Assume", "pragma Annotate False_Positive", "pragma Annotate Intentional", "SPARK_Mode Off"
    }
    spark_off = next(item for item in escapes if item.kind == "SPARK_Mode Off")
    assert spark_off.locations[0].line == 6
    assert spark_off.locations[0].end_line == 8


def test_name_resolved_extraction_fails_closed_without_libadalang_or_on_dependency_failure() -> None:
    source = {
        "p.ads": "package P is\n function Helper return Boolean;\n procedure Run with Pre => Helper;\nend P;\n"
    }
    if importlib.util.find_spec("libadalang") is None:
        with pytest.raises(LibadalangUnavailableError, match="fails closed"):
            extract_specification(source)
    else:
        try:
            extracted = extract_specification(source)
        except SourceAnalysisError as error:
            assert "Libadalang" in str(error) or "dependency" in str(error)
        else:
            assert extracted.specification_hash.state == "unavailable"
            assert extracted.unresolved_dependencies


def test_stage_layout_refuses_scored_run_and_marks_unproven_pilot_fallback() -> None:
    argv = ("gnatprove", "-P", "fixture.gpr")
    with pytest.raises(StageCapabilityError, match="only Pilot"):
        plan_stage_layout(argv, DEFAULT_MANIFEST.capabilities, pilot_run=False)

    pilot = plan_stage_layout(argv, DEFAULT_MANIFEST.capabilities, pilot_run=True)
    assert pilot.pilot_only
    assert {item.child_phase for item in pilot.child_outputs} == {"gnat2why", "gnatwhy3-and-provers"}
    assert len({item.mount for item in pilot.child_outputs}) == 2

    evidence = Hash.from_hex("1" * 64)
    proven = CapabilityReport(
        controlled_strategy_modes=frozenset({ControlledStrategyModeKind.GNATPROVE_EXPLICIT}),
        effective_limits=True,
        stage_separation=True,
        tool_native_sweep=True,
        direct_execution_equivalence=False,
        runtime_closure=False,
        name_resolved_specification_extraction=False,
        tool_reported_justifications=False,
        spark_parseability=False,
        tracer_support=False,
        fixture_evidence={Capability.STAGE_SEPARATION: evidence},
    )
    scored = plan_stage_layout(argv, proven, pilot_run=False)
    assert not scored.pilot_only
    assert scored.capability_evidence == evidence.hex


def test_partial_output_and_spark_capability_gate_fail_closed() -> None:
    partial = parse_gnatprove_out((GOLDEN / "partial.out").read_bytes())
    assert partial.goals[0].outcome is None
    assert any(issue.code == "missing-status" for issue in partial.issues)

    payload = (GOLDEN / "results.spark").read_bytes()
    gated = parse_spark(payload, capability_passed=False)
    enabled = parse_spark(payload, capability_passed=True)
    assert not gated.parsed_spark and gated.goals == ()
    assert enabled.parsed_spark
    assert enabled.goals[0].outcome == GoalOutcome.PROVED
    assert enabled.flow_checks[0].category == GoalCategory.FLOW
