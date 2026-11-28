"""install_local.py writes the allow rules the doctor computes, and --gitignore keeps a project install out of git
(KAN-603)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import doctor  # noqa: E402
import install_local as il  # noqa: E402
from test_doctor import checks, doc  # noqa: E402
from test_install_local import WORK, project, snapshot  # noqa: E402

TOML = '[checks.commands]\ntest = "uv run pytest -q"\nlint = "ruff check . && ruff format --check ."\n'
RULES = ["Bash(make check:*)", "Bash(uv run pytest -q:*)", "Bash(ruff check .:*)", "Bash(ruff format --check .:*)"]


@pytest.fixture
def repo(tmp_path):
    """A project with an ai-dlc.toml, a scratch home and no managed settings."""
    home, proj = tmp_path / "home", tmp_path / "proj"
    (home / ".claude").mkdir(parents=True)
    proj.mkdir()
    (proj / "ai-dlc.toml").write_text(TOML)
    return home, proj, tmp_path / "managed-settings.json"


def install(home, proj, managed, *args) -> int:
    return project(WORK, proj, "--home", home, "--managed-settings", managed, *args)


def allowed(proj) -> list[str]:
    f = proj / ".claude" / il.SETTINGS_LOCAL
    return (json.loads(f.read_text()).get("permissions") or {}).get("allow") or [] if f.exists() else []


def git(proj, *args) -> str:
    return subprocess.run(["git", "-C", str(proj), "-c", "user.email=t@example.invalid", "-c", "user.name=t", *args],
                          capture_output=True, text=True, check=True).stdout


def test_install_writes_the_rules_the_doctor_computes(repo, capsys):
    home, proj, managed = repo
    local = proj / ".claude" / il.SETTINGS_LOCAL
    local.parent.mkdir()
    local.write_text(json.dumps({"permissions": {"allow": ["Bash(git status:*)"]}}, indent=4))
    before = local.read_bytes()
    want = doctor.allowlist(proj, home, managed, ["make check"], {}).rules()
    assert sorted(want) == sorted(RULES)
    assert install(home, proj, managed, "--test-cmd", "make check", "--apply") == 0
    out = capsys.readouterr().out
    assert "permissions.allow Bash(make check:*)" in out
    assert "commit: .claude/CLAUDE.md, .claude/agents/, .claude/hooks/, .claude/settings.json, .claude/skills/, " \
           ".claude/team-harness/, once" in out
    assert "ignore: .claude/*.local.json" in out and ".claude/team-harness.json" in out.split("ignore:")[1]
    assert "pass --gitignore to ignore .claude/team-harness.json too" in out
    assert sorted(allowed(proj)) == sorted(["Bash(git status:*)", *RULES])  # merged with the person's own
    assert "allow" not in (json.loads((proj / ".claude" / il.SETTINGS).read_text()).get("permissions") or {})
    doc(home, proj, "--managed-settings", str(managed), "--test-cmd", "make check")  # the doctor's own check: ok
    assert checks(capsys)["allowlist"]["status"] == "ok"
    # idempotent, and --test-cmd is remembered for the next upgrade
    snap = snapshot(proj)
    assert install(home, proj, managed, "--apply") == 0
    assert "up to date" in capsys.readouterr().out and snapshot(proj) == snap
    assert install(home, proj, managed, "--check") == 0
    # uninstall puts the person's file back byte for byte
    assert install(home, proj, managed, "--uninstall") == 0
    assert local.read_bytes() == before


def test_a_rule_already_there_stays_and_a_removed_command_loses_its_rule(repo):
    home, proj, managed = repo
    (proj / ".claude").mkdir()
    (proj / ".claude" / il.SETTINGS_LOCAL).write_text(json.dumps({"permissions": {"allow": ["Bash(uv run:*)"]}}))
    assert install(home, proj, managed, "--apply") == 0
    assert sorted(allowed(proj)) == sorted(["Bash(uv run:*)", "Bash(ruff check .:*)", "Bash(ruff format --check .:*)"])
    (proj / "ai-dlc.toml").write_text('[checks.commands]\ntest = "uv run pytest -q"\n')
    assert install(home, proj, managed, "--apply") == 0
    assert allowed(proj) == ["Bash(uv run:*)"]


def test_deny_ask_wildcard_and_managed_policy_get_no_rule(repo, capsys):
    home, proj, managed = repo
    (proj / "ai-dlc.toml").unlink()
    assert install(home, proj, managed, "--test-cmd", "kubectl apply -f x.yaml", "--test-cmd", "pytest tests/*.py",
                   "--apply") == 0
    out = capsys.readouterr().out
    assert allowed(proj) == []
    assert "no allow rule for `kubectl apply -f x.yaml`: a deny rule blocks it" in out
    assert "no allow rule for `pytest tests/*.py`: no rule can name it as written" in out
    (home / ".claude" / il.SETTINGS).write_text(json.dumps({"permissions": {"ask": ["Bash(make:*)"]}}))
    assert install(home, proj, managed, "--test-cmd", "make check", "--apply") == 0
    assert allowed(proj) == [] and "an ask rule names it" in capsys.readouterr().out
    managed.write_text(json.dumps({"allowManagedPermissionRulesOnly": True}))
    assert install(home, proj, managed, "--test-cmd", "pytest -q", "--apply") == 0
    assert allowed(proj) == [] and "managed settings allow only their own rules" in capsys.readouterr().out


def test_gitignore_keeps_the_install_out_of_git(repo, capsys):
    home, proj, managed = repo
    git(proj, "init", "-q")
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "init")
    exclude = proj / ".git" / "info" / "exclude"
    before = exclude.read_bytes() if exclude.exists() else None
    assert install(home, proj, managed, "--apply") == 0  # without it, the install shows up for `git add -A`
    assert git(proj, "status", "--porcelain")
    assert install(home, proj, managed, "--uninstall") == 0
    assert install(home, proj, managed, "--gitignore", "--apply") == 0
    assert "team-harness block" in capsys.readouterr().out
    assert git(proj, "status", "--porcelain", "--untracked-files=all") == ""  # no tracked file changed either
    assert not (proj / ".gitignore").exists()
    once = exclude.read_bytes()
    assert install(home, proj, managed, "--gitignore", "--apply") == 0
    assert install(home, proj, managed, "--apply") == 0  # remembered by the manifest
    assert exclude.read_bytes() == once and once.count(il.EXCLUDE_BEGIN.encode()) == 1
    assert install(home, proj, managed, "--check") == 0
    exclude.write_bytes(before or b"")
    assert install(home, proj, managed, "--check") == 1
    assert "--gitignore block is gone" in capsys.readouterr().out
    assert install(home, proj, managed, "--apply") == 0
    assert install(home, proj, managed, "--uninstall") == 0
    assert exclude.read_bytes() == (before or b"")
    assert git(proj, "status", "--porcelain") == ""


def test_project_options_are_refused_in_user_scope(tmp_path, capsys):
    rc = il.main([str(WORK), "--scope", "user", "--home", str(tmp_path), "--channel", "checkout", "--allow-dirty",
                  "--gitignore"])
    assert rc == 2 and "--scope project" in capsys.readouterr().err


@pytest.mark.parametrize("cmd", ['pytest -k "not slow"', "a\\ b test", "C:\\tools\\x.exe test", "(cd sub && make)",
                                 "pytest $(cat x)", "pytest `cat x`"])
def test_a_command_no_rule_can_name_as_written_gets_none(repo, capsys, cmd):
    home, proj, managed = repo
    (proj / "ai-dlc.toml").unlink()
    assert install(home, proj, managed, "--test-cmd", cmd, "--apply") == 0
    assert allowed(proj) == [] and "no rule can name it as written" in capsys.readouterr().out
    doc(home, proj, "--managed-settings", str(managed), "--test-cmd", cmd)
    c = checks(capsys)["allowlist"]
    assert c["status"] == "fix" and "no rule can name" in c["fix"]


def test_a_hand_rule_counts_only_as_claude_code_reads_it(repo, capsys):
    home, proj, managed = repo
    (proj / "ai-dlc.toml").unlink()
    local = proj / ".claude" / il.SETTINGS_LOCAL
    local.parent.mkdir()
    for rule, status in (("Bash(pytest -k not slow:*)", "fix"), ("Bash(pytest:*)", "ok")):
        local.write_text(json.dumps({"permissions": {"allow": [rule]}}))
        doc(home, proj, "--managed-settings", str(managed), "--test-cmd", 'pytest -k "not slow"')
        assert checks(capsys)["allowlist"]["status"] == status


@pytest.mark.parametrize("cmd,rules", [("make lint; rm -rf ~", ["Bash(make lint:*)"]),
                                       ("make && git push origin main", ["Bash(make:*)"]),
                                       ("make dist | sh", ["Bash(make dist:*)"]),
                                       ("make clean && env rm -rf build", ["Bash(make clean:*)"]),
                                       ("find . -name '*.pyc' | xargs rm", []),
                                       ("make && git -C . push", ["Bash(make:*)"]),
                                       ("make && git --no-pager -c x=y push", ["Bash(make:*)"]),
                                       ("make && git log --grep push", ["Bash(make:*)", "Bash(git log --grep push:*)"]),
                                       ("curl -fsS x.invalid", ["Bash(curl -fsS x.invalid:*)"])])
def test_a_chained_risky_program_gets_no_standing_rule(repo, capsys, cmd, rules):
    home, proj, managed = repo
    (proj / "ai-dlc.toml").unlink()
    assert install(home, proj, managed, "--test-cmd", cmd, "--apply") == 0
    assert allowed(proj) == rules
    # a lone program, curl too, gets its own prefix; `git log --grep push` is not a push
    noted = any(op in cmd for op in (";", "&&", "|")) and "--grep" not in cmd
    assert ("it is chained" in capsys.readouterr().out) is noted


def test_a_tracked_settings_file_is_named_as_one_to_commit(repo, capsys):
    home, proj, managed = repo
    (proj / ".claude").mkdir()
    (proj / ".claude" / il.SETTINGS).write_text("{}\n")
    git(proj, "init", "-q")
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "init")
    assert install(home, proj, managed, "--gitignore") == 0
    out = capsys.readouterr().out
    assert "commit: nothing; --gitignore lists" in out and "both in .git/info/exclude" in out
    assert "note: .claude/settings.json is tracked" in out and "--gitignore can't hide it" in out


def test_a_broken_managed_file_still_skips_with_no_commands(repo, capsys):
    home, proj, managed = repo
    (proj / "ai-dlc.toml").unlink()
    managed.write_text("{not json")
    doc(home, proj, "--managed-settings", str(managed))
    assert checks(capsys)["allowlist"]["status"] == "skip"
