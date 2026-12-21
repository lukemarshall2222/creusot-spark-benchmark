from __future__ import annotations

from copy import deepcopy
from typing import Any

from scbench.config.models import (
    ConfigDurationMs,
    ExplicitSetting,
    ExperimentConfiguration,
    ProverSettings,
    TaskConditionSettings,
    TaskSettings,
    VersionedVocabulary,
    VocabularyConfiguration,
)
from scbench.core import ExperimentalCondition, PropertyLevel, Tool, Track, content_hash


def hash_data(seed: str) -> dict[str, str]:
    return {
        "algorithm": "sha256",
        "hex": content_hash("corpus-test-fixture-v1", seed.encode()),
    }


def make_configuration(
    *,
    task_id: str = "task",
    feature_tags: set[str] | None = None,
    expected_errors: set[str] | None = None,
) -> ExperimentConfiguration:
    settings = ProverSettings(
        solvers=[],
        per_goal_time_limit=ExplicitSetting(state="not_applicable", reason="fixture"),
        resource_limits=[],
        proof_strategy=ExplicitSetting(state="not_applicable", reason="fixture"),
        goal_splitting=ExplicitSetting(state="not_applicable", reason="fixture"),
        parallelism=ExplicitSetting(state="value", value=1),
        proof_affecting_switch_values={},
    )
    entries = [
        TaskConditionSettings(
            tool=tool,
            condition=condition,
            settings=settings,
            run_wall_clock_budget=ConfigDurationMs(1_000),
        )
        for tool in Tool
        for condition in ExperimentalCondition
    ]
    task_settings = TaskSettings(task_id=task_id, entries=entries)
    vocabularies = VocabularyConfiguration(
        feature_tags=VersionedVocabulary(
            version="1", values=feature_tags or {"mutable borrow", "shared mutable state"}
        ),
        expected_errors=VersionedVocabulary(
            version="1", values=expected_errors or {"overflow", "invalid-input"}
        ),
        expressibility_rationales=VersionedVocabulary(version="1", values=set()),
    )
    return ExperimentConfiguration.model_construct(
        configuration_version="configuration-1",
        task_settings={task_id: task_settings},
        vocabularies=vocabularies,
    )


def task_data(
    *,
    track: Track = Track.SHARED_ALGORITHMS,
    task_id: str = "task",
    version: str = "1",
) -> dict[str, Any]:
    if track == Track.MACHINE_ARITHMETIC_AND_CRYPTO:
        property_levels = ["AoRTE", "functional correctness"]
    elif track == Track.ABSENCE_OF_RUNTIME_ERRORS_AT_SCALE:
        property_levels = ["AoRTE"]
    else:
        property_levels = ["functional correctness"]

    feature_tags: list[str] = []
    concurrency_properties: list[dict[str, str]] = []
    if track == Track.OWNERSHIP_AND_MUTABLE_BORROWS:
        feature_tags = ["mutable borrow"]
    elif track == Track.CONCURRENCY_COVERAGE:
        feature_tags = ["shared mutable state"]
        concurrency_properties = [
            {"property_id": "race-free", "statement": "No execution has a data race."}
        ]

    source = lambda name: {
        "repository_path": f"corpus/{name}",
        "content_hash": hash_data(name),
    }
    references = [
        {"tool": tool.value, "condition": condition.value, "settings_id": task_id}
        for tool in Tool
        for condition in ExperimentalCondition
    ]
    return {
        "task_id": task_id,
        "version": version,
        "track": track.value,
        "neutral_specification": {"statement": "Return the mathematical result."},
        "spark_specification": {
            "statement": "SPARK contract",
            "source": source("spark.ads"),
        },
        "creusot_specification": {
            "statement": "Creusot contract",
            "source": source("creusot.rs"),
        },
        "integer_semantics": "machine",
        "property_levels": property_levels,
        "termination_scope": "termination proved",
        "interactive_proof": "not allowed",
        "escape_hatches": "not allowed",
        "prover_settings": references,
        "test_vectors": [
            {
                "test_vector_id": "zero",
                "input": {"kind": "json", "value": {"n": 0}},
                "expected_output": {"kind": "json", "value": 0},
                "expected_error": None,
            }
        ],
        "workload": {
            "inputs": [
                {
                    "input": {"kind": "json", "value": {"n": 100}},
                    "expected_output": {"kind": "json", "value": 100},
                }
            ]
        },
        "unverified_baseline": {
            "language": "plain Rust",
            "source": source("baseline.rs"),
        },
        "seed_source": "newly written",
        "port_direction": "not ported",
        "feature_tags": feature_tags,
        "concurrency_properties": concurrency_properties,
    }


def copied_task_data(**kwargs: Any) -> dict[str, Any]:
    return deepcopy(task_data(**kwargs))
