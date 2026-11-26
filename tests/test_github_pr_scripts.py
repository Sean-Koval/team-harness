"""The github-pr skill's scripts: run_checks.py runs a repository's required checks and wait_ci.py waits for a PR's CI,
each printing a short summary and exiting non-zero on failure (KAN-604). No network: wait_ci.py runs against a fake
`gh` that serves canned answers and records every call, so a test can show it only ever reads."""

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "shared/work-system/skills/github-pr/scripts"
RUN_CHECKS = SCRIPTS / "run_checks.py"
WAIT_CI = SCRIPTS / "wait_ci.py"
HOOK = ROOT / "shared/work-system/hooks/guard_work_system.py"
PY = f'"{sys.executable}"'


def run(script: Path, *args: str, env: dict | None = None, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", str(script), *args], capture_output=True, encoding="utf-8",
                          env=env, cwd=cwd, timeout=60, check=False)


def repo_with(tmp_path: Path, checks: dict[str, str], file: str = "AGENTS.md") -> Path:
    lines = "\n".join(f"- {name}: `{cmd}`" for name, cmd in checks.items())
    (tmp_path / file).write_text(f"# Guide\n\nSome text.\n\n## Verification\n\n{lines}\n\n## Other\n\n"
                                 f"- notacheck: `exit 1`\n", encoding="utf-8")
    return tmp_path


# --- run_checks.py ---------------------------------------------------------------------------------------------

def test_runs_the_verification_list_and_passes(tmp_path):
    root = repo_with(tmp_path, {"lint": f"{PY} -c \"print('ok')\"", "test": f"{PY} -c \"print('fine')\""})
    r = run(RUN_CHECKS, "--root", str(root))
    assert r.returncode == 0, r.stdout + r.stderr
    lines = r.stdout.splitlines()
    assert [ln.split(" (")[0] for ln in lines] == ["PASS lint", "PASS test", "2 passed, 0 failed"]
    assert "ok" not in r.stdout, "a passing check's output is not printed"


def test_falls_back_to_claude_md(tmp_path):
    root = repo_with(tmp_path, {"only": f"{PY} -c \"pass\""}, file="CLAUDE.md")
    r = run(RUN_CHECKS, "--root", str(root))
    assert r.returncode == 0 and r.stdout.startswith("PASS only")


def test_a_failure_prints_a_capped_tail_and_exits_non_zero(tmp_path):
    noisy = f"{PY} -c \"import sys; [print('line', i, 'x' * (500 if i == 99 else 1)) for i in range(100)]; sys.exit(3)\""
    root = repo_with(tmp_path, {"good": f"{PY} -c \"pass\"", "bad": noisy})
    r = run(RUN_CHECKS, "--root", str(root), "--tail", "5")
    assert r.returncode == 1
    lines = r.stdout.splitlines()
    assert lines[0].startswith("PASS good")
    assert lines[1].startswith("FAIL bad (exit 3,")
    tail = lines[2:-1]
    assert [ln.split()[1] for ln in tail] == ["95", "96", "97", "98", "99"]
    assert all(len(ln) <= 202 for ln in tail) and tail[-1].endswith("...")
    assert lines[-1] == "1 passed, 1 failed"


def test_a_check_that_runs_too_long_is_stopped(tmp_path):
    root = repo_with(tmp_path, {"slow": f"{PY} -c \"import time; print('started', flush=True); time.sleep(30)\""})
    r = run(RUN_CHECKS, "--root", str(root), "--timeout", "1")
    assert r.returncode == 1
    assert "FAIL slow (timed out after 1s)" in r.stdout and "started" in r.stdout


def test_check_and_only_choose_what_runs(tmp_path):
    r = run(RUN_CHECKS, "--root", str(tmp_path), "--check", f"a={PY} -c \"pass\"", "--check",
            f"b={PY} -c \"import sys; sys.exit(1)\"", "--only", "a")
    assert r.returncode == 0 and r.stdout.splitlines()[0].startswith("PASS a") and "FAIL" not in r.stdout
    r = run(RUN_CHECKS, "--root", str(tmp_path), "--check", "a=true", "--only", "zzz")
    assert r.returncode == 2 and "unknown check: zzz" in r.stderr


