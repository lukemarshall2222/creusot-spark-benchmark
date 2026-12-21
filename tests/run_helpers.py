from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from scbench.adapters import AdapterRegistry
from scbench.adapters.fake import (
    ConstrainedWhy3findFakeMode,
    FakeToolAdapter,
    HarnessDrivenWhy3FakeMode,
)
from scbench.config import ExperimentConfiguration
from scbench.core import (
    ExperimentalCondition,
    Hash,
    PropertyLevel,
    Tool,
    content_hash,
)
from scbench.corpus.models import ProverSettingsReference, TaskVersionReference
from scbench.run.models import RunKind, RunRequest, RunRequester, RequesterKind
from tests.unit.test_config import configuration_data


def h(seed: str) -> dict[str, str]:
    return {"algorithm": "sha256", "hex": content_hash("run-test-v1", seed.encode())}


def explicit(value: Any) -> dict[str, Any]:
    return {"state": "value", "value": value, "reason": None}


def settings(solvers: list[str] | None = None) -> dict[str, Any]:
    return {
        "solvers": solvers if solvers is not None else ["z3"],
        "per_goal_time_limit": explicit(
            {"duration": "1s", "measure": "wall-clock", "scope": "solver-call"}
        ),
        "resource_limits": [{"solver": "z3", "units": "steps", "value": 100}],
        "proof_strategy": explicit("level-1"),
        "goal_splitting": explicit("off"),
        "parallelism": explicit(1),
        "proof_affecting_switch_values": {},
    }


def alignment() -> dict[str, Any]:
    return {
        name: {
            "gnatprove": value,
            "creusot": value,
            "aligned": True,
            "reason": None,
        }
        for name, value in {
            "proof_strategy": "level-1",
            "goal_splitting": "off",
            "parallelism": "1",
        }.items()
    }


def run_configuration() -> ExperimentConfiguration:
    data = configuration_data()
    data["tools"] = {
        "Creusot": {
            "tool_version": "1.0",
            "compiler_version": "rust-1",
            "why3_version": "why3-1",
            "why3find_version": "why3find-1",
            "adapter_id": "scbench.fake",
            "images": [{"platform": "linux/amd64", "manifest_digest": h("creusot-image")}],
        },
        "GNATprove": {
            "tool_version": "1.0",
            "compiler_version": "gnat-1",
            "why3_version": "why3-1",
            "why3find_version": None,
            "adapter_id": "gnat.fake",
            "images": [{"platform": "linux/amd64", "manifest_digest": h("gnat-image")}],
        },
    }
    data["adapters"] = {
        "scbench.fake": {
            "tool": "Creusot",
            "tool_version": "1.0",
            "adapter_version": "1.0",
            "package_hash": h("adapter-package"),
            "fixture_suite_hash": h("adapter-fixture"),
        }
    }
    entries = []
    for tool in ("GNATprove", "Creusot"):
        entries.append(
            {
                "tool": tool,
                "condition": "controlled",
                "settings": settings(),
                "strategy_alignment": alignment(),
                "run_wall_clock_budget": "10s",
            }
        )
        entries.append(
            {
                "tool": tool,
                "condition": "out-of-the-box",
                "settings": settings(),
                "strategy_alignment": None,
                "run_wall_clock_budget": "10s",
            }
        )
    data["task_settings"] = {"task": {"task_id": "task", "entries": entries}}
    source = {"kind": "documentation", "reference": "manual", "version": "1.0"}
    data["out_of_box_defaults"] = {
        tool: {
            "tool": tool,
            "settings": settings(),
            "component_sources": {
                name: source
                for name in (
                    "solvers",
                    "per_goal_time_limit",
                    "resource_limits",
                    "proof_strategy",
                    "goal_splitting",
                    "parallelism",
                )
            },
            "bundled_solvers": [{"name": "z3", "version": "1.0", "source": source}],
            "calibration_policy": None,
        }
        for tool in ("GNATprove", "Creusot")
    }
    solver = {
        "name": "z3",
        "reported_version": "1.0",
        "executable_hash": h("z3-executable"),
        "runtime_closure_hash": h("z3-closure"),
        "runtime_closure": [],
        "version_probe": ["z3", "--version"],
        "version_probe_timeout": "1s",
    }
    data["solvers"]["shared_solver_set"]["value"] = [solver]
    constrained = ConstrainedWhy3findFakeMode().registration()
    harness = HarnessDrivenWhy3FakeMode().registration()
    data["controlled_strategy_modes"]["value"] = {
        "Creusot": [
            {
                "name": mode.name,
                "adapter_id": mode.adapter_id,
                "command_template": list(mode.command_template),
                "effective_limit_evidence": mode.effective_limit_evidence.value,
                "fixture_hash": mode.fixture_hash.model_dump(mode="json"),
            }
            for mode in (constrained, harness)
        ],
        "GNATprove": [
            {
                "name": "fixed-one-shot",
                "adapter_id": "gnat.fake",
                "command_template": ["prove"],
                "effective_limit_evidence": "process-telemetry",
                "fixture_hash": h("GNATprove-mode"),
            }
        ],
    }
    data["proof_policies"]["affecting_switches"] = {
        "Creusot": [
            {
                "name": "overflow-checks",
                "default": True,
                "read_locations": ["proof.toml"],
                "precedence": 1,
            }
        ]
    }
    data["execution"]["test_configurations"] = [
        {
            "tool": tool,
            "build": {
                "compiler": "rustc" if tool == "Creusot" else "gnat",
                "compiler_version": "1",
                "flags": [],
                "optimization_level": None,
            },
            "runtime_checks_enabled": True,
            "per_vector_time_limit": "1s",
            "output_comparison": {
                "kind": "exact-json",
                "absolute_tolerance": None,
                "relative_tolerance": None,
            },
            "error_comparison_rule": "exact",
        }
        for tool in ("GNATprove", "Creusot")
    ]
    data["rules"]["goal_category_mappings"] = {
        "1.0": {"id": "goal-map", "version": "1", "content_hash": h("goal-map")}
    }
    source_rule_ids = {
        "classification_rules": "fake-toy-classification",
        "escape_hatch_catalogs": "fake-toy-escape-hatch-catalog",
        "interactive_proof_rules": "fake-interactive-proof-rules",
        "specification_extraction_rules": "fake-specification-extractor",
    }
    for field, rule_id in source_rule_ids.items():
        data["rules"][field] = {
            "Creusot:1.0": {
                "id": rule_id,
                "version": "1",
                "content_hash": h(f"{rule_id}:1"),
            }
        }
    return ExperimentConfiguration.model_validate(data)


