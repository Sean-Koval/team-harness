"""scripts/doctor.py: one readable preflight for a laptop, with fakes for claude, gh, hangar, flightdeck and MCP."""

import json
import os
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import doctor  # noqa: E402
import install_local as il  # noqa: E402
from test_doctor_live import mcp_server  # noqa: E402, F401  (the fake MCP server, shared)

WORK = ROOT / "harnesses/work-default"
SUITE = ROOT / "harnesses/suite-default"
LOCK = yaml.safe_load((WORK / "harness.lock").read_text(encoding="utf-8"))
PINNED = LOCK["runtime"]["version"]
SECRET = "Bearer s3cret-value-never-printed"
pytestmark = pytest.mark.skipif(os.name == "nt", reason="the hooks probe through sh here; Windows has its own tests")


def channel_of(harness: Path) -> str:
    chans = yaml.safe_load((ROOT / "channels.yaml").read_text(encoding="utf-8"))
    lock = yaml.safe_load((harness / "harness.lock").read_text(encoding="utf-8"))
    return next(c for c, d in chans[lock["name"]].items() if d == il.harness_digest(lock))


def mcp_list_all(lock=LOCK) -> str:
    rows = ["Checking MCP server health…", ""]
    for m in lock["binding"]["mcp"]:
        if m["transport"] == "http":
            rows.append(f"{m['name']}: {m['endpoint']} (HTTP) - ✓ Connected")
        else:
            rows.append(f"{m['name']}: {m['command']} {' '.join(m.get('args') or [])} - ✓ Connected")
    return "\n".join(rows) + "\n"


class Fake:
    """Answers for the programs the doctor runs; python3 and git really run. Records every argv."""

    def __init__(self, over=None):
        self.calls = []
        self.cwds = []
        self.answers = {
            ("claude", "--version"): (0, f"{PINNED} (Claude Code)\n"),
            ("claude", "mcp", "list"): (0, mcp_list_all()),
            ("claude", "-p"): (0, "ok\n"),
            ("gh", "auth", "status"): (0, ("github.com\n  ✓ Logged in to github.com account dev (keyring)\n"
                                           "  - Token scopes: 'gist', 'read:org', 'repo', 'workflow'\n")),
            ("hangar", "trace", "import"): (0, "Usage: hangar trace import\n"),
            ("flightdeck", "ingest", "file"): (0, "Usage: flightdeck ingest file\n"),
        }
        self.answers.update(over or {})

    def __call__(self, argv, timeout=60, cwd=None):
        self.calls.append(argv)
        self.cwds.append(cwd)
        for n in range(len(argv), 0, -1):
            if tuple(argv[:n]) in self.answers:
                return self.answers[tuple(argv[:n])]
        if argv[0] in ("python3", "py", "git"):
            return doctor.run_cmd(argv, timeout)
        return None, f"{argv[0]} not found on PATH"


@pytest.fixture
def laptop(tmp_path):
    """A scratch HOME and a project with work-default installed in project scope, as a teammate would."""
    home, proj = tmp_path / "home", tmp_path / "proj"
    (home / ".claude" / "projects").mkdir(parents=True)
    proj.mkdir()
    assert il.main([str(WORK), "--scope", "project", "--target", str(proj), "--channel", channel_of(WORK),
                    "--allow-dirty", "--apply"]) == 0
    return home, proj


def doc(home, proj, *args, fake=None, env=None, harness=WORK):
    fake = fake or Fake()
    rc = doctor.main([str(harness), "--home", str(home), "--target", str(proj), "--json", *args], run=fake,
                     env=env if env is not None else {})
    return rc, fake


def checks(capsys) -> dict:
    out = json.loads(capsys.readouterr().out)
    assert out["schema"] == "team-harness.doctor/v1"
    return {c["id"]: c for c in out["checks"]}


def test_scratch_home_prints_every_check(laptop, capsys):
    home, proj = laptop
    rc = doctor.main([str(WORK), "--home", str(home), "--target", str(proj), "--skip", "checkout"], run=Fake(),
                     env={})
    out = capsys.readouterr().out
    ids = ["claude", "model", "python", "pyyaml", "install", "hooks", "channel", "checkout", "one-harness", "guide",
           "settings", "mcp:ai-dlc", "mcp:atlassian", "mcp:github", "gh", "org", "allowlist", "capture"]
    lines = [ln.split() for ln in out.splitlines()[1:]
             if ln.startswith("  ") and ln.split()[0] in ("ok", "fix", "skip")]
    assert [ln[1] for ln in lines] == ids
    # the public example org is a placeholder, so a work install always has that one to fix
    assert rc == 1 and out.rstrip().endswith("1 to fix: org")
    assert "fix: add your company's org" in out