def test_no_list_is_an_error(tmp_path):
    (tmp_path / "AGENTS.md").write_text("# Guide\n\nNo checks here.\n", encoding="utf-8")
    r = run(RUN_CHECKS, "--root", str(tmp_path))
    assert r.returncode == 2 and "no Verification list" in r.stderr


@pytest.mark.parametrize("command", ["gh pr view 1", "x && gh.exe api user", "git push origin HEAD", "(git  push)"])
def test_a_check_may_not_reach_github(tmp_path, command):
    r = run(RUN_CHECKS, "--root", str(tmp_path), "--check", f"sneaky={command}")
    assert r.returncode == 1 and "FAIL sneaky (refused" in r.stdout


# --- wait_ci.py ------------------------------------------------------------------------------------------------

FAKE_GH = textwrap.dedent('''\
    import json, os, sys
    state_path = os.environ["FAKE_GH_STATE"]
    state = json.load(open(state_path, encoding="utf-8"))
    with open(state_path + ".calls", "a", encoding="utf-8") as f:
        f.write(json.dumps(sys.argv[1:]) + "\\n")
    args = sys.argv[1:]
    if args[:2] == ["pr", "checks"]:
        n = state.get("n", 0)
        answers = state["checks"]
        answer = answers[min(n, len(answers) - 1)]
        state["n"] = n + 1
        json.dump(state, open(state_path, "w", encoding="utf-8"))
        if isinstance(answer, dict):
            sys.stderr.write(answer["stderr"] + "\\n")
            sys.exit(answer.get("code", 1))
        print(json.dumps(answer))
        buckets = [c["bucket"] for c in answer]
        sys.exit(8 if "pending" in buckets else 1 if "fail" in buckets else 0)
    if args[:2] == ["run", "view"]:
        sys.stdout.write(state.get("log", ""))
        sys.exit(state.get("log_code", 0))
    sys.stderr.write("fake gh: unexpected call\\n")
    sys.exit(99)
''')


def check(name: str, bucket: str, link: str = "") -> dict:
    return {"name": name, "workflow": "check", "bucket": bucket, "state": bucket.upper(),
            "link": link or f"https://github.com/o/r/actions/runs/11/job/{abs(hash(name)) % 1000}"}