@dataclass
class StoredTask:
    task_id: str = "task"
    version: str = "1"
    property_levels: tuple[PropertyLevel, ...] = (PropertyLevel.FUNCTIONAL_CORRECTNESS,)
    prover_settings: tuple[ProverSettingsReference, ...] = tuple(
        ProverSettingsReference(tool=tool, condition=condition, settings_id="task")
        for tool in Tool
        for condition in ExperimentalCondition
    )


class TaskRegistryStub:
    def resolve_task_version(self, task_id: str, version: str) -> StoredTask:
        if (task_id, version) != ("task", "1"):
            raise LookupError("unknown")
        return StoredTask()


def request(
    *,
    condition: ExperimentalCondition | str | tuple[str, ...] | None = ExperimentalCondition.CONTROLLED,
    tool: Tool | str | None = Tool.CREUSOT,
    property_level: PropertyLevel | str | None = PropertyLevel.FUNCTIONAL_CORRECTNESS,
    run_kind: RunKind = RunKind.NORMAL,
    commit: str | None = "a" * 40,
    participant: str | None = "P001",
    supplied_settings: dict[str, Any] | None = None,
    **extra: Any,
) -> RunRequest:
    requester = (
        RunRequester(kind=RequesterKind.PARTICIPANT, identifier=participant)
        if participant is not None
        else None
    )
    values = {
        "request_id": uuid4(),
        "task_version": TaskVersionReference(task_id="task", version="1"),
        "tool": tool,
        "solution_commit": commit,
        "experimental_condition": condition,
        "property_level": property_level,
        "requester": requester,
        "run_kind": run_kind,
        "supplied_settings": supplied_settings or {},
    }
    values.update(extra)
    return RunRequest(**values)


def adapter_registry() -> tuple[AdapterRegistry, FakeToolAdapter]:
    adapter = FakeToolAdapter()
    registry = AdapterRegistry()
    registry.register(adapter.manifest, adapter)
    return registry, adapter


def copied_configuration() -> dict[str, Any]:
    return deepcopy(run_configuration().model_dump(mode="python"))


def configuration_hash() -> Hash:
    return Hash.from_hex(content_hash("run-config-v1", b"configuration"))
