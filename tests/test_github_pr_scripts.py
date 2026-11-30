"""The github-pr skill's scripts: run_checks.py runs a repository's required checks and wait_ci.py waits for a PR's CI,
each printing a short summary and exiting non-zero on failure (KAN-604). No network: wait_ci.py runs against a fake
`gh` that serves canned answers and records every call, so a test can show it only ever reads."""

import importlib.util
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


def load(script: Path):
    """The script as a module, for the parts a subprocess can't show (sleep lengths, the Python 3.10 parser)."""
    spec = importlib.util.spec_from_file_location(f"github_pr_{script.stem}", script)
    mod = importlib.util.module_from_spec(spec)
    dont, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # a __pycache__ in the skill would be a stray file
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = dont
    return mod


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
def test_the_tripwire_refuses_a_check_that_reaches_github_before_anything_runs(tmp_path, command):
    marker = tmp_path / "ran"
    r = run(RUN_CHECKS, "--root", str(tmp_path), "--check", f"first={PY} -c \"open('ran', 'w')\"",
            "--check", f"sneaky={command}")
    assert r.returncode == 2 and r.stdout.startswith("REFUSED sneaky:") and "PASS" not in r.stdout
    assert not marker.exists()


AI_DLC_TOML = textwrap.dedent('''\
    [project]
    name = "x"

    [checks]
    required = [
      "test",
      "lint",  # lint after test, as listed
    ]

    [checks.commands]
    lint = "{py} -c \\"print('lint')\\""
    test = "{py} -c \\"print('test')\\""
    extra = "{py} -c \\"import sys; sys.exit(1)\\""

    [agents]
    x = "y"
''')


def toml_repo(tmp_path: Path) -> Path:
    py = sys.executable.replace("\\", "\\\\")
    (tmp_path / "ai-dlc.toml").write_text(AI_DLC_TOML.replace("{py}", f'\\"{py}\\"'), encoding="utf-8")
    return tmp_path


def test_ai_dlc_toml_runs_the_required_commands_in_order(tmp_path):
    root = toml_repo(repo_with(tmp_path, {"fromagents": "exit 1"}))
    r = run(RUN_CHECKS, "--root", str(root))
    assert r.returncode == 0, r.stdout + r.stderr
    assert [ln.split(" (")[0] for ln in r.stdout.splitlines()] == ["PASS test", "PASS lint", "2 passed, 0 failed"]


def test_check_wins_over_ai_dlc_toml(tmp_path):
    r = run(RUN_CHECKS, "--root", str(toml_repo(tmp_path)), "--check", f"mine={PY} -c \"pass\"")
    assert r.returncode == 0 and r.stdout.splitlines()[0].startswith("PASS mine")


def test_without_required_every_command_runs(tmp_path):
    (tmp_path / "ai-dlc.toml").write_text(f'[checks.commands]\nonly = "{sys.executable.replace(chr(92), "/")} -V"\n',
                                          encoding="utf-8")
    r = run(RUN_CHECKS, "--root", str(tmp_path))
    assert r.returncode == 0 and r.stdout.startswith("PASS only")


def test_a_required_check_without_a_command_is_an_error(tmp_path):
    (tmp_path / "ai-dlc.toml").write_text('[checks]\nrequired = ["gone"]\n\n[checks.commands]\nx = "true"\n',
                                          encoding="utf-8")
    r = run(RUN_CHECKS, "--root", str(tmp_path))
    assert r.returncode == 2 and "required check gone has no command" in r.stderr


def test_the_python_310_parser_reads_what_tomllib_reads(tmp_path):
    tomllib = pytest.importorskip("tomllib")
    text = (toml_repo(tmp_path) / "ai-dlc.toml").read_text(encoding="utf-8")
    checks = tomllib.loads(text)["checks"]
    assert load(RUN_CHECKS)._parse_toml_lines(text) == (checks["commands"], checks["required"])
    one_line = '[checks]\nrequired = ["a", "b"]\n[checks.commands]\n"a" = "x"\nb = "y"  # note\n'
    assert load(RUN_CHECKS)._parse_toml_lines(one_line) == ({"a": "x", "b": "y"}, ["a", "b"])


