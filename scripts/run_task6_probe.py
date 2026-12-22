"""Run Task 6 positive corpus probes through the existing authenticated worker.

The script temporarily installs a Task 6 allow-list in the already pinned worker,
restarts only that worker so it reloads the immutable policy, dispatches plans,
and restores the previous policy and configuration in a finally block. It never
builds or rebuilds an OCI image.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

from scbench.study.runtime import StudySettings
from scbench.study.task6_probe import dispatch_task6_plans, prepare_task6_plans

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
        plans = prepare_task6_plans(
            ROOT,
            worker_identity=settings.worker_identity,
            worker_root=WORKER_ROOT,
        )
        selector = os.environ.get("SCBENCH_TASK6_SCENARIO")
        if selector:
            plans = tuple(plan for plan in plans if plan.stages[-1].stage_id == selector)
            if not plans:
                raise RuntimeError(f"unknown Task 6 scenario: {selector}")
        restart_worker()
        summary = dispatch_task6_plans(ROOT, plans, settings)
        print(json.dumps({"counts": summary["counts"], "result_count": len(summary["results"])}, sort_keys=True))
    finally:
        POLICY.write_bytes(original_policy)
        CONFIGURATION.write_bytes(original_configuration)
        restart_worker()


if __name__ == "__main__":
    main()
