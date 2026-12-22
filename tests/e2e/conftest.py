from __future__ import annotations

import os
import platform
import shutil
from pathlib import Path

import pytest

from tests.e2e.harness import E2E_ENVIRONMENT, E2EPrerequisiteError, load_e2e_harness


def _missing_prerequisites() -> tuple[str, ...]:
    missing: list[str] = []
    if shutil.which("podman") is None:
        missing.append("podman executable not found")
    if platform.system() != "Linux":
        missing.append(f"qualifying Linux host unavailable (found {platform.system()})")
    for name in E2E_ENVIRONMENT:
        if not os.environ.get(name):
            missing.append(f"{name} is not set")
    return tuple(missing)


TASK29_E2E_FILES = {
    "test_negative_scenarios.py",
    "test_reproduction_scenarios.py",
    "test_track_scenarios.py",
}


def _is_e2e_item(item: pytest.Item) -> bool:
    """Select only Task 29's external-container scenarios.

    Task 35's fake-worker macOS scenario is intentionally self-contained and
    must not inherit Task 29's PostgreSQL, image, or scored-Linux prerequisites.
    """
    try:
        path = Path(str(item.path))
        return path.is_relative_to(Path(__file__).parent) and path.name in TASK29_E2E_FILES
    except (AttributeError, ValueError):
        return Path(str(item.path)).name in TASK29_E2E_FILES


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    del config
    selected = [item for item in items if _is_e2e_item(item)]
    if not selected:
        return
    for item in selected:
        item.add_marker(pytest.mark.containers)
        item.add_marker(pytest.mark.postgres)
        item.add_marker(pytest.mark.linux_host)

    configured = tuple(name for name in E2E_ENVIRONMENT if os.environ.get(name))
    missing = _missing_prerequisites()
    if not configured:
        reason = "Task 29 e2e prerequisites unavailable: " + "; ".join(missing)
        marker = pytest.mark.skip(reason=reason)
        for item in selected:
            item.add_marker(marker)
        return
    absent_variables = tuple(
        item for item in missing if item.endswith(" is not set")
    )
    if absent_variables:
        raise pytest.UsageError(
            "partial Task 29 e2e configuration is forbidden; configure all prerequisites or unset all Task 29 variables: "
            + "; ".join(absent_variables)
        )


@pytest.fixture(scope="session")
def e2e_harness(tmp_path_factory: pytest.TempPathFactory):
    try:
        harness = load_e2e_harness(tmp_path_factory.mktemp("task29-e2e"))
    except E2EPrerequisiteError as error:
        if error.malformed:
            raise pytest.UsageError(str(error)) from error
        pytest.skip(str(error))
    with harness:
        yield harness