PARSER_CASES = {
    "single quotes": "[checks]\nrequired = ['lint', \"test\"]\n[checks.commands]\nlint = 'ruff check \"src\" C:\\\\x'\n"
                     "'test' = \"pytest\"\n",
    "section comment": "[checks] # the gate\nrequired = [\"a\"] # one\n[ checks.commands ]  # commands\na = \"x\" # y\n",
    "escapes": '[checks.commands]\ntab = "a\\tb"\nquote = "say \\"hi\\" \\\\ \\u00e9 \\U0001F600"\nhash = "x # not a comment"\n',
    "multi-line array": "[checks]\nrequired = [\n  'a', # first\n  # a comment line\n  \"b\",\n]\n[checks.commands]\n"
                        "a = 'x'\nb = 'y'\n",
    "other tables": "name = 'p'\nchecksum = 'x'\n[agents]\ncommands = { a = 'x' }\n[checks.commands]\na = 'x'\n",
}


@pytest.mark.parametrize("text", PARSER_CASES.values(), ids=PARSER_CASES.keys())
def test_the_python_310_parser_matches_tomllib(text):
    tomllib = pytest.importorskip("tomllib")
    checks = tomllib.loads(text).get("checks", {})
    assert load(RUN_CHECKS)._parse_toml_lines(text) == (checks.get("commands", {}), checks.get("required"))


UNREADABLE = {
    "inline table": ("[checks]\nrequired = ['a']\ncommands = { a = 'x' }\n", 3),
    "dotted under checks": ("[checks]\ncommands.a = 'x'\n", 2),
    "dotted at the top": ("name = 'p'\nchecks.commands.a = 'x'\n", 2),
    "dotted command key": ("[checks.commands]\na.fast = 'x'\n", 2),
    "sub-table": ("[checks.commands.a]\nrun = 'x'\n", 1),
    "multi-line string": ('[checks.commands]\na = """x"""\n', 2),
    "not a string": ("[checks.commands]\na = 1\n", 2),
}


@pytest.mark.parametrize(("text", "line"), UNREADABLE.values(), ids=UNREADABLE.keys())
def test_the_python_310_parser_names_the_line_it_cannot_read(text, line):
    mod = load(RUN_CHECKS)
    with pytest.raises(mod.ConfigError, match=rf"^ai-dlc.toml line {line}: "):
        mod._parse_toml_lines(text)


# --- wait_ci.py ------------------------------------------------------------------------------------------------