def test_json_names_the_install_and_the_fixes(laptop, capsys):
    home, proj = laptop
    rc, _ = doc(home, proj)
    c = checks(capsys)
    assert rc == 1 and c["org"]["status"] == "fix" and "placeholder: true" in c["org"]["summary"]
    for cid in ("claude", "python", "pyyaml", "install", "hooks", "channel", "one-harness", "guide", "settings",
                "mcp:github", "mcp:atlassian", "mcp:ai-dlc", "gh", "capture"):
        assert c[cid]["status"] == "ok", (cid, c[cid])
    assert c["model"]["status"] == "skip" and c["allowlist"]["status"] == "skip"


def test_suite_default_takes_no_org(tmp_path, capsys):
    home, proj = tmp_path / "h", tmp_path / "p"
    (home / ".claude" / "projects").mkdir(parents=True)
    proj.mkdir()
    assert il.main([str(SUITE), "--scope", "project", "--target", str(proj), "--channel", channel_of(SUITE),
                    "--allow-dirty", "--apply"]) == 0
    capsys.readouterr()
    lock = yaml.safe_load((SUITE / "harness.lock").read_text(encoding="utf-8"))
    fake = Fake({("claude", "--version"): (0, f"{lock['runtime']['version']} (Claude Code)"),
                   ("claude", "mcp", "list"): (0, mcp_list_all(lock))})
    doc(home, proj, fake=fake, harness=SUITE)
    assert checks(capsys)["org"]["status"] == "skip"


def test_not_installed_says_how(tmp_path, capsys):
    rc, _ = doc(tmp_path / "h", tmp_path / "p")
    c = checks(capsys)
    assert rc == 1 and c["install"]["status"] == "fix"
    # absolute paths, since the doctor runs from the project, not the team-harness checkout
    assert f"{ROOT / 'scripts/install_local.py'} {WORK} --scope project --target" in c["install"]["fix"]
    assert c["hooks"]["status"] == "skip" and c["org"]["status"] == "skip"


def test_older_claude_is_a_fix_newer_only_with_exact_runtime(laptop, capsys):
    home, proj = laptop
    doc(home, proj, fake=Fake({("claude", "--version"): (0, "1.0.0 (Claude Code)")}))
    c = checks(capsys)["claude"]
    assert c["status"] == "fix" and c["fix"] == f"claude install {PINNED}"
    newer = Fake({("claude", "--version"): (0, "99.0.0 (Claude Code)")})
    doc(home, proj, fake=newer)
    assert checks(capsys)["claude"]["status"] == "ok"
    doc(home, proj, "--exact-runtime", fake=Fake({("claude", "--version"): (0, "99.0.0 (Claude Code)")}))
    assert checks(capsys)["claude"]["status"] == "fix"


def test_claude_missing(laptop, capsys):
    home, proj = laptop
    fake = Fake()
    del fake.answers[("claude", "--version")]
    del fake.answers[("claude", "mcp", "list")]
    doc(home, proj, fake=fake)
    c = checks(capsys)
    assert c["claude"]["status"] == "fix" and "install Claude Code" in c["claude"]["fix"]
    assert c["mcp:github"]["status"] == "skip"


def test_live_asks_the_lock_model_once(laptop, capsys):
    home, proj = laptop
    _, fake = doc(home, proj, "--live")
    assert checks(capsys)["model"]["status"] == "ok"
    asked = [a for a in fake.calls if a[:2] == ["claude", "-p"]]
    assert len(asked) == 1 and asked[0][asked[0].index("--model") + 1] == LOCK["model"]["id"]
    doc(home, proj, "--live", fake=Fake({("claude", "-p"): (1, "model not available")}))
    assert checks(capsys)["model"]["status"] == "fix"


def test_mcp_missing_wrong_endpoint_and_auth(laptop, capsys):
    home, proj = laptop
    listing = mcp_list_all().replace("github: https://api.githubcopilot.com/mcp/", "github: https://example.test/mcp")
    listing = listing.replace("atlassian: https://mcp.atlassian.com/v1/mcp (HTTP) - ✓ Connected",
                              "atlassian: https://mcp.atlassian.com/v1/mcp (HTTP) - ! Needs authentication")
    listing = "\n".join(ln for ln in listing.splitlines() if not ln.startswith("ai-dlc:"))
    doc(home, proj, fake=Fake({("claude", "mcp", "list"): (0, listing)}))
    c = checks(capsys)
    assert c["mcp:ai-dlc"]["status"] == "fix" and c["mcp:ai-dlc"]["fix"].startswith("claude mcp add --scope project")
    assert c["mcp:github"]["status"] == "fix" and "claude mcp remove github" in c["mcp:github"]["fix"]
    assert c["mcp:atlassian"]["status"] == "fix" and "/mcp" in c["mcp:atlassian"]["fix"]


