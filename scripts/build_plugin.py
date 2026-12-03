#!/usr/bin/env python3
"""Package a built work harness as a Claude Code plugin marketplace: one install per machine, updates through
Claude Code's own plugin updater.

    python3 scripts/build_plugin.py harnesses/work-default --out ~/src/team-plugins --url <its git URL> --commit
    git -C ~/src/team-plugins push                                       # the company's private marketplace repo
    claude plugin install work-harness --marketplace <its git URL>          # each Mac, once
    claude plugin install work-harness-windows --marketplace <its git URL>  # each Windows machine, once

A plugin carries the harness's skills, subagents, hooks and MCP servers. It can't carry permission rules or a
CLAUDE.md (Claude Code doesn't load a plugin's), so the guide becomes a SessionStart hook that prints it, and the
deny rules go in `settings.json` at the top of the output, for the work repository's committed `.claude/settings.json`
(deny rules there apply to everyone who clones it, at once).

Hook commands can't differ by OS inside one plugin, so there are two: `<name>` runs hooks with `python3`, and
`<name>-windows` with `py -3` under PowerShell, written exactly as install_local.py writes them for Windows (a
guard's `py` that never starts blocks the call rather than letting it through). Both share every other file.

The version is the lock's revision and a digest of the plugin's files, so a changed build is an update and an
unchanged one isn't. Needs only Python and PyYAML.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import install_local as il  # noqa: E402  (one source for the Windows hook command shape)

PY_HOOK = re.compile(il._PY_HOOK.pattern)
GUIDE_HOOK = "print_guide.py"
GUIDE_PY = '''"""SessionStart: print the harness guide (a plugin's own CLAUDE.md is not loaded)."""
import sys
from pathlib import Path

sys.stdout.write((Path(__file__).with_name("guide.md")).read_text(encoding="utf-8"))
'''


README = """# {marketplace}

Built by team-harness `scripts/build_plugin.py` ({name} {version}). Don't edit it here: change the private
team-harness copy and build again.

Install once per machine (Git, Python 3, Claude Code and a signed-in `gh auth setup-git` first):

```sh
claude plugin install {name} --marketplace {url}            # macOS
claude plugin install {name}-windows --marketplace {url}    # Windows
```

Then, in Claude Code, `/plugin` > Marketplaces > {marketplace} > Enable auto-update, and `/mcp` to sign in to
`atlassian` and `github` if they aren't signed in already. To update by hand:
`claude plugin marketplace update {marketplace}` then `claude plugin update {name}@{marketplace}`.

`settings.json` holds the deny rules a plugin can't carry: merge them into each work repository's committed
`.claude/settings.json`.
"""


def hook_command(cmd: str, windows: bool, guard: bool) -> tuple[str, dict]:
    """A harness hook command as a plugin runs it, and the extra fields its entry needs."""
    m = PY_HOOK.fullmatch(cmd)
    if m is None:
        if il._HOME_HOOK.search(cmd):
            raise SystemExit(f"error: the hook command {cmd!r} is not python3 \"$HOME/.claude/hooks/<file>.py\"")
        return cmd, {}
    path = '"${CLAUDE_PLUGIN_ROOT}/hooks/' + m.group(1) + '"'
    if not windows:
        return f"python3 {path}", {}
    if guard:
        return f"py -3 {path}{il.GUARD_EXIT}", dict(il.GUARD_FIELDS)
    return f"py -3 {path}{il.EXIT_AS_PY}", {}


def hooks_json(settings: dict, windows: bool) -> dict:
    hooks = copy.deepcopy(settings.get("hooks") or {})
    for event, groups in hooks.items():
        for g in groups:
            for hk in g.get("hooks") or []:
                if isinstance(hk.get("command"), str):
                    hk["command"], extra = hook_command(hk["command"], windows, guard=event == "PreToolUse")
                    hk.update(extra)
    guide = 'python3 "$HOME/.claude/hooks/' + GUIDE_HOOK + '"'
    cmd, extra = hook_command(guide, windows, guard=False)
    hooks.setdefault("SessionStart", []).insert(0, {"hooks": [{"type": "command", "command": cmd, "timeout": 10,
                                                               **extra}]})
    return {"hooks": hooks}


def mcp_json(lock: dict) -> dict:
    """The lock's HTTP servers, with no header: each person signs in once with /mcp (OAuth). A server the person
    already has at the same endpoint wins over the plugin's, so an existing sign-in is used as it is."""
    servers = {}
    for m in (lock.get("binding") or {}).get("mcp") or []:
        if m.get("transport") == "http":
            servers[m["name"]] = {"type": "http", "url": m["endpoint"]}
    return {"mcpServers": servers}


def tree_digest(d: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(p for p in d.rglob("*") if p.is_file()):
        h.update(f.relative_to(d).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def build(harness: Path, out: Path, name: str, marketplace: str, owner: str, url: str = "<this repository's git URL>"
          ) -> list[Path]:
    lock = yaml.safe_load((harness / "harness.lock").read_text(encoding="utf-8"))
    native = harness / "native/claude-code"
    settings = json.loads((native / "settings.json").read_text(encoding="utf-8"))
    for old in (out / "plugins", out / ".claude-plugin"):  # the rest of `out` (its .git) stays
        if old.exists():
            shutil.rmtree(old)
    built = []
    for plugin, windows in ((name, False), (f"{name}-windows", True)):
        p = out / "plugins" / plugin
        shutil.copytree(harness / "skills", p / "skills")
        shutil.copytree(native / "agents", p / "agents")
        shutil.copytree(native / "hooks", p / "hooks")
        (p / "hooks" / GUIDE_HOOK).write_text(GUIDE_PY, encoding="utf-8")
        shutil.copy(harness / "CLAUDE.md", p / "hooks" / "guide.md")
        (p / "hooks" / "hooks.json").write_text(json.dumps(hooks_json(settings, windows), indent=2) + "\n")
        (p / ".mcp.json").write_text(json.dumps(mcp_json(lock), indent=2) + "\n")
        digest = tree_digest(p)
        manifest = {"name": plugin, "version": f"{lock.get('revision', 0)}.0.0+{digest[:12]}",
                    "description": f"{lock['name']} r{lock.get('revision')}: the team's skills, subagents, hooks and "
                                   "MCP servers" + (" (Windows: hooks run with py -3)" if windows else ""),
                    "hooks": "./hooks/hooks.json", "mcpServers": "./.mcp.json"}
        (p / ".claude-plugin").mkdir()
        (p / ".claude-plugin/plugin.json").write_text(json.dumps(manifest, indent=2) + "\n")
        built.append(p)
    (out / ".claude-plugin").mkdir(parents=True)
    (out / ".claude-plugin/marketplace.json").write_text(json.dumps({
        "name": marketplace, "owner": {"name": owner},
        "plugins": [{"name": p.name, "source": f"./plugins/{p.name}",
                     "description": json.loads((p / ".claude-plugin/plugin.json").read_text())["description"]}
                    for p in built]}, indent=2) + "\n")
    (out / "settings.json").write_text(json.dumps({
        "permissions": {"deny": (settings.get("permissions") or {}).get("deny") or []}}, indent=2) + "\n")
    (out / "README.md").write_text(README.format(name=name, url=url, marketplace=marketplace,
                                                 version=json.loads((built[0] / ".claude-plugin/plugin.json")
                                                                    .read_text())["version"]), encoding="utf-8")
    return built


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("harness", type=Path, help="a built harness, such as harnesses/work-default")
    ap.add_argument("--out", type=Path, required=True, help="the marketplace directory to write (replaced)")
    ap.add_argument("--name", default="work-harness", help="the plugin's name")
    ap.add_argument("--marketplace", default="team-harness", help="the marketplace's name")
    ap.add_argument("--owner", default="the team", help="the marketplace owner's display name")
    ap.add_argument("--url", default="<this repository's git URL>", help="the marketplace repository's git URL, "
                    "for the README's install lines")
    ap.add_argument("--commit", action="store_true", help="commit the build in --out, a git repository")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    built = build(a.harness, a.out, a.name, a.marketplace, a.owner, a.url)
    version = json.loads((built[0] / ".claude-plugin/plugin.json").read_text())["version"]
    print(f"built {a.name} and {a.name}-windows {version} in {a.out}")
    if a.commit:
        if not (a.out / ".git").exists():
            print(f"error: --commit: {a.out} is not a git repository (clone the marketplace repository there)")
            return 1
        git = ["git", "-C", str(a.out)]
        subprocess.run([*git, "add", "-A"], check=True)
        if subprocess.run([*git, "diff", "--cached", "--quiet"]).returncode == 0:
            print("no change to commit")
        else:
            subprocess.run([*git, "commit", "-qm", f"{a.name} {version}"], check=True)
            print(f"committed {a.name} {version}; push it to publish")
    return 0


if __name__ == "__main__":
    sys.exit(main())
