from __future__ import annotations

import hashlib
import json
from pathlib import Path

from scbench.adapters.creusot import (
    CreusotNormalizationContext,
    discover_solver_inputs,
    merge_artifacts,
    normalize_parsed,
    parse_coma,
    parse_proof_json,
    parse_why3_session,
)
from scbench.adapters.creusot.common import provenance
from scbench.adapters.evidence import (
    ResolvedSolver,
    RuntimeClosure,
    RuntimeClosureEntry,
)
from scbench.core import (
    AttemptResult,
    GoalCategory,
    GoalOutcome,
    Hash,
    TaskOutcome,
    Unavailable,
)
from scbench.solvers.resolve import runtime_closure_hash

FIXTURES = Path(__file__).parent / "creusot" / "parser-contract"
REAL_FIXTURES = Path(__file__).parents[2] / "study" / "real-tools" / "fixtures" / "actual"


def digest(label: str) -> Hash:
    return Hash.from_hex(hashlib.sha256(label.encode()).hexdigest())


def solver(name: str) -> ResolvedSolver:
    entry = RuntimeClosureEntry(
        path=f"/opt/solvers/{name}",
        content_hash=digest(f"{name}-binary"),
        role="executable",
        **provenance(f"probes/{name}.json", "golden-solver"),
    )
    closure = RuntimeClosure(
        entries=(entry,),
        closure_hash=runtime_closure_hash((entry,)),
        **provenance(f"probes/{name}.json", "golden-solver"),
    )
    return ResolvedSolver(
        name=name,
        reported_version=f"{name} representative",
        executable_path=entry.path,
        executable_hash=entry.content_hash,
        platform_image_manifest_digest=digest("representative-image"),
        runtime_closure=closure,
        driver=Unavailable.not_applicable("representative-parser-contract"),
        version_probe_stdout=f"{name} representative\n",
        version_probe_stderr="",
        **provenance(f"probes/{name}.json", "golden-solver"),
    )


def test_fixture_provenance_disclaims_capability_evidence_and_lists_required_scenarios() -> None:
    fixture_provenance = json.loads((FIXTURES / "provenance.json").read_text(encoding="utf-8"))
    matrix = json.loads((FIXTURES / "scenario-matrix.json").read_text(encoding="utf-8"))

    assert fixture_provenance["fixture_kind"] == "representative-parser-contract"
    assert fixture_provenance["pinned_binary_capture"] is False
    assert fixture_provenance["capability_evidence"] is False
    assert matrix["capability_evidence"] is False
    assert set(matrix["verification"]) == {"fully-proved", "partially-proved", "timeout", "abnormal-exit"}
    assert set(matrix["proof_modes"]) == {"update", "fresh", "replay"}
    assert set(matrix["strategy_shapes"]) == {"multiple-rounds", "tactic", "split-subgoals"}
    assert set(matrix["test_vectors"]) == {"pass", "mismatch", "expected-error", "timeout", "compile-failure"}


def test_real_v016_coma_obligations_use_observed_span_format() -> None:
    parsed = parse_coma(
        (REAL_FIXTURES / "increment.coma").read_bytes(),
        artifact="increment.coma",
    )

    assert parsed.issues == ()
    assert [goal.goal_id for goal in parsed.goals] == [
        "increment.increment-requires.1",
        "increment.increment-ensures.1",
    ]
    assert {goal.location.repo_path for goal in parsed.goals} == {"src/lib.rs"}
    assert {goal.location.line for goal in parsed.goals} == {4, 5}


def test_coma_and_proof_json_parse_roots_all_statuses_categories_rounds_tactics_and_calibration() -> None:
    coma = parse_coma((FIXTURES / "output.coma").read_bytes())
    proof = parse_proof_json((FIXTURES / "proof.json").read_bytes())

    assert not coma.issues
    assert {goal.goal_id for goal in coma.goals} == {
        "G_OVERFLOW", "G_ASSERT", "G_INV", "G_PRE", "G_POST", "G_TERM"
    }
    assert proof.proof_mode == "update" and proof.cache_used is True
    assert proof.calibration is not None
    assert proof.calibration.local_velocity == "2"
    assert proof.calibration.reference_velocity == "1"
    assert {goal.outcome for goal in proof.goals} == {
        GoalOutcome.PROVED, GoalOutcome.UNPROVED, GoalOutcome.TIMEOUT, GoalOutcome.ERROR
    }
    assert {goal.category for goal in proof.goals} == {
        GoalCategory.RUNTIME_CHECK,
        GoalCategory.ASSERTION,
        GoalCategory.LOOP_INVARIANT,
        GoalCategory.PRECONDITION,
        GoalCategory.POSTCONDITION,
        GoalCategory.TERMINATION,
    }
    assert {attempt.result for goal in proof.goals for attempt in goal.attempts} == {
        AttemptResult.PROVED,
        AttemptResult.INVALID,
        AttemptResult.UNKNOWN,
        AttemptResult.TIMEOUT,
        AttemptResult.STEP_OR_RESOURCE_LIMIT,
        AttemptResult.INTERRUPTED,
        AttemptResult.ERROR,
    }
    invariant = next(goal for goal in proof.goals if goal.goal_id == "G_INV")
    assert [attempt.round_index for attempt in invariant.attempts] == [0, 1]
    assert invariant.attempts[1].declared_limit_ms == 2000
    assert invariant.attempts[1].effective_limit_ms == 4000
    assert {(item.goal_id, item.name, item.round_index) for item in proof.transformations} == {
        ("G_INV", "split_vc", 1)
    }


