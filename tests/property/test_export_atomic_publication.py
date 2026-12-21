from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from hypothesis import given, settings, strategies as st

from scbench.export import SnapshotExporter
from tests.property.export_helpers import export_cases, make_export_store


# Feature: spark-creusot-controlled-benchmark, Property 44: Export publication is atomic
# **Validates: Requirements 45.8**
@settings(max_examples=100)
@given(
    case=export_cases,
    failing_phase=st.sampled_from((None, "serialization", "schema-validation", "publication")),
    pre_existing_target=st.booleans(),
)
def test_property_44_export_publication_is_atomic(
    case: dict[str, object],
    failing_phase: str | None,
    pre_existing_target: bool,
) -> None:
    store, _ = make_export_store(case)

    with TemporaryDirectory() as temporary:
        parent = Path(temporary)
        destination = parent / "publication"
        sentinel = destination / "pre-existing.txt"
        if pre_existing_target:
            destination.mkdir()
            sentinel.write_text("do not replace", encoding="utf-8")

        observed_phases: list[str] = []

        def inject(phase: str) -> None:
            observed_phases.append(phase)
            if phase == failing_phase:
                raise RuntimeError(f"injected {phase} failure")

        exporter = SnapshotExporter(store, fault_injector=inject)
        if pre_existing_target:
            with pytest.raises(FileExistsError):
                exporter.export(destination)
            assert sentinel.read_text(encoding="utf-8") == "do not replace"
            assert not (destination / "results.json").exists()
            assert not (destination / "csv").exists()
        elif failing_phase is not None:
            with pytest.raises(RuntimeError, match=f"injected {failing_phase} failure"):
                exporter.export(destination)
            assert failing_phase in observed_phases
            assert not destination.exists()
        else:
            result = exporter.export(destination)
            json_visible = result.json_path.is_file()
            csv_visible = (result.destination / "csv" / "manifest.json").is_file() and all(
                path.is_file() for path in result.csv_paths
            )
            assert json_visible is True
            assert csv_visible is True
            assert (result.destination / "schemas").is_dir()

        assert not any(
            path.name.startswith(f".{destination.name}-") for path in parent.iterdir()
        )
