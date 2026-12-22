from __future__ import annotations

import json
from pathlib import Path

import pytest

from scbench.study.corpus import (
    BASE_TASKS,
    TRACK5_TASKS,
    TRACK6_CHANGES,
    build_corpus_index,
    validate_corpus,
    validate_task,
    validate_track5_plan,
    validate_track6_plan,
)
from scbench.study.task6_probe import (
    CREUSOT_DIGEST,
    GNATPROVE_DIGEST,
    SCENARIOS,
    WHY3FIND_FINALIZE,
    WHY3FIND_RESET,
)

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / "study/corpus"
TRACK5 = ROOT / "study/track5/stability-plan.json"
TRACK6 = ROOT / "study/track6/maintenance-plan.json"
WHY3FIND_PROBE = ROOT / "study/corpus-evidence/why3find-cvc4-free-probe.json"


def test_task6_corpus_has_exact_base_ids_and_complete_manifests() -> None:
    results = validate_corpus(CORPUS, TRACK5, TRACK6)

    assert tuple(item.task_id for item in results) == BASE_TASKS
    assert all(item.manifest_hash != "0" * 64 for item in results)
    assert all(set(item.dispositions) == {"gnatprove", "creusot"} for item in results)


def test_track4_reference_sources_are_within_executable_line_bounds() -> None:
    for task_id in ("T4-MESSAGE-DECODER", "T4-RING-BUFFER"):
        result = validate_task(CORPUS, task_id)
        assert 1_000 <= result.executable_lines["gnatprove"] <= 3_000
        assert 1_000 <= result.executable_lines["creusot"] <= 3_000


def test_each_applicable_functional_clause_has_per_tool_mutant() -> None:
    for task_id in BASE_TASKS:
        result = validate_task(CORPUS, task_id)
        for tool, disposition in result.dispositions.items():
            if disposition == "expressible":
                assert result.mutant_counts[tool] >= 1
            else:
                assert disposition in {
                    "partially-expressible", "not-expressible", "unsupported-capability"
                }


def test_track5_and_track6_plans_are_exact_and_exclude_execution_results() -> None:
    stability = validate_track5_plan(TRACK5)
    maintenance = validate_track6_plan(TRACK6)

    assert tuple(stability["task_ids"]) == TRACK5_TASKS
    assert stability["frozen_mutation_policy"]["configured_total_before_not_applicable_filtering"] == 18
    assert tuple(maintenance["task_ids"]) == tuple(TRACK6_CHANGES)
    assert maintenance["execution_state"] == "not-executed-task6-plan-only"
    assert "repair" not in json.dumps(maintenance).lower()


def test_frozen_corpus_index_recomputes_exactly() -> None:
    corpus = Path("study/corpus")
    track5 = Path("study/track5/stability-plan.json")
    track6 = Path("study/track6/maintenance-plan.json")
    results = validate_corpus(corpus, track5, track6)
    observed = json.loads((CORPUS / "index.json").read_bytes())
    expected = build_corpus_index(results, track5, track6)

    assert observed == expected


def test_task6_probe_definitions_cover_each_expressible_side_without_image_builds() -> None:
    expected = {task_id for task_id in BASE_TASKS if task_id != "T1-BINARY-SEARCH" and not task_id.startswith("T7-")}
    assert {scenario.task_id for scenario in SCENARIOS} == expected
    assert len(SCENARIOS) == len(expected) * 3
    assert len({scenario.scenario_id for scenario in SCENARIOS}) == len(SCENARIOS)
    assert {scenario.tool for scenario in SCENARIOS} == {"gnatprove", "creusot"}
    assert all("build" not in " ".join(scenario.argv) or scenario.tool == "creusot" for scenario in SCENARIOS)
    assert len(GNATPROVE_DIGEST) == len(CREUSOT_DIGEST) == 64


def test_creusot_plans_reset_why3find_to_pinned_provers_only() -> None:
    assert WHY3FIND_RESET == (
        "/usr/bin/env", "WHY3CONFIG=/work/why3.conf",
        "why3find", "config", "--reset",
        "--prover", "cvc5,z3",
        "--no-autoload", "--no-autodetect", "--no-downloaded",
        "-j", "1",
    )
    for scenario in (item for item in SCENARIOS if item.tool == "creusot"):
        flattened = " ".join(argument for stage in scenario.setup_argvs for argument in stage)
        assert "cvc4" not in flattened.lower()
        assert WHY3FIND_RESET in scenario.setup_argvs
        assert WHY3FIND_FINALIZE in scenario.setup_argvs
        assert scenario.setup_argvs.index(WHY3FIND_FINALIZE) > scenario.setup_argvs.index(
            WHY3FIND_RESET
        )
        assert scenario.setup_argvs.index(WHY3FIND_RESET) > scenario.setup_argvs.index(
            ("/bin/rm", "-f", "/work/why3find.json", "/work/why3.conf")
        )


def test_real_why3find_probe_is_cvc4_free_and_sequential() -> None:
    probe = json.loads(WHY3FIND_PROBE.read_bytes())
    config_path = ROOT / next(
        item["path"] for item in probe["raw_artifacts"]
        if item["path"].endswith("why3find.json")
    )
    config = json.loads(config_path.read_bytes())

    assert probe["complete"] is True
    assert probe["result"]["status"] == "succeeded"
    assert config["provers"] == ["cvc5", "z3"]
    assert "cvc4" not in json.dumps(config).lower()
    assert probe["configuration"]["jobs"] == 1


def test_manifest_hash_tampering_is_rejected(tmp_path: Path) -> None:
    source = CORPUS / "track1/T1-INSERTION-SORT"
    destination = tmp_path / "corpus/track1/T1-INSERTION-SORT"
    destination.parent.mkdir(parents=True)
    import shutil

    shutil.copytree(source, destination)
    (destination / "neutral.md").write_text("changed", encoding="utf-8")

    with pytest.raises(ValueError, match="fewer than three numbered neutral clauses"):
        validate_task(tmp_path / "corpus", "T1-INSERTION-SORT")