def test_proof_json_fresh_and_replay_modes_distinguish_cache_miss_and_hit() -> None:
    fresh = parse_proof_json((FIXTURES / "proof-fresh.json").read_bytes())
    replay = parse_proof_json((FIXTURES / "proof-replay.json").read_bytes())

    assert (fresh.proof_mode, fresh.cache_used, fresh.goals[0].cache_origin) == (
        "fresh", False, "computed"
    )
    assert (replay.proof_mode, replay.cache_used, replay.goals[0].cache_origin) == (
        "replay", True, "cache"
    )


def test_why3_session_and_positive_capture_metadata_attach_actual_solver_input() -> None:
    coma = parse_coma((FIXTURES / "output.coma").read_bytes())
    proof = parse_proof_json((FIXTURES / "proof.json").read_bytes())
    attempts, transformations, session_issues = parse_why3_session(
        (FIXTURES / "why3session.xml").read_bytes()
    )
    inputs, input_issues = discover_solver_inputs(FIXTURES / "solver-inputs")
    merged = merge_artifacts((coma, proof), attempts, transformations, inputs)

    assert session_issues == () and input_issues == ()
    assert len(inputs) == 1 and inputs[0].sent_to_solver is True
    assert inputs[0].language == "SMT-LIB 2"
    assert inputs[0].byte_size == (FIXTURES / "solver-inputs" / inputs[0].path).stat().st_size
    overflow = next(goal for goal in merged.goals if goal.goal_id == "G_OVERFLOW")
    assert any(attempt.solver_input is not None for attempt in overflow.attempts)
    assert not any(issue.code in {"solver-input-not-proven-sent", "unlinked-solver-input"} for issue in merged.issues)


def test_complete_representative_evidence_normalizes_root_attempt_timing_and_cache_provenance() -> None:
    coma = parse_coma((FIXTURES / "output.coma").read_bytes())
    proof = parse_proof_json((FIXTURES / "proof.json").read_bytes())
    session_attempts, transformations, _ = parse_why3_session((FIXTURES / "why3session.xml").read_bytes())
    inputs, _ = discover_solver_inputs(FIXTURES / "solver-inputs")
    parsed = merge_artifacts((coma, proof), session_attempts, transformations, inputs)
    normalized = normalize_parsed(
        parsed,
        CreusotNormalizationContext(
            tool_version="representative",
            process_exit_status=0,
            normal_exit_statuses=frozenset({0}),
            resolved_solvers=(solver("cvc5"), solver("z3")),
        ),
    )

    assert len(normalized.root_goals) == 6
    assert normalized.task_outcome.value.state == "value"
    assert normalized.task_outcome.value.value == TaskOutcome.PARTIALLY_VERIFIED
    assert normalized.proof_cache.state.value.value == "available"
    overflow = next(goal for goal in normalized.root_goals if goal.goal_id == "G_OVERFLOW")
    first = overflow.attempt_tree[0].attempt
    assert first.cpu_time.milliseconds.value == 12
    assert first.declared_limits[0].value == 1000
    assert first.effective_limits[0].value == 2000
    assert first.solver_input.state == "value"
    assert {item.name for item in normalized.interactive_proof.transformations} == {"split_vc"}


def test_malformed_coma_proof_session_and_solver_capture_fail_closed_without_crashing(tmp_path: Path) -> None:
    coma = parse_coma((FIXTURES / "malformed.coma").read_bytes())
    proof = parse_proof_json((FIXTURES / "malformed-proof.json").read_bytes())
    attempts, transformations, session_issues = parse_why3_session(b"<why3session><goal>")
    (tmp_path / "orphan.smt2").write_text("(check-sat)\n", encoding="utf-8")
    inputs, input_issues = discover_solver_inputs(tmp_path)

    assert coma.goals == ()
    assert {issue.code for issue in coma.issues} >= {"malformed-coma-goal", "coma-goal-location-unavailable"}
    assert proof.goals == () and proof.issues[0].code == "malformed-proof-goal"
    assert attempts == () and transformations == ()
    assert session_issues[0].code == "malformed-why3-session"
    assert inputs[0].sent_to_solver is None
    assert {issue.code for issue in input_issues} == {
        "missing-or-malformed-solver-input-metadata", "solver-input-not-proven-sent"
    }


def test_malformed_round_timing_calibration_and_unknown_status_are_reported() -> None:
    parsed = parse_proof_json(json.dumps({
        "mode": "update",
        "cache": {"used": "yes"},
        "calibration": {"hash": "bad", "local_velocity": 0, "reference_velocity": 1},
        "goals": [{
            "id": "G", "file": "src/lib.rs", "line": 1, "status": "new-status",
            "rounds": [
                {"round": "bad", "attempts": []},
                {"round": 1, "limit_ms": -1, "tactic": ["bad"], "attempts": [{"status": "valid", "time_ms": -2}]},
            ],
        }],
    }))

    assert {issue.code for issue in parsed.issues} >= {
        "malformed-cache-evidence",
        "malformed-calibration",
        "unknown-goal-status",
        "malformed-round-index",
        "malformed-tactic",
        "malformed-timing",
    }
