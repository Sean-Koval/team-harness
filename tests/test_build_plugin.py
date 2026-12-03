"""scripts/build_plugin.py: the work harness as a Claude Code plugin marketplace (KAN-642).

One install per machine and updates through Claude Code's plugin updater. These hold what the plugin must keep from
the harness: every skill, subagent and hook; hooks that run from the plugin's own directory and still block; the
Windows commands install_local.py writes; the MCP servers without a credential; and a version that moves only when
the files do.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_plugin as bp  # noqa: E402
import install_local as il  # noqa: E402

HARNESS = ROOT / "harnesses/work-default"


@pytest.fixture(scope="module")
def out(tmp_path_factory):
    d = tmp_path_factory.mktemp("mkt")
    bp.build(HARNESS, d, "work-harness", "team-harness", "the team", "https://git.example.com/acme/plugins.git")
    return d


def manifest(p: Path) -> dict:
    return json.loads((p / ".claude-plugin/plugin.json").read_text())


def test_the_marketplace_lists_a_plugin_per_os(out):
    m = json.loads((out / ".claude-plugin/marketplace.json").read_text())
    assert m["name"] == "team-harness"
    assert [(p["name"], p["source"]) for p in m["plugins"]] == [
        ("work-harness", "./plugins/work-harness"), ("work-harness-windows", "./plugins/work-harness-windows")]
    assert "https://git.example.com/acme/plugins.git" in (out / "README.md").read_text()


@pytest.mark.parametrize("name", ["work-harness", "work-harness-windows"])
def test_each_plugin_carries_the_whole_harness(out, name):
    p = out / "plugins" / name
    assert sorted(d.name for d in (p / "skills").iterdir()) == sorted(d.name for d in (HARNESS / "skills").iterdir())
    agents = HARNESS / "native/claude-code/agents"
    assert sorted(f.name for f in (p / "agents").iterdir()) == sorted(f.name for f in agents.iterdir())
    assert (p / "hooks/guide.md").read_text() == (HARNESS / "CLAUDE.md").read_text()
    text = (p / "hooks/hooks.json").read_text()
    assert "$HOME" not in text and "${CLAUDE_PLUGIN_ROOT}/hooks/guard_work_system.py" in text
    assert manifest(p)["hooks"] == "./hooks/hooks.json"


def test_mcp_servers_carry_no_credential(out):
    servers = json.loads((out / "plugins/work-harness/.mcp.json").read_text())["mcpServers"]
    assert set(servers) == {"atlassian", "github"}
    assert all(set(s) == {"type", "url"} and s["type"] == "http" for s in servers.values())


def test_the_deny_rules_go_to_the_work_repository(out):
    deny = json.loads((out / "settings.json").read_text())["permissions"]["deny"]
    assert "Bash(gh pr merge:*)" in deny


def run_hooks(p: Path, event: str, stdin: str) -> list[int]:
    env = dict(os.environ, CLAUDE_PLUGIN_ROOT=str(p), CLAUDE_PROJECT_DIR=str(p))
    codes = []
    for g in json.loads((p / "hooks/hooks.json").read_text())["hooks"][event]:
        for hk in g["hooks"]:
            cmd = hk["command"].replace("${CLAUDE_PLUGIN_ROOT}", str(p))
            codes.append(subprocess.run(["sh", "-c", cmd], input=stdin, capture_output=True, text=True,
                                        env=env, timeout=30).returncode)
    return codes


@pytest.mark.skipif(os.name == "nt", reason="the POSIX plugin's hooks run under sh")
def test_the_posix_hooks_run_from_the_plugin_and_still_block(out):
    p = out / "plugins/work-harness"
    call = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(p)}
    assert run_hooks(p, "PreToolUse", json.dumps({**call, "tool_input": {"command": "git status"}})) == [0, 0]
    assert 2 in run_hooks(p, "PreToolUse", json.dumps({**call, "tool_input": {"command": "git push --force"}}))
    assert run_hooks(p, "PreToolUse", "not json") == [2, 2]       # a call a guard can't read is blocked
    start = subprocess.run(["sh", "-c", json.loads((p / "hooks/hooks.json").read_text())["hooks"]["SessionStart"][0]
                            ["hooks"][0]["command"].replace("${CLAUDE_PLUGIN_ROOT}", str(p))],
                           capture_output=True, text=True)
    assert start.returncode == 0 and start.stdout.startswith("# Work default harness")


def test_the_windows_hooks_are_written_as_install_local_writes_them(out):
    hooks = json.loads((out / "plugins/work-harness-windows/hooks/hooks.json").read_text())["hooks"]
    for event, groups in hooks.items():
        for g in groups:
            for hk in g["hooks"]:
                cmd = hk["command"]
                if cmd.startswith("echo "):
                    continue
                assert cmd.startswith('py -3 "${CLAUDE_PLUGIN_ROOT}/hooks/') and "python3" not in cmd
                if event == "PreToolUse":
                    assert cmd.endswith(il.GUARD_EXIT) and hk["shell"] == "powershell" and hk["onFailure"] == "block"
                else:
                    assert cmd.endswith(il.EXIT_AS_PY) and "shell" not in hk


def test_the_version_moves_only_with_the_files(tmp_path):
    h = tmp_path / "h"
    shutil.copytree(HARNESS, h)
    (tmp_path / "out/.git").mkdir(parents=True)                  # the marketplace repository's own history stays
    first = manifest(bp.build(h, tmp_path / "out", "w", "m", "o")[0])["version"]
    assert manifest(bp.build(h, tmp_path / "out", "w", "m", "o")[0])["version"] == first
    with (h / "skills/work-start/SKILL.md").open("a") as f:
        f.write("\nOne more step.\n")
    second = manifest(bp.build(h, tmp_path / "out", "w", "m", "o")[0])["version"]
    assert second != first and second.split(".")[0] == first.split(".")[0]
    assert (tmp_path / "out/.git").is_dir()


@pytest.mark.skipif(shutil.which("claude") is None, reason="needs the Claude Code CLI")
def test_claude_code_validates_the_marketplace(out):
    for target in (out, out / "plugins/work-harness", out / "plugins/work-harness-windows"):
        r = subprocess.run(["claude", "plugin", "validate", str(target)], capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stdout + r.stderr
