"""The formal-verify skill's worked example (KAN-670): its property test passes on the close-ticket gate and fails on
the broken variant, which counts a green run on an older commit. A check that never failed proves nothing."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1] / "shared/work-system/skills/formal-verify"
EXAMPLE = SKILL / "examples/close-gate"


def run_property(tmp_path: Path, impl: str) -> subprocess.CompletedProcess:
    pytest.importorskip("hypothesis")
    work = shutil.copytree(EXAMPLE, tmp_path / "close-gate")   # Hypothesis writes .hypothesis/ in the working dir
    env = {**os.environ, "GATE_IMPL": impl}
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_gate.py"],
                          cwd=work, env=env, capture_output=True, text=True, timeout=120)


def test_frontmatter_name_matches_the_directory():
    head = (SKILL / "SKILL.md").read_text(encoding="utf-8").split("---")[1]
    assert re.search(r"^name: (\S+)$", head, re.M).group(1) == SKILL.name


def test_property_passes_on_the_gate(tmp_path):
    result = run_property(tmp_path, "gate")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "2 passed" in result.stdout


def test_property_fails_on_the_broken_gate(tmp_path):
    result = run_property(tmp_path, "gate_broken")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "FAILED test_gate.py::test_never_closes_without_a_green_receipt_on_head" in result.stdout
    assert "Failing explicit example" in result.stdout and "'b2'" in result.stdout   # the same input every run
