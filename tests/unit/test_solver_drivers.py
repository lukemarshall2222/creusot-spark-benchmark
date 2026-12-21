from __future__ import annotations

from pathlib import Path

from scbench.solvers.drivers import resolve_driver_bundle


def test_driver_bundle_visits_cycle_once_and_hashes_recursive_imports(tmp_path: Path) -> None:
    root = tmp_path / "root.drv"
    common = tmp_path / "common.drv"
    root.write_text('import "common.drv"\nroot bytes\n', encoding="utf-8")
    common.write_text('import "root.drv"\ncommon bytes\n', encoding="utf-8")

    resolved = resolve_driver_bundle(driver_name="z3-smt2", driver_path=root)

    assert resolved.bundle_hash.state == "value"
    assert {Path(item.path).name for item in resolved.files} == {"root.drv", "common.drv"}
    assert len(resolved.files) == 2


def test_unresolved_driver_and_import_are_recorded_as_missing(tmp_path: Path) -> None:
    absent = resolve_driver_bundle(driver_name="missing", driver_path=None)
    root = tmp_path / "root.drv"
    root.write_text('import "absent.drv"\n', encoding="utf-8")
    unresolved = resolve_driver_bundle(driver_name="broken", driver_path=root)

    assert absent.bundle_hash.state == "unavailable"
    assert absent.bundle_hash.reason_code == "missing-solver-driver"
    assert unresolved.bundle_hash.state == "unavailable"
    assert unresolved.bundle_hash.reason_code == "unresolved-driver-import"
    assert unresolved.unresolved_imports == ("absent.drv",)