def test_mcp_failed_names_the_unset_variable_never_its_value(laptop, capsys):
    home, proj = laptop
    listing = mcp_list_all().replace("api.githubcopilot.com/mcp/ (HTTP) - ✓ Connected",
                                     "api.githubcopilot.com/mcp/ (HTTP) - × Failed to connect — HTTP 401")
    doc(home, proj, fake=Fake({("claude", "mcp", "list"): (0, listing)}))
    c = checks(capsys)["mcp:github"]
    assert c["status"] == "fix" and "GITHUB_MCP_AUTHORIZATION" in c["fix"]
    doc(home, proj, env={"GITHUB_MCP_AUTHORIZATION": SECRET, "ATLASSIAN_MCP_AUTHORIZATION": SECRET})
    out = capsys.readouterr().out
    assert SECRET not in out and "GITHUB_MCP_AUTHORIZATION set" in out


def test_live_tools_list_per_server(laptop, capsys, mcp_server, monkeypatch):
    home, proj = laptop
    lock = dict(LOCK, binding=dict(LOCK["binding"], mcp=[dict(m, endpoint=mcp_server) if m["name"] == "github" else m
                                                         for m in LOCK["binding"]["mcp"]]))
    monkeypatch.setattr(doctor.il, "_lock_at", lambda root: lock)
    fake = Fake({("claude", "mcp", "list"): (0, mcp_list_all(lock))})
    doc(home, proj, "--live", "--skip", "channel", fake=fake, env={"GITHUB_MCP_AUTHORIZATION": SECRET})
    out = capsys.readouterr().out
    assert SECRET not in out
    c = {x["id"]: x for x in json.loads(out)["checks"]}
    assert c["mcp:github"]["status"] == "ok" and "2 tools" in c["mcp:github"]["summary"]
    assert c["mcp:atlassian"]["status"] == "skip" and "ATLASSIAN_MCP_AUTHORIZATION is unset" in \
        c["mcp:atlassian"]["summary"]


def test_live_sends_no_credential_to_a_plain_http_server(laptop, capsys, monkeypatch):
    home, proj = laptop
    endpoint = "http://mcp.example.invalid/mcp"
    lock = dict(LOCK, binding=dict(LOCK["binding"], mcp=[dict(m, endpoint=endpoint) if m["name"] == "github" else m
                                                         for m in LOCK["binding"]["mcp"]]))
    monkeypatch.setattr(doctor.il, "_lock_at", lambda root: lock)

    def refuse(*a, **k):
        raise AssertionError("a request was made")
    monkeypatch.setattr(doctor, "tools_list", refuse)
    fake = Fake({("claude", "mcp", "list"): (0, mcp_list_all(lock))})
    for env in ({"GITHUB_MCP_AUTHORIZATION": SECRET}, {}):  # unset here too: the fix comes first, not a skip
        doc(home, proj, "--live", "--skip", "channel", fake=fake, env=env)
        out = capsys.readouterr().out
        assert SECRET not in out
        c = {x["id"]: x for x in json.loads(out)["checks"]}["mcp:github"]
        assert c["status"] == "fix" and "github" in c["summary"] and \
            "endpoint is not https; doctor won't send the credential" in c["summary"]


def test_gh_signed_out_and_without_repo_scope(laptop, capsys):
    home, proj = laptop
    doc(home, proj, "--github-host", "github.corp.example",
        fake=Fake({("gh", "auth", "status"): (1, "You are not logged into any GitHub hosts.")}))
    c = checks(capsys)["gh"]
    assert c["status"] == "fix" and c["fix"] == "gh auth login --hostname github.corp.example --scopes repo"
    doc(home, proj, fake=Fake({("gh", "auth", "status"): (0, ("  ✓ Logged in to github.com account dev (keyring)\n"
                                                             "  - Token scopes: 'gist', 'read:org'\n"))}))
    c = checks(capsys)["gh"]
    assert c["status"] == "fix" and "gh auth refresh" in c["fix"]


def test_second_harness_in_the_other_scope(laptop, capsys):
    home, proj = laptop
    assert il.main([str(SUITE), "--scope", "user", "--home", str(home), "--channel", channel_of(SUITE),
                    "--allow-dirty", "--apply"]) == 0
    capsys.readouterr()
    doc(home, proj)
    c = checks(capsys)["one-harness"]
    assert c["status"] == "fix" and "suite-default" in c["summary"] and "--uninstall" in c["fix"]


