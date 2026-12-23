"""Run the special-flow and reliability-flow verification scripts."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest
from algoos_testing.local_cluster import ROOT


@pytest.mark.integration
@pytest.mark.parametrize(
    "script", ["tests/scenarios/verify_special_flow.py", "tests/scenarios/verify_reliability_flow.py"]
)
def test_verification_flow(script: str) -> None:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        str(path)
        for path in [
            ROOT / "nodes/control/python",
            ROOT / "nodes/data/python",
            ROOT / "nodes/workers/public/python",
            ROOT / "tests/support",
            *(ROOT / "nodes/workers" / role / "agent" for role in ("compile", "eval", "special")),
        ]
    )
    result = subprocess.run(
        [sys.executable, str(ROOT / script), "--actor", "pytest"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-4000:]
    assert "[通过]" in result.stdout