FAKE_GH = textwrap.dedent('''\
    import json, os, sys
    state_path = os.environ["FAKE_GH_STATE"]
    state = json.load(open(state_path, encoding="utf-8"))
    with open(state_path + ".calls", "a", encoding="utf-8") as f:
        f.write(json.dumps(sys.argv[1:]) + "\\n")
    args = sys.argv[1:]
    if state.get("sleep") and (args[:1] == ["run"] or not state.get("sleep_run_only")):
        import time
        time.sleep(state["sleep"])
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
        if state.get("log_code"):
            sys.stderr.write("run 123 is still in progress; logs will be available when it is complete\\n")
            sys.exit(state["log_code"])
        sys.stdout.write(state.get("log", ""))
        sys.exit(0)
    if args[:1] == ["api"] and "api_log" in state:
        sys.stdout.write(state["api_log"])
        sys.exit(0)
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
    def read(c: list[str]) -> bool:
        if c[:1] == ["api"]:  # only the jobs logs endpoint, as a GET with no fields
            return len(c) == 2 and c[1].startswith("repos/") and c[1].endswith("/logs") and "/actions/jobs/" in c[1]
        return c[:2] in (["pr", "checks"], ["run", "view"])
    return bool(calls) and all(read(c) for c in calls)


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
    assert ["run", "view", "--job", "456", "--log-failed", "--repo", "o/r"] in c and only_reads(c)
    assert not any(x[:1] == ["api"] for x in c)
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


def test_a_running_job_s_log_comes_from_the_api(fake_gh):
    env, set_state, calls = fake_gh
    link = "https://github.com/o/r/actions/runs/123/job/456"
    api_log = "".join(f"2026-11-26T10:00:{i:02d}.1234567Z step {i}\n" for i in range(10))
    set_state(checks=[[check("test", "fail", link), check("lint", "pending")]], log_code=1, api_log=api_log)
    r = run(WAIT_CI, "--interval", "0", "--tail", "2", env=env)
    assert r.returncode == 1
    assert r.stdout.splitlines()[1:3] == ["  step 8", "  step 9"]
    c = calls()
    assert ["api", "repos/o/r/actions/jobs/456/logs"] in c and only_reads(c)


def test_an_empty_list_is_no_checks(fake_gh):
    env, set_state, _ = fake_gh
    set_state(checks=[[]])
    r = run(WAIT_CI, "--interval", "0.05", "--timeout", "0.2", env=env)
    assert r.returncode == 2 and r.stdout.startswith("no checks reported after") and "0 passed" not in r.stdout


def in_process(fake_gh, monkeypatch):
    env = fake_gh[0]
    monkeypatch.setenv("PATH", env["PATH"])
    monkeypatch.setenv("FAKE_GH_STATE", env["FAKE_GH_STATE"])
    return load(WAIT_CI)


def test_a_gh_call_gets_only_the_time_left(fake_gh, monkeypatch, capsys):
    fake_gh[1](checks=[[check("x", "pending")]], sleep=3)
    mod = in_process(fake_gh, monkeypatch)
    monkeypatch.setattr(mod, "MIN_CALL", 0.5)
    assert mod.main(["--timeout", "1"]) == 3
    assert "did not answer within 1s" in capsys.readouterr().err


def test_the_read_at_the_deadline_still_gets_its_answer(fake_gh):
    """Backoff's last wait ends at the deadline; the read after it gets MIN_CALL, not what is left (nothing)."""
    env, set_state, calls = fake_gh
    set_state(checks=[[check("x", "pending")]], sleep=1.5)
    r = run(WAIT_CI, "--timeout", "4", env=env)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "PENDING check / x" in r.stdout and "timed out after 4s with checks pending" in r.stdout
    assert len(calls()) == 2


def test_a_log_read_that_does_not_answer_ends_nothing(fake_gh, monkeypatch, capsys):
    link = "https://github.com/o/r/actions/runs/123/job/456"
    fake_gh[1](checks=[[check("test", "fail", link)]], sleep=3, sleep_run_only=True)
    mod = in_process(fake_gh, monkeypatch)
    monkeypatch.setattr(mod, "MIN_CALL", 0.5)
    assert mod.main(["--timeout", "1", "--interval", "0"]) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[0] == f"FAIL check / test  {link}"
    assert out[1].startswith("  (log not available: the GitHub CLI did not answer within")
    assert out[2].startswith("0 passed, 1 failed")


class FakeClock:
    def __init__(self):
        self.now, self.sleeps = 1000.0, []

    def monotonic(self):
        return self.now

    def sleep(self, s):
        self.sleeps.append(s)
        self.now += s


@pytest.mark.parametrize(("interval", "first"), [(None, [10, 15, 22.5, 33.75, 50.625, 75.9375, 90, 90]),
                                                 ("2", [2, 3, 4.5, 6.75, 10.125])])
def test_waits_back_off_to_a_cap_and_stop_at_the_deadline(fake_gh, monkeypatch, interval, first):
    env, set_state, calls = fake_gh
    set_state(checks=[[check("slow", "pending")]])
    monkeypatch.setenv("PATH", env["PATH"])
    monkeypatch.setenv("FAKE_GH_STATE", env["FAKE_GH_STATE"])
    mod = load(WAIT_CI)
    clock = FakeClock()
    monkeypatch.setattr(mod, "time", clock)
    code = mod.main(["--timeout", "400"] + (["--interval", interval] if interval else []))
    assert code == 2
    assert clock.sleeps[:len(first)] == pytest.approx(first)
    assert max(clock.sleeps) <= 90 and sum(clock.sleeps) == pytest.approx(400)
    assert len(calls()) == len(clock.sleeps) + 1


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