def test_symlinked_settings_and_missing_import(laptop, capsys):
    home, proj = laptop
    s = proj / ".claude" / "settings.json"
    real = proj / "real-settings.json"
    real.write_bytes(s.read_bytes())
    s.unlink()
    s.symlink_to(real)
    md = proj / ".claude" / "CLAUDE.md"
    md.write_text("".join(ln for ln in md.read_text().splitlines(True) if "@team-harness" not in ln))
    doc(home, proj)
    c = checks(capsys)
    assert c["settings"]["status"] == "fix" and c["guide"]["status"] == "fix"


def test_hook_that_cannot_start(laptop, capsys):
    home, proj = laptop
    (proj / ".claude" / "hooks" / "guard_work.py").write_text("import sys\nsys.exit(3)\n")
    doc(home, proj)
    c = checks(capsys)
    assert c["hooks"]["status"] == "fix" and "OFF" in c["hooks"]["summary"]
    assert c["install"]["status"] == "fix" and "edited" in c["install"]["summary"]


def test_allowlist_from_ai_dlc_toml_and_flags(laptop, capsys):
    home, proj = laptop
    (proj / "ai-dlc.toml").write_text('[checks.commands]\ntest = "uv run pytest -q"\nlint = "ruff check . && '
                                      'ruff format --check ."\n')
    doc(home, proj, "--test-cmd", "make check")
    c = checks(capsys)["allowlist"]
    assert c["status"] == "fix"
    for rule in ('"Bash(uv run pytest -q:*)"', '"Bash(ruff check .:*)"', '"Bash(make check:*)"'):
        assert rule in c["fix"]
    s = proj / ".claude" / "settings.local.json"
    data = json.loads(s.read_text()) if s.exists() else {}
    data.setdefault("permissions", {})["allow"] = ["Bash(uv run:*)", "Bash(ruff *)", "Bash(make check)"]
    s.write_text(json.dumps(data))
    doc(home, proj, "--test-cmd", "make check")
    assert checks(capsys)["allowlist"]["status"] == "ok"
    doc(home, proj, "--test-cmd", "kubectl apply -f x.yaml")
    c = checks(capsys)["allowlist"]
    assert c["status"] == "fix" and "deny rule" in c["summary"]


@pytest.mark.parametrize("rule,cmd,ok", [
    ("Bash", "anything at all", True),
    ("Bash(*)", "anything", True),
    ("Bash(npm test:*)", "npm test", True),
    ("Bash(npm test:*)", "npm test -- --watch", True),
    ("Bash(npm test:*)", "npm testing", False),
    ("Bash(npm run *)", "npm run lint", True),
    ("Bash(pytest -q)", "pytest -q", True),
    ("Bash(pytest -q)", "pytest -q tests", False),
    ("Read(**)", "pytest", False),
    ("PowerShell(pytest:*)", "pytest", False),
    ("Bash(ruff *)", "ruff", True),
    ("Bash(ruff *)", "ruffle", False),
    ("Bash(ls ?)", "ls a", False),  # `?` and `[` are literal to Claude Code; only `*` is a wildcard
    ("Bash(ls [ab])", "ls a", False),
    ("Bash(make * test)", "make -j4 test", True),
])
def test_rule_matches(rule, cmd, ok):
    assert doctor.rule_matches(rule, cmd) is ok


@pytest.mark.parametrize("cmd,parts", [
    ("ruff check . && ruff format --check .", ["ruff check .", "ruff format --check ."]),
    ("grep 'a|b' x | wc -l", ["grep a|b x", "wc -l"]),
    ("make lint; make test & wait", ["make lint", "make test", "wait"]),
    ("pytest -q\nmypy src", ["pytest -q", "mypy src"]),
    ("echo 'unbalanced", ["echo 'unbalanced"]),
])
def test_command_parts(cmd, parts):
    assert doctor.command_parts(cmd.replace("\\n", "\n")) == parts


def test_windows_without_git_bash_uses_powershell_rules(monkeypatch, tmp_path):
    monkeypatch.setattr(doctor, "WINDOWS", True)
    assert doctor.shell_tool({"CLAUDE_CODE_GIT_BASH_PATH": str(tmp_path / "none.exe")}) == "PowerShell"
    bash = tmp_path / "bash.exe"
    bash.write_text("")
    assert doctor.shell_tool({"CLAUDE_CODE_GIT_BASH_PATH": str(bash)}) == "Bash"
    assert doctor.rule_matches("PowerShell(pytest:*)", "pytest -q", "PowerShell")
    assert not doctor.rule_matches("Bash(pytest:*)", "pytest -q", "PowerShell")


