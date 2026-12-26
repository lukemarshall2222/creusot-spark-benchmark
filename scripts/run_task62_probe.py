"""Run compiler and Track 2 plans through the authenticated worker."""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

from scbench.study.runtime import StudySettings
from scbench.study.task62_probe import dispatch_plans, prepare_plans

ROOT = Path(__file__).resolve().parents[1]
WORKER_ROOT = ROOT / "study/real-tools/worker"
POLICY = WORKER_ROOT / "approved-plan-policy.json"
CONFIGURATION = WORKER_ROOT / "configuration-lock.bin"
CONTAINER = "study_worker_1"


def restart_worker() -> None:
    result = subprocess.run(("podman", "restart", CONTAINER), check=False, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or "worker restart failed")
    time.sleep(20)


def main() -> None:
    settings = StudySettings.from_environment()
    if not settings.worker_configured or settings.worker_identity is None:
        raise RuntimeError("authenticated worker configuration is required")
    original_policy = POLICY.read_bytes()
    original_configuration = CONFIGURATION.read_bytes()
    try:
        plans = prepare_plans(ROOT, worker_identity=settings.worker_identity)
        prefix = os.environ.get("SCBENCH_TASK62_SCENARIO_PREFIX")
        if prefix:
            plans = tuple(plan for plan in plans if plan.stages[-1].stage_id.startswith(prefix))
            if not plans:
                raise RuntimeError(f"unknown Task 6.2 scenario prefix: {prefix}")
        restart_worker()
        summary = dispatch_plans(ROOT, plans, settings)
        print(json.dumps({"counts": summary["counts"], "result_count": len(summary["results"])}, sort_keys=True))
    finally:
        POLICY.write_bytes(original_policy)
        CONFIGURATION.write_bytes(original_configuration)
        restart_worker()


if __name__ == "__main__":
    main()