@pytest.fixture
def fake_gh(tmp_path):
    """Write a fake gh and return (env, set_state, calls)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "fake_gh.py").write_text(FAKE_GH, encoding="utf-8")
    sh = bin_dir / "gh"
    sh.write_text(f"#!/bin/sh\nexec \"{sys.executable}\" \"{bin_dir / 'fake_gh.py'}\" \"$@\"\n", encoding="utf-8")
    sh.chmod(0o755)
    (bin_dir / "gh.cmd").write_text(f"@\"{sys.executable}\" \"{bin_dir / 'fake_gh.py'}\" %*\r\n", encoding="utf-8")
    state = tmp_path / "state.json"
    env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ.get("PATH", ""), FAKE_GH_STATE=str(state))

    def set_state(**s):
        state.write_text(json.dumps(s), encoding="utf-8")

    def calls() -> list[list[str]]:
        p = Path(str(state) + ".calls")
        return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []

    return env, set_state, calls


def only_reads(calls: list[list[str]]) -> bool:
    return all(c[:2] in (["pr", "checks"], ["run", "view"]) for c in calls) and calls


def test_waits_until_every_check_passes(fake_gh):
    env, set_state, calls = fake_gh
    set_state(checks=[[check("lint", "pending"), check("test", "pending")],
                      [check("lint", "pass"), check("test", "pending")],
                      [check("lint", "pass"), check("test", "pass"), check("docs", "skipping")]])
    r = run(WAIT_CI, "42", "--repo", "o/r", "--interval", "0", env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    lines = r.stdout.splitlines()
    assert lines[:3] == ["SKIPPED check / docs", "PASS check / lint", "PASS check / test"]
    assert lines[3].startswith("2 passed, 0 failed, 0 pending, 1 skipped")
    c = calls()
    assert len(c) == 3 and c[0][:3] == ["pr", "checks", "42"] and ["--repo", "o/r"] == c[0][3:5]
    assert only_reads(c)


def test_a_failure_stops_the_wait_and_prints_the_log_tail(fake_gh):
    env, set_state, calls = fake_gh
    log = "".join(f"test\tRun pytest\t2026-11-26T10:00:{i:02d}.0000000Z line {i}\n" for i in range(50))
    log += "test\tRun pytest\t2026-11-26T10:01:00.0000000Z " + "y" * 400 + "\n"
    link = "https://github.com/o/r/actions/runs/123/job/456"
    set_state(checks=[[check("lint", "pending"), check("test", "fail", link)]], log=log)
    r = run(WAIT_CI, "--interval", "0", "--tail", "3", env=env)
    assert r.returncode == 1
    lines = r.stdout.splitlines()
    assert lines[0] == f"FAIL check / test  {link}"
    assert lines[1:3] == ["  line 48", "  line 49"] and lines[3].startswith("  yyy") and len(lines[3]) <= 202
    assert lines[4] == "PENDING check / lint"
    assert lines[5].startswith("0 passed, 1 failed, 1 pending")
    c = calls()
    assert ["run", "view", "--job", "456", "--log-failed"] in c and only_reads(c)
    assert sum(x[:2] == ["pr", "checks"] for x in c) == 1, "fails fast without --all"


def test_all_waits_past_a_failure(fake_gh):
    env, set_state, calls = fake_gh
    set_state(checks=[[check("a", "fail", "https://example.com/ext"), check("b", "pending")],
                      [check("a", "fail", "https://example.com/ext"), check("b", "pass")]])
    r = run(WAIT_CI, "--interval", "0", "--all", env=env)
    assert r.returncode == 1
    assert r.stdout.splitlines()[:2] == ["FAIL check / a  https://example.com/ext", "PASS check / b"]
    assert not any(x[:2] == ["run", "view"] for x in calls()), "no Actions log for an outside check"


def test_times_out_with_checks_pending(fake_gh):
    env, set_state, _ = fake_gh
    set_state(checks=[[check("slow", "pending")]])
    r = run(WAIT_CI, "--interval", "0.05", "--timeout", "0.3", env=env)
    assert r.returncode == 2
    assert "PENDING check / slow" in r.stdout and "timed out after 0.3s with checks pending" in r.stdout


def test_no_checks_reported(fake_gh):
    env, set_state, _ = fake_gh
    set_state(checks=[{"stderr": "no checks reported on the 'x' branch"}])
    r = run(WAIT_CI, "--interval", "0.05", "--timeout", "0.2", env=env)
    assert r.returncode == 2 and r.stdout.startswith("no checks reported after")


def test_a_gh_error_is_exit_3(fake_gh):
    env, set_state, _ = fake_gh
    set_state(checks=[{"stderr": "no pull requests found for branch \"x\""}])
    r = run(WAIT_CI, "--interval", "0", env=env)
    assert r.returncode == 3 and "no pull requests found" in r.stderr


def test_gh_missing_is_exit_3(tmp_path):
    env = dict(os.environ, PATH=str(tmp_path))
    r = run(WAIT_CI, env=env)
    assert r.returncode == 3 and "not on PATH" in r.stderr


# --- both ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("script", [RUN_CHECKS, WAIT_CI], ids=lambda p: p.name)
def test_the_guard_lets_the_scripts_run(script):
    """The hook judges a script by its contents; these name no merge, approval or push, so a session may run them."""
    for command in (f"python {script}", f"python {script} 12 --timeout 60"):
        event = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(ROOT)}
        r = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(event), capture_output=True,
                           encoding="utf-8", check=False)
        assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("script", [RUN_CHECKS, WAIT_CI], ids=lambda p: p.name)
def test_the_scripts_are_stdlib_and_render_unchanged(script):
    text = script.read_text(encoding="utf-8")
    assert "{{" not in text and "}}" not in text, "sync_shared.py renders {{name}} in every shared file"
    imports = {ln.split()[1].split(".")[0] for ln in text.splitlines() if ln.startswith(("import ", "from "))}
    assert imports <= set(sys.stdlib_module_names) | {"__future__"}, imports


def test_the_skill_points_at_the_scripts():
    skill = (ROOT / "shared/work-system/skills/github-pr/SKILL.md").read_text(encoding="utf-8")
    assert "scripts/run_checks.py" in skill and "scripts/wait_ci.py" in skill