def test_windows_fix_strings_use_py_launcher(monkeypatch, laptop, capsys):
    monkeypatch.setattr(doctor, "WINDOWS", True)
    home, proj = laptop
    c = doctor.Ctx(harness=WORK, lock=LOCK, scope="project", base=proj / ".claude", home=home, target=proj,
                   manifest=None, run=Fake(), env={})
    cmd = c.install_cmd()
    assert cmd.startswith("py -3 ") and str(ROOT / "scripts" / "install_local.py") in cmd
    assert "--uninstall" in c.install_cmd("suite-default", "user", "--uninstall")
    assert "--target" not in c.install_cmd("suite-default", "user", "--uninstall")


def test_ask_rules_and_managed_settings(laptop, capsys, tmp_path):
    home, proj = laptop
    s = proj / ".claude" / "settings.local.json"
    data = json.loads(s.read_text()) if s.exists() else {}
    data.setdefault("permissions", {})["allow"] = ["Bash(pytest:*)", "Bash(ruff:*)"]
    data["permissions"]["ask"] = ["Bash(ruff:*)"]
    s.write_text(json.dumps(data))
    doc(home, proj, "--test-cmd", "pytest -q", "--test-cmd", "ruff check .")
    c = checks(capsys)["allowlist"]
    assert c["status"] == "fix" and "ask rule" in c["summary"] and "ruff check ." in c["summary"]
    data["permissions"]["ask"] = []
    s.write_text(json.dumps(data))
    managed = tmp_path / "managed-settings.json"
    managed.write_text(json.dumps({"allowManagedPermissionRulesOnly": True,
                                   "permissions": {"allow": ["Bash(ruff:*)"]}}))
    doc(home, proj, "--test-cmd", "pytest -q", "--test-cmd", "ruff check .", "--managed-settings", str(managed))
    c = checks(capsys)["allowlist"]
    assert c["status"] == "fix" and "pytest -q" in c["summary"] and "ask your admin" in c["fix"]
    managed.write_text(json.dumps({"permissions": {"deny": ["Bash(pytest:*)"]}}))
    doc(home, proj, "--test-cmd", "pytest -q", "--managed-settings", str(managed))
    c = checks(capsys)["allowlist"]
    assert c["status"] == "fix" and "deny rule" in c["summary"] and str(managed) in c["fix"]


def test_managed_settings_can_turn_bypass_off(laptop, capsys, tmp_path):
    home, proj = laptop
    s = proj / ".claude" / "settings.local.json"
    data = json.loads(s.read_text()) if s.exists() else {}
    data.setdefault("permissions", {})["defaultMode"] = "bypassPermissions"
    s.write_text(json.dumps(data))
    doc(home, proj, "--test-cmd", "pytest -q")
    assert checks(capsys)["allowlist"]["status"] == "ok"
    managed = tmp_path / "managed-settings.json"
    managed.write_text(json.dumps({"permissions": {"disableBypassPermissionsMode": "disable"}}))
    doc(home, proj, "--test-cmd", "pytest -q", "--managed-settings", str(managed))
    assert checks(capsys)["allowlist"]["status"] == "fix"


def test_ai_dlc_toml_is_read_without_tomllib(laptop, capsys, monkeypatch):
    monkeypatch.setitem(sys.modules, "tomllib", None)  # Python 3.10
    home, proj = laptop
    (proj / "ai-dlc.toml").write_text('[project]\nname = "x"\n[checks.commands]\ntest = "uv run pytest -q"  # tests\n')
    doc(home, proj)
    c = checks(capsys)["allowlist"]
    assert c["status"] == "fix" and "uv run pytest -q" in c["summary"]


def test_capture_not_ready(laptop, capsys):
    home, proj = laptop
    (home / ".claude" / "projects").rmdir()
    fake = Fake()
    del fake.answers[("hangar", "trace", "import")]
    doc(home, proj, fake=fake)
    c = checks(capsys)["capture"]
    assert c["status"] == "fix" and "hangar trace import" in c["summary"] and "transcripts" in c["summary"]
    doc(home, proj, "--skip", "capture", fake=fake)
    assert checks(capsys)["capture"]["status"] == "skip"


def test_doctor_writes_nothing(laptop, capsys):
    home, proj = laptop
    before = {p: p.read_bytes() for d in (home, proj) for p in d.rglob("*") if p.is_file()}
    doc(home, proj, "--live")
    after = {p: p.read_bytes() for d in (home, proj) for p in d.rglob("*") if p.is_file()}
    assert before == after


