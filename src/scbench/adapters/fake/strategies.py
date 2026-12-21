"""Fake implementations of both controlled Creusot strategy modes."""

from __future__ import annotations

from dataclasses import dataclass

from scbench.adapters.fake.common import fake_hash
from scbench.adapters.protocol import (
    ControlledStrategyModeKind,
    ControlledStrategyPlan,
    ProcessStagePlan,
)
from scbench.strategy.modes import (
    EffectiveLimitEvidenceKind,
    RegisteredControlledStrategyMode,
)


@dataclass(frozen=True)
class ConstrainedWhy3findFakeMode:
    fixture_hash = fake_hash("fake-constrained-why3find-fixture-v1")
    kind = ControlledStrategyModeKind.CONSTRAINED_WHY3FIND

    def registration(
        self,
        adapter_id: str = "scbench.fake",
        adapter_version: str = "1.0",
        *,
        fixture_passed: bool = True,
    ) -> RegisteredControlledStrategyMode:
        return RegisteredControlledStrategyMode(
            adapter_id=adapter_id,
            adapter_version=adapter_version,
            name=self.kind.value,
            command_template=(
                "fake-why3find",
                "--single-round",
                "--calibration-velocity=1",
                "--limit-ms={limit_ms}",
            ),
            effective_limit_evidence=EffectiveLimitEvidenceKind.PROCESS_TELEMETRY,
            fixture_hash=self.fixture_hash,
            fixture_passed=fixture_passed,
        )

    def plan(self, limit_ms: int = 1000) -> ControlledStrategyPlan:
        return ControlledStrategyPlan(
            plan_id="fake-controlled-constrained-why3find",
            mode=self.kind,
            transformations_enabled=False,
            splitting_enabled=False,
            capability_fixture_hash=self.fixture_hash,
            stages=(
                ProcessStagePlan(
                    stage_id="translate",
                    argv=("fake-tool", "--only=coma"),
                    read_only_inputs=("source",),
                    writable_outputs=("translation",),
                ),
                ProcessStagePlan(
                    stage_id="prove",
                    argv=(
                        "fake-why3find",
                        "--single-round",
                        "--calibration-velocity=1",
                        f"--limit-ms={limit_ms}",
                    ),
                    read_only_inputs=("translation",),
                    writable_outputs=("proof",),
                ),
            ),
            expected_artifact_kinds=("fake-results", "Solver_Input"),
        )


@dataclass(frozen=True)
class HarnessDrivenWhy3FakeMode:
    fixture_hash = fake_hash("fake-harness-driven-why3-fixture-v1")
    kind = ControlledStrategyModeKind.HARNESS_DRIVEN_WHY3

    def registration(
        self,
        adapter_id: str = "scbench.fake",
        adapter_version: str = "1.0",
        *,
        fixture_passed: bool = True,
    ) -> RegisteredControlledStrategyMode:
        return RegisteredControlledStrategyMode(
            adapter_id=adapter_id,
            adapter_version=adapter_version,
            name=self.kind.value,
            command_template=("fake-why3", "--direct", "--limit-ms={limit_ms}"),
            effective_limit_evidence=EffectiveLimitEvidenceKind.PROCESS_TELEMETRY,
            fixture_hash=self.fixture_hash,
            fixture_passed=fixture_passed,
        )

    def plan(self, limit_ms: int = 1000) -> ControlledStrategyPlan:
        return ControlledStrategyPlan(
            plan_id="fake-controlled-harness-driven-why3",
            mode=self.kind,
            transformations_enabled=False,
            splitting_enabled=False,
            capability_fixture_hash=self.fixture_hash,
            stages=(
                ProcessStagePlan(
                    stage_id="translate",
                    argv=("fake-tool", "--only=coma"),
                    read_only_inputs=("source",),
                    writable_outputs=("translation",),
                ),
                ProcessStagePlan(
                    stage_id="prove",
                    argv=("fake-why3", "--direct", f"--limit-ms={limit_ms}"),
                    read_only_inputs=("translation",),
                    writable_outputs=("proof",),
                ),
            ),
            expected_artifact_kinds=("fake-results", "Solver_Input"),
        )
