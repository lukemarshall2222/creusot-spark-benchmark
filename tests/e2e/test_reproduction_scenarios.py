from __future__ import annotations

from copy import deepcopy

from scbench.store import RecordType


def test_archived_run_reproduction_ignores_current_configuration_drift(e2e_harness) -> None:
    """Validates Requirements 48.1, 48.2 and 48.8."""

    original = e2e_harness.run_phase(1, "creusot", "normal")
    original_envelope = e2e_harness.append_phase(
        original,
        condition="controlled",
        extra={
            "configuration_version": "archived-task29-v1",
            "archived_command": original.command,
        },
    )
    current = deepcopy(e2e_harness.scenario)
    current["tracks"]["1"]["creusot"]["normal"] = ["configuration-drift-must-not-run"]
    assert tuple(current["tracks"]["1"]["creusot"]["normal"]) != original.command

    reproduced = e2e_harness.run_phase(
        1,
        "creusot",
        "reproduction",
        command_override=original.command,
    )
    reproduction_envelope = e2e_harness.append_phase(
        reproduced,
        condition="controlled",
        extra={
            "original_run_record_id": str(original_envelope.record_id),
            "configuration_version": "archived-task29-v1",
            "current_configuration_version": "current-drifted-task29-v2",
            "exclusion_reason_codes": ["reproduction"],
        },
    )

    recorded = reproduction_envelope.decoded_payload()
    assert tuple(recorded["command"]) == original.command
    assert recorded["configuration_version"] == "archived-task29-v1"
    assert recorded["current_configuration_version"] != recorded["configuration_version"]
    assert recorded["artifact_hashes"] == original.artifact_hashes
    assert recorded["exclusion_reason_codes"] == ["reproduction"]


def test_mutation_reproduction_regenerates_every_recorded_hash(e2e_harness) -> None:
    """Validates Requirements 48.1, 48.2 and 48.9."""

    minimum = int(e2e_harness.scenario["minimum_mutations"])
    for tool in ("gnatprove", "creusot"):
        for ordinal in range(minimum):
            first = e2e_harness.run_phase(1, tool, "mutation", ordinal=ordinal)
            mutation = e2e_harness.append_phase(
                first,
                condition="controlled",
                record_type=RecordType.MUTATION_RUN,
                extra={
                    "mutation_seed": ordinal,
                    "mutation_generator_version": "task29-pinned-fixture-v1",
                    "mutated_content_hashes": first.artifact_hashes,
                },
            )
            regenerated = e2e_harness.run_phase(1, tool, "mutation", ordinal=ordinal)
            assert regenerated.command == first.command
            assert regenerated.artifact_hashes == first.artifact_hashes
            reproduced = e2e_harness.append_phase(
                regenerated,
                condition="controlled",
                extra={
                    "original_run_record_id": str(mutation.record_id),
                    "reproduced_mutation_run": True,
                    "regenerated_content_hashes": regenerated.artifact_hashes,
                    "exclusion_reason_codes": ["reproduction"],
                },
            )
            payload = reproduced.decoded_payload()
            assert payload["regenerated_content_hashes"] == mutation.decoded_payload()["mutated_content_hashes"]
            assert payload["experimental_condition"] == mutation.decoded_payload()["experimental_condition"]