def test_mcp_list_runs_in_the_project(laptop, capsys):
    # project-scope servers live in <project>/.mcp.json, which `claude mcp list` reads only from inside the project
    home, proj = laptop
    _, fake = doc(home, proj)
    i = fake.calls.index(["claude", "mcp", "list"])
    assert fake.cwds[i] == proj.resolve()


@pytest.mark.parametrize("line, words", [
    ("github: https://api.githubcopilot.com/mcp/ (HTTP) - ✗ Disconnected", "doesn't answer"),
    ("github: https://api.githubcopilot.com/mcp/ (SSE) - ✓ Connected", "over sse"),
    ("github: https://api.githubcopilot.com/mcp-other (HTTP) - ✓ Connected", "points at"),
    ("github: https://api.githubcopilot.com/mcp/?token=abc (HTTP) - ✓ Connected", "points at"),
])
def test_mcp_lines_that_are_not_ok(laptop, capsys, line, words):
    home, proj = laptop
    listing = "\n".join(ln if not ln.startswith("github:") else line for ln in mcp_list_all().splitlines())
    doc(home, proj, fake=Fake({("claude", "mcp", "list"): (0, listing)}))
    c = checks(capsys)["mcp:github"]
    assert c["status"] == "fix" and words in c["summary"] and "abc" not in c["summary"]


def test_mcp_trailing_slash_is_the_same_endpoint(laptop, capsys):
    home, proj = laptop
    listing = mcp_list_all().replace("https://api.githubcopilot.com/mcp/", "https://api.githubcopilot.com/mcp")
    doc(home, proj, fake=Fake({("claude", "mcp", "list"): (0, listing)}))
    assert checks(capsys)["mcp:github"]["status"] == "ok"


def test_gh_only_the_active_account_counts(laptop, capsys):
    home, proj = laptop
    status = ("github.com\n  ✓ Logged in to github.com account old (keyring)\n  - Active account: false\n"
              "  - Token scopes: 'repo'\n\n  ✓ Logged in to github.com account dev (keyring)\n"
              "  - Active account: true\n  - Token scopes: 'read:org'\n")
    doc(home, proj, fake=Fake({("gh", "auth", "status"): (0, status)}))
    c = checks(capsys)["gh"]
    assert c["status"] == "fix" and "as dev" in c["summary"]
    doc(home, proj, fake=Fake({("gh", "auth", "status"): (0, "  ✓ Logged in to github.com account dev (keyring)\n")}))
    c = checks(capsys)["gh"]
    assert c["status"] == "skip" and "lists no scopes" in c["summary"]


def test_real_org_with_leftover_placeholder_values(laptop, capsys, monkeypatch):
    # a company org that replaced org-process but kept the example's params still leaves COMPANY-SITE in the skills
    monkeypatch.setattr(doctor, "_org_of", lambda c: ("orgs/acme", {"placeholder": False}))
    home, proj = laptop
    doc(home, proj)
    c = checks(capsys)["org"]
    assert c["status"] == "fix" and "COMPANY-SITE" in c["summary"] and "rebuild with your org" in c["fix"]


def test_v2_example_placeholders_are_known():
    # KAN-373: the v2 example org adds a GitHub org and three approval projects, all placeholders
    for value in ("COMPANY-ORG", "ESSPROJ", "ARCHPROJ", "CHGPROJ"):
        assert value in doctor.ORG_PLACEHOLDERS
        assert value in (ROOT / "orgs/example-co/org.yaml").read_text(encoding="utf-8")


def test_org_fix_never_points_at_the_checkout_channel(laptop, capsys):
    home, proj = laptop
    doc(home, proj)
    fix = checks(capsys)["org"]["fix"]
    assert "--channel checkout" not in fix and "--channel candidate" in fix


def test_user_scope_install(tmp_path, capsys):
    home, proj = tmp_path / "home", tmp_path / "proj"
    (home / ".claude" / "projects").mkdir(parents=True)
    proj.mkdir()
    assert il.main([str(WORK), "--scope", "user", "--home", str(home), "--channel", channel_of(WORK),
                    "--allow-dirty", "--apply"]) == 0
    capsys.readouterr()
    doc(home, proj)
    out = json.loads(capsys.readouterr().out)
    c = {x["id"]: x for x in out["checks"]}
    assert out["scope"] == "user" and c["install"]["status"] == "ok" and c["hooks"]["status"] == "ok"
    assert c["one-harness"]["status"] == "ok"


def test_a_check_that_crashes_is_reported_not_raised(laptop, capsys, monkeypatch):
    def boom(c):
        raise KeyError("surprise")
    monkeypatch.setattr(doctor, "CHECKS", [("gh", boom), *[x for x in doctor.CHECKS if x[0] != "gh"]])
    home, proj = laptop
    doc(home, proj)
    c = checks(capsys)["gh"]
    assert c["status"] == "fix" and "KeyError" in c["summary"]


