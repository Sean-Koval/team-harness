"""The verify-app skill's control CLI launches, checks and stops an app, and its template records a walkthrough (KAN-669).

The browser run needs Node, network for `npm install` and a Chromium Playwright can launch, so it runs only when
VERIFY_BROWSER_REQUIRED=1, as tests/test_standard_examples.py does with STANDARD_BROWSER_REQUIRED.
"""

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "shared/work-system/skills/verify-app"
TEMPLATE = SKILL / "template"
DIALOG = ROOT / "shared/work-system/skills/implement-standard/examples/dialog"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def app(tmp_path):
    """A copy of the template whose verify.json serves the dialog example on a free port."""
    copy = shutil.copytree(TEMPLATE, tmp_path / "verify-dialog")
    port = free_port()
    config = json.loads((copy / "verify.json").read_text(encoding="utf-8"))
    config.update(base_url=f"http://127.0.0.1:{port}", cwd=str(DIALOG), start_timeout=15,
                  launch=[sys.executable, "-m", "http.server", "--bind", "127.0.0.1", str(port)])
    (copy / "verify.json").write_text(json.dumps(config), encoding="utf-8")
    yield copy
    ctl(copy, "cleanup")


def ctl(copy: Path, *args: str) -> tuple[int, dict]:
    r = subprocess.run([sys.executable, str(copy / "verifyctl.py"), *args], capture_output=True, text=True, timeout=120)
    return r.returncode, json.loads(r.stdout)


def gone(pid: int) -> bool:
    stat = Path(f"/proc/{pid}/stat")
    if stat.exists():  # a zombie nobody reaped holds no port and runs nothing
        return stat.read_text().split(") ")[-1].startswith("Z")
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    return False


def test_the_skill_names_itself():
    head = (SKILL / "SKILL.md").read_text(encoding="utf-8").split("---")[1]
    assert re.search(r"^name: verify-app$", head, re.M)
    assert re.search(r"^name: verify-<app>$", (TEMPLATE / "SKILL.md.tmpl").read_text(encoding="utf-8"), re.M)


@pytest.mark.parametrize("command", ["launch", "doctor", "cleanup"])
def test_dry_run_prints_json_and_runs_nothing(app, command):
    code, dry = ctl(app, command, "--dry-run")
    assert code == 0 and dry["dry_run"], dry
    if command == "launch":
        assert dry["launch"][1:3] == ["-m", "http.server"]
    assert not (app / ".verify").exists()


def test_launch_doctor_cleanup_round_trip(app):
    code, up = ctl(app, "launch")
    assert code == 0, up
    base = json.loads((app / "verify.json").read_text(encoding="utf-8"))["base_url"]
    with urllib.request.urlopen(base + "/index.html", timeout=5) as r:
        assert b"Saved drafts" in r.read()
    code, health = ctl(app, "doctor")
    assert code == 0 and health["status"] == "HTTP 200", health

    code, down = ctl(app, "cleanup")
    assert code == 0 and down["stopped"] == up["pid"], down
    deadline = time.monotonic() + 5
    while not gone(up["pid"]) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert gone(up["pid"]), "cleanup left the app running"
    assert not (app / ".verify").exists()
    assert ctl(app, "cleanup")[0] == 0  # twice is fine


def test_doctor_says_what_to_do_when_the_app_is_down(app):
    code, health = ctl(app, "doctor")
    assert code == 1 and not health["ok"]
    assert "not healthy" in health["error"] and "verifyctl.py launch" in health["fix"]


def test_launch_reports_an_app_that_exits(app):
    config = json.loads((app / "verify.json").read_text(encoding="utf-8"))
    config["launch"] = [sys.executable, "-c", "import sys; print('boom'); sys.exit(3)"]
    (app / "verify.json").write_text(json.dumps(config), encoding="utf-8")
    code, up = ctl(app, "launch")
    assert code == 1 and "exited with 3" in up["error"] and "boom" in up["log"], up


def test_browser_walkthrough_records_a_video(app):
    if os.getenv("VERIFY_BROWSER_REQUIRED") != "1":
        pytest.skip("Set VERIFY_BROWSER_REQUIRED=1 with Node and a Playwright Chromium to record the walkthrough.")
    npm = shutil.which("npm")
    assert npm, "VERIFY_BROWSER_REQUIRED=1 needs npm on PATH"
    subprocess.run([npm, "install"], cwd=app, check=True, timeout=300)
    assert ctl(app, "launch")[0] == 0
    subprocess.run([npm, "run", "evidence"], cwd=app, check=True, timeout=300)
    assert list((app / "evidence").rglob("*.webm")), "the walkthrough recorded no video"
