from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path

from ruamel.yaml import YAML

from scbench.study.corpus import validate_task
from scbench.study.task61_probe import MUTANTS, SCENARIOS, TASK_IDS

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / "study/corpus"
FORBIDDEN = re.compile(
    r"\b(?:assume|trusted|unsafe)\b|SPARK_Mode\s*=>?\s*Off|pragma\s+Annotate|justification",
    re.IGNORECASE,
)


def _yaml(path: Path) -> dict[str, object]:
    value = YAML(typ="safe").load(path.read_text(encoding="utf-8"))
    assert isinstance(value, dict)
    return value


def _task_root(task_id: str) -> Path:
    return CORPUS / "track1" / task_id


def test_shared_functional_vectors_match_independent_oracles() -> None:
    insertion = json.loads((_task_root("T1-INSERTION-SORT") / "tests/vectors.json").read_bytes())
    for vector in insertion["vectors"]:
        before = vector["input"]
        after = vector["expected"]["values"]
        assert after == sorted(before)
        assert Counter(after) == Counter(before)
        assert vector["expected"]["length"] == len(before) == len(after)

    heap = json.loads((_task_root("T1-BINARY-HEAP") / "tests/vectors.json").read_bytes())
    for vector in heap["vectors"]:
        before = vector["input"]["values"]
        item = vector["input"]["item"]
        expected = vector["expected"]
        after = before.copy()
        index = len(after) - 1
        after[index] = item
        while index > 0:
            parent = (index - 1) // 2
            if after[parent] >= after[index]:
                break
            after[parent], after[index] = after[index], after[parent]
            index = parent
        assert len(after) == expected["length"] == len(before)
        assert all(after[child] <= after[(child - 1) // 2] for child in range(1, len(after)))
        assert expected["max_heap"] is True
        assert Counter(after) == Counter(expected["contents"])
        assert expected["root"] == after[0] == max(after)

    gcd = json.loads((_task_root("T1-EUCLIDEAN-GCD") / "tests/vectors.json").read_bytes())
    for vector in gcd["vectors"]:
        left, right = vector["input"]["left"], vector["input"]["right"]
        result = vector["expected"]
        assert result == math.gcd(left, right)
        assert (result == 0) == (left == 0 and right == 0)
        if result != 0:
            assert left % result == 0 and right % result == 0


def test_track1_clause_maps_are_total_and_contract_ids_are_real_source_markers() -> None:
    for task_id in TASK_IDS:
        root = _task_root(task_id)
        mapping = _yaml(root / "clause-map.yaml")
        neutral = (root / "neutral.md").read_text(encoding="utf-8")
        neutral_ids = set(re.findall(r"^- \*\*([A-Z0-9-]+) ", neutral, re.MULTILINE))
        entries = mapping["entries"]
        assert {entry["neutral_clause_id"] for entry in entries} == neutral_ids
        spark = "\n".join(path.read_text(encoding="utf-8") for path in (root / "spark/src").glob("*.ad[bs]"))
        creusot = (root / "creusot/src/lib.rs").read_text(encoding="utf-8")
        for entry in entries:
            assert all(clause_id in spark for clause_id in entry["spark_clause_ids"])
            assert all(clause_id in creusot for clause_id in entry["creusot_clause_ids"])
        for path in [*(root / "spark/src").glob("*.ad[bs]"), *(root / "creusot/src").glob("*.rs")]:
            assert FORBIDDEN.search(path.read_text(encoding="utf-8")) is None, path


def test_every_mapped_functional_clause_has_distinct_cold_mutants_per_tool() -> None:
    mutant_scenarios = [scenario for scenario in SCENARIOS if scenario.operation == "cold-negative-mutant"]
    for task_id in TASK_IDS:
        root = _task_root(task_id)
        mapping = _yaml(root / "clause-map.yaml")
        functional = {entry["neutral_clause_id"] for entry in mapping["entries"] if entry["kind"] == "functional"}
        assert set(MUTANTS[task_id]) == functional
        reference = {
            "gnatprove": (root / "spark/src" / f"p_{task_id[3:].lower().replace('-', '_')}.adb").read_bytes(),
            "creusot": (root / "creusot/src/lib.rs").read_bytes(),
        }
        for clause in functional:
            assert set(MUTANTS[task_id][clause]) == {"gnatprove", "creusot"}
            for tool, relative in MUTANTS[task_id][clause].items():
                payload = (root / relative).read_bytes()
                assert payload != reference[tool]
                matching = [scenario for scenario in mutant_scenarios if scenario.task_id == task_id and scenario.tool == tool and scenario.expected_clause == clause]
                assert len(matching) == 1
                expected = "postcondition" if tool == "gnatprove" else "ensures"
                assert matching[0].expected_check == expected


def test_task61_manifests_validate_without_touching_other_tracks() -> None:
    for task_id in TASK_IDS:
        result = validate_task(CORPUS, task_id)
        assert result.task_id == task_id
        assert result.manifest_hash != "0" * 64
        assert all(result.mutant_counts[tool] == len(MUTANTS[task_id]) for tool in ("gnatprove", "creusot"))


def test_original_scaffolds_are_content_addressed_history() -> None:
    index = json.loads((ROOT / "study/corpus-history/scaffolds/index.json").read_bytes())
    assert {item["task_id"] for item in index["archives"]} == set(TASK_IDS)
    for item in index["archives"]:
        archive = ROOT / item["path"]
        assert hashlib.sha256(archive.read_bytes()).hexdigest() == item["sha256"]


def test_strict_track1_evidence_and_automated_checks_are_approved() -> None:
    evidence = ROOT / "study/corpus-evidence/task6.1-track1"
    evaluation = json.loads((evidence / "evaluation.json").read_bytes())
    checks = json.loads((evidence / "automated-checks.json").read_bytes())
    targeted = json.loads((evidence / "targeted-validation.json").read_bytes())

    assert evaluation["approved"] is True
    assert len(evaluation["outcomes"]) == len(SCENARIOS)
    assert all(item["passed"] for item in evaluation["outcomes"])
    assert checks["status"] == "approved"
    assert {item["task_id"] for item in checks["checks"]} == set(TASK_IDS)
    assert targeted["status"] == "passed"
    assert targeted["scenario_count"] == targeted["passed_scenario_count"] == len(SCENARIOS)
    assert targeted["strict_evaluation_sha256"] == hashlib.sha256(
        (evidence / "evaluation.json").read_bytes()
    ).hexdigest()