def test_bad_harness_is_exit_2(tmp_path, capsys):
    assert doctor.main([str(tmp_path), "--home", str(tmp_path)], run=Fake(), env={}) == 2


def applied_overlay(proj, tmp_path, monkeypatch, keep=(), built=lambda text: text) -> dict:
    """Render work-default with a fixture company org (placeholder: false) as sync_shared.py does and put its skills
    in the install, as installing a company fork's build would; the repo's targets.yaml is pointed at it too. `keep`
    leaves those placeholder values in the build (a partial overlay), and `built` edits the org.yaml it is built from;
    the org the doctor reads has every value filled."""
    import shutil

    import sync_shared
    root = tmp_path / "fork"
    for d in ("shared", "orgs"):
        shutil.copytree(ROOT / d, root / d)
    for h in ("suite-default", "work-default"):
        shutil.copytree(ROOT / "harnesses" / h, root / "harnesses" / h, ignore=shutil.ignore_patterns("releases"))
    shutil.copytree(root / "orgs/example-co", root / "orgs/acme")
    def fill(text, keep):
        for p in doctor.ORG_PLACEHOLDERS:
            if p not in keep:
                text = text.replace(p, {"COMPANY-SITE": "acme", "COMPANY-ORG": "acme"}.get(p, "ACME" + p[:3]))
        return text.replace("name: example-co", "name: acme").replace("placeholder: true", "placeholder: false")
    example = (root / "orgs/acme/org.yaml").read_text(encoding="utf-8")
    text = fill(example, ())
    (root / "orgs/acme/org.yaml").write_text(built(fill(example, keep)), encoding="utf-8")
    targets = root / "shared/work-system/targets.yaml"
    targets.write_text(targets.read_text(encoding="utf-8").replace("orgs/example-co", "orgs/acme"), encoding="utf-8")
    stale, problems = sync_shared.plan(root)
    assert not problems, problems
    base = proj / ".claude"
    manifest = json.loads((base / il.MANIFEST).read_text(encoding="utf-8"))
    for _, dst, files in stale:
        if dst.parent.name != "skills" or dst.parent.parent.name != "work-default" or files is None:
            continue
        for rel, data in files.items():
            key = f"skills/{dst.name}/{rel}"
            if key in manifest["files"]:
                (base / key).write_bytes(data)
                manifest["files"][key] = il.sha(data)
    (base / il.MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    org = yaml.safe_load(text)
    monkeypatch.setattr(doctor, "_org_of", lambda c: ("orgs/acme", org))
    return org


def test_applied_overlay_passes_though_the_skills_name_the_placeholders(laptop, capsys, tmp_path, monkeypatch):
    # KAN-602: the skills' own line on a missing overlay names COMPANY-SITE and COMPANY-SPACE on purpose
    home, proj = laptop
    applied_overlay(proj, tmp_path, monkeypatch)
    assert "COMPANY-SITE or COMPANY-SPACE" in (proj / ".claude/skills/work-docs/SKILL.md").read_text(encoding="utf-8")
    rc, _ = doc(home, proj, "--skip", "checkout")  # the checkout is dirty while the generated files are built
    c = checks(capsys)
    assert c["org"]["status"] == "ok" and "acme" in c["org"]["summary"], c["org"]
    assert [k for k, v in c.items() if v["status"] == "fix"] == [] and rc == 0


def test_real_org_but_the_install_is_the_placeholder_build(laptop, capsys, tmp_path, monkeypatch):
    home, proj = laptop
    org = yaml.safe_load((ROOT / "orgs/example-co/org.yaml").read_text(encoding="utf-8"))
    org = yaml.safe_load(yaml.safe_dump(org).replace("COMPANY", "ACME").replace("PROJ", "X"))
    org.update(name="acme", placeholder=False)
    monkeypatch.setattr(doctor, "_org_of", lambda c: ("orgs/acme", org))
    doc(home, proj)
    c = checks(capsys)["org"]
    assert c["status"] == "fix" and "built with the placeholder org" in c["summary"]
    assert "rebuild with your org" in c["fix"]


def test_install_built_with_another_org(laptop, capsys, tmp_path, monkeypatch):
    home, proj = laptop
    org = applied_overlay(proj, tmp_path, monkeypatch)
    monkeypatch.setattr(doctor, "_org_of", lambda c: ("orgs/other", {**org, "name": "other"}))
    doc(home, proj)
    c = checks(capsys)["org"]
    assert c["status"] == "fix" and "built with orgs/acme" in c["summary"] and "orgs/other" in c["summary"]


def test_ai_dlc_marked_not_used_is_skipped_and_exits_0(laptop, capsys, tmp_path, monkeypatch):
    home, proj = laptop
    applied_overlay(proj, tmp_path, monkeypatch)
    listed = "".join(ln + "\n" for ln in mcp_list_all().splitlines() if not ln.startswith("ai-dlc:"))
    fake = Fake({("claude", "mcp", "list"): (0, listed)})
    rc, _ = doc(home, proj, fake=fake)
    assert rc == 1 and checks(capsys)["mcp:ai-dlc"]["status"] == "fix"
    rc, _ = doc(home, proj, "--skip", "mcp:ai-dlc", "--skip", "checkout", fake=fake)
    c = checks(capsys)
    assert c["mcp:ai-dlc"]["status"] == "skip" and "marked not used" in c["mcp:ai-dlc"]["summary"]
    assert c["mcp:atlassian"]["status"] == "ok" and rc == 0
    rc = doctor.main([str(WORK), "--home", str(home), "--target", str(proj), "--skip", "mcp:ai-dlc", "--skip",
                      "checkout"], run=fake, env={})
    out = capsys.readouterr().out
    assert rc == 0 and "skip  mcp:ai-dlc" in out and "to run it: drop --skip mcp:ai-dlc" in out


def test_skip_a_server_the_lock_does_not_bind_warns(laptop, capsys):
    home, proj = laptop
    rc, _ = doc(home, proj, "--skip", "mcp:nope")
    err = capsys.readouterr().err
    assert rc == 1 and "warning: --skip mcp:nope" in err and "mcp:ai-dlc" in err  # only the org is left to fix
    rc, _ = doc(home, proj, "--skip", "nope")
    assert rc == 2 and "error: --skip nope" in capsys.readouterr().err


def test_install_from_a_partial_overlay_since_fixed(laptop, capsys, tmp_path, monkeypatch):
    # KAN-602 review (a): built while org.yaml still held WORKPROJ and SECPROJ; org.yaml was filled in afterwards
    home, proj = laptop
    applied_overlay(proj, tmp_path, monkeypatch, keep=("WORKPROJ", "SECPROJ"))
    doc(home, proj)
    c = checks(capsys)["org"]
    assert c["status"] == "fix" and "SECPROJ, WORKPROJ" in c["summary"] and "partial overlay" in c["summary"]
    assert "rebuild with your org" in c["fix"]


def test_partial_overlay_install_when_targets_names_no_org(laptop, capsys, tmp_path, monkeypatch):
    # (b): targets.yaml names no org, so only the install can say
    home, proj = laptop
    applied_overlay(proj, tmp_path, monkeypatch, keep=("WORKPROJ", "SECPROJ"))
    monkeypatch.setattr(doctor, "_org_of", lambda c: (None, None))
    doc(home, proj)
    c = checks(capsys)["org"]
    assert c["status"] == "fix" and "WORKPROJ" in c["summary"] and "orgs/acme/org.yaml" in c["fix"]


def test_org_named_but_its_org_yaml_is_missing(laptop, capsys, tmp_path, monkeypatch):
    # (c)
    home, proj = laptop
    applied_overlay(proj, tmp_path, monkeypatch)
    monkeypatch.setattr(doctor, "_org_of", lambda c: ("orgs/acme", None))
    doc(home, proj)
    c = checks(capsys)["org"]
    assert c["status"] == "fix" and "orgs/acme/org.yaml is missing" in c["summary"]


@pytest.mark.parametrize("keep,built,left", [
    (("COMPANY-SPACE",), lambda t: t, "COMPANY-SPACE"),  # kb_space renders in work-docs and others, not release-approvals
    ((), lambda t: t.replace('tracker: "the ACMEWOR project', 'tracker: "the WORKPROJ project'), "WORKPROJ"),
])
def test_install_with_one_param_left_a_placeholder_since_fixed(laptop, capsys, tmp_path, monkeypatch, keep, built,
                                                               left):
    # KAN-602 re-check: the wall names COMPANY-SITE and COMPANY-SPACE on purpose; only a rendered value counts
    home, proj = laptop
    applied_overlay(proj, tmp_path, monkeypatch, keep=keep, built=built)
    rendered = (proj / ".claude/skills/release-approvals/SKILL.md").read_text(encoding="utf-8")
    assert left not in rendered[rendered.index("The gates below"):]
    doc(home, proj)
    c = checks(capsys)["org"]
    assert c["status"] == "fix" and f"({left})" in c["summary"], c
