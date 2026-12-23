#!/usr/bin/env python3
"""Install a harness into Claude Code on a laptop, pinned to its `harness.lock`, and keep it that way.

hangar renders a harness into a sandbox's `~/.claude`; this does the same for a person's own machine, so a teammate
running Claude Code locally gets the same skills, hooks, guide and deny rules as an agent in hangar.

    python scripts/install_local.py harnesses/work-default --scope project --target ~/src/svc            # the plan
    python scripts/install_local.py harnesses/work-default --scope project --target ~/src/svc --apply    # install
    python scripts/install_local.py harnesses/work-default --scope project --target ~/src/svc --check    # drift?
    python scripts/install_local.py harnesses/work-default --scope project --target ~/src/svc --uninstall
    python scripts/install_local.py harnesses/suite-default --scope user --apply                         # ~/.claude

Channels. It installs a channel from `channels.yaml` (`--channel`, default `stable`), never just whatever the checkout
holds. When the checkout's lock is that channel's digest it installs from the checkout, which must be clean
(`--allow-dirty` to override). Otherwise it finds the lock in the git history of `harness.lock` and installs that
commit's harness directory. `--channel checkout` installs the checkout as it is (for trying a change).

Scopes. Choose `--scope project` for work-default. The CLI requires an explicit scope. `user` writes under `<home>/.claude/` (`--home`, default your home): skills to `skills/<name>/`, hooks to
`hooks/`. Its hooks and deny rules then apply to every Claude Code session on the machine. `project` writes the same under `<target>/.claude/` (`--target`, default the current
directory) and rewrites hook commands from `$HOME/.claude/hooks/...` to `"$CLAUDE_PROJECT_DIR"/.claude/hooks/...`.
Its skills, guide and deny rules (`settings.json`) can be committed. Its hooks go to `settings.local.json`, and their
manifest entries to `team-harness.local.json`, as a hook command differs by OS: a team of Macs and Windows machines
then commits the same bytes. It adds `.claude/*.local.json` to the project's `.gitignore` unless git already ignores
both files, and takes the line out again on `--uninstall`. The guide always goes to
`team-harness/<harness>.md`, and one `@team-harness/<harness>.md` line is added to `CLAUDE.md` beside it (and removed on
`--uninstall`), so edits to your `CLAUDE.md` never block an upgrade.

The repository's own commands (KAN-603). In project scope it writes the allow rules the doctor computes for the
repository's test and check commands (`--test-cmd`, repeatable, and `ai-dlc.toml` `[checks.commands]`) to
`settings.local.json`: one rule per command, that command as a prefix (`Bash(uv run pytest -q:*)`), merged with what
is there and only for a command no rule allows yet. A command a deny or ask rule names gets none, nor does any under a
managed policy that allows only its own rules; the plan says so. `--test-cmd` is remembered for the next upgrade.

Keeping the install out of pull requests. `--gitignore` (project scope, opt-in) lists every path this install writes
in one marked block of the clone's `.git/info/exclude`, git's own ignore file, which is never committed. An agent's
`git add -A` then sweeps none of it into a PR, and no tracked file changes. A later `--apply` refreshes the block, and
`--uninstall` takes it out. Without it, commit the install once in its own PR.

What it never does:

- Overwrite a file it didn't install, unless that file already holds the new bytes (it is then adopted). Any other
  clash refuses the whole install before anything is written.
- Replace your own `CLAUDE.md`: it only adds (and on uninstall removes) the one `@import` line.
- Drop your settings. `settings.json` is merged: the harness's hook groups and permission rules are added, your own
  entries are kept, and only entries this script added are ever removed. The manifest names every entry it is about
  to add before settings.json is written, so a failure part way stays reversible. A symlinked settings.json (your
  dotfiles) is written through to its target.
- Install from a checkout that doesn't match its lock: every pinned digest is checked first.
- Install the placeholder flow for a company: where targets.yaml names a real org overlay, a harness built without it,
  or before its last change, is refused, and `--check` reports it as drift (KAN-681).
- Touch MCP servers or credentials. It prints the `claude mcp add` commands for the lock's servers, with each
  credential as a `$VARIABLE` placeholder for you to fill from your secret manager. Plugins are printed the same way.
  A server `bindings/<harness>.yaml` marks `local_only` (KAN-380: Work Copilot) runs on a laptop only, so no lock
  pins it; its line is printed after the others. `--check` reports each server, registered with Claude Code or not
  and, for a stdio one, whether its command is on PATH; neither counts as drift, as this script never adds them.
- Install two harnesses into one scope: `--uninstall` the first (work and personal harnesses stay apart).

The manifest `.claude/team-harness.json` records the harness, its channel, revision and `harness_digest`, the lock's
model and Claude Code version (read by `ai-dlc knowledge doctor`, KAN-433), the source
commit, the settings entries added and the SHA-256 of every file written. `--check` reports an edited or missing file,
a removed settings entry or `@import` line, or that the channel has moved to another revision. `--uninstall` removes only files whose digest
still matches, leaving an edited file in place with a warning.

Windows (KAN-460). It runs natively, without WSL2, under PowerShell or cmd: `py -3 scripts\\install_local.py ...`.
Hook commands are written for Windows: `py -3` instead of `python3`; in user scope the hook's absolute path, in double
quotes with forward slashes, built from the profile directory (`--home`) instead of `$HOME`; in project scope a
`py -3 -c` line that finds the hook through `CLAUDE_PROJECT_DIR`, so no machine path lands in a committed file.
Each ends in `; exit $LASTEXITCODE`, so a guard's exit 2 survives PowerShell, whose -Command turns it into 1.
A PreToolUse guard's entry also says `"shell": "powershell"` and `"onFailure": "block"`, and its command first exits 2
when `$LASTEXITCODE` is empty: then `py` never started, and a bare `exit` would let the call through.

Hooks that don't start. Claude Code carries on when a hook command can't start (no `py` or `python3`, a wrong path),
so the guard is off with no warning. `--apply` and `--check` run every installed hook script once, through the shell
Claude Code uses (`sh -c`; on Windows Git Bash, or PowerShell where Git Bash isn't installed or the entry names
it), with a harmless
`git status` call on stdin; any exit but 0 fails loudly (exit 1). Each PreToolUse guard is also sent a call it
can't read, which it must block with exit 2 through that shell, or it fails loudly too.
On Windows a PreToolUse guard whose matcher names Bash but not PowerShell fails the same way: without Git Bash,
Claude Code's shell tool is PowerShell, so that guard would see no shell command.

Uninstall puts back `settings.json`, `settings.local.json`, `.gitignore` and `CLAUDE.md` byte for byte. For a settings file, as the manifest keeps the original bytes, unless you
changed the file meanwhile in some other way: then your settings are kept and only the formatting may differ.

Exit codes: 0 done or clean, 1 refused or drift, 2 bad input. Needs Python 3.10+ and PyYAML.
"""

from __future__ import annotations

import argparse
import base64
import codecs
import copy
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
# the digests: the same values as hangar's harness_lock (tests compare them with hangar's own)
from harness_lockfile import files_digest, harness_digest, sha  # noqa: E402
from harness_lockfile import read_dir as _read_dir  # noqa: E402


SCHEMA = "team-harness.install/v1"
MANIFEST = "team-harness.json"
MANIFEST_LOCAL = "team-harness.local.json"  # this machine's settings.local.json entries: never committed
RUNTIME = "claude-code"
NATIVE = f"native:{RUNTIME}/"
SETTINGS = "settings.json"
SETTINGS_LOCAL = "settings.local.json"  # per machine and gitignored: project-scope hooks, whose command is per OS
SECTION = {SETTINGS: "settings", SETTINGS_LOCAL: "settings_local"}  # each file's block in the manifest
LOCAL_IGNORE = ".claude/*.local.json"  # settings.local.json and team-harness.local.json
EXCLUDE_BEGIN = "# >>> team-harness: this project's install (install_local.py --gitignore)"
EXCLUDE_END = "# <<< team-harness"
_HOME_HOOK = re.compile(r'"?(?:\$HOME|\$\{HOME\}|~)/\.claude/hooks/([^"\s]+)"?')
# the one hook shape the harnesses use: python3 "$HOME/.claude/hooks/<file>.py", rewritten for Windows
_PY_HOOK = re.compile(r'\s*python3?\s+"?(?:\$HOME|\$\{HOME\}|~)/\.claude/hooks/([A-Za-z0-9_.-]+\.py)"?\s*')
WINDOWS = os.name == "nt"  # tests set it to check the Windows commands on any OS
# PowerShell's -Command exits 1 when a native program fails, so a guard's exit 2 would reach Claude Code as 1, which
# without Git Bash counts as a hook failure, not the guard's block. `exit $LASTEXITCODE` hands on py's own code, as
# Microsoft's PowerShell docs advise. Git Bash reads the unset variable as a bare `exit`, which keeps the last
# command's status, so the one line serves both shells. Appended to every Windows hook command.
EXIT_AS_PY = "; exit $LASTEXITCODE"
# A guard's Windows command. Where `py` can't start (uninstalled, off PATH), PowerShell leaves $LASTEXITCODE empty and
# `exit` with nothing exits 0, so the call would go through with the guard off: exit 2 instead, Claude Code's block.
# The syntax is PowerShell's, so the guard's entry names PowerShell as its shell ("shell": "powershell"): Git Bash,
# where installed, would read it as a syntax error. "onFailure": "block" covers a PowerShell that can't start.
GUARD_EXIT = "; if ($null -eq $LASTEXITCODE) { exit 2 }" + EXIT_AS_PY
GUARD_FIELDS = {"shell": "powershell", "onFailure": "block"}


class Refused(Exception):
    """The harness or the target is not in a state this script will act on (exit 2)."""


# --- the harness, as the lock pins it ---------------------------------------------------------------------------

@dataclass
class Harness:
    root: Path
    lock: dict[str, Any]
    name: str
    revision: int
    digest: str
    files: dict[str, tuple[bytes, int]] = field(default_factory=dict)  # path under .claude -> (bytes, mode)
    guide: bytes | None = None
    settings: dict[str, Any] = field(default_factory=dict)
    source: dict[str, Any] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)  # where the checkout differs from the lock
    scope: str = "user"
    binding: dict[str, Any] = field(default_factory=dict)  # bindings/<name>.yaml as of the lock: its servers' names
    # the checkout's bindings/<name>.yaml, for its local_only servers: no lock pins them, so every channel prints the
    # checkout's (KAN-380); _run sets it from the harness directory named on the command line
    local_binding: dict[str, Any] = field(default_factory=dict)


def _git(root: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _rel_ok(rel: str) -> bool:
    p = Path(rel)
    return bool(rel) and not p.is_absolute() and ".." not in p.parts


def load_harness(root: Path, scope: str, base: Path | None = None) -> Harness:
    """The harness at `root`; `base` is the .claude directory it goes into (Windows hook paths are built from it)."""
    lock_file = root / "harness.lock"
    try:
        lock = yaml.safe_load(lock_file.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        raise Refused(f"{lock_file}: {e}") from None
    if not isinstance(lock, dict) or lock.get("schema") != "hangar.harness-lock/v1":
        raise Refused(f"{lock_file}: not a hangar.harness-lock/v1 lock")
    if (lock.get("runtime") or {}).get("harness") != RUNTIME:
        raise Refused(f"{lock_file}: runtime is {lock.get('runtime', {}).get('harness')!r}; only {RUNTIME} "
                      "harnesses install locally")
    h = Harness(root=root, lock=lock, name=lock["name"], revision=int(lock["revision"]), digest=harness_digest(lock),
                scope=scope)

    for c in lock.get("components") or []:
        cid, rel = c["id"], c.get("path")
        if rel is None or cid.startswith("plugin:"):
            continue  # a reference skill or a plugin: printed, not installed
        if not _rel_ok(rel):
            raise Refused(f"{lock_file}: {cid} has an unsafe path {rel!r}")
        src = root / rel
        if cid.startswith("skill:"):
            files = _read_dir(src) if src.is_dir() else {}
            if files_digest(files) != c["digest"]:
                h.problems.append(f"{rel}/ does not match {cid} in the lock")
            for f, data in files.items():
                h.files[f"skills/{cid[6:]}/{f}"] = (data, (src / f).stat().st_mode & 0o777)
        elif cid.startswith(("guide:", NATIVE)):
            data = src.read_bytes() if src.is_file() else b""
            if not src.is_file() or sha(data) != c["digest"]:
                h.problems.append(f"{rel} does not match {cid} in the lock")
            if cid.startswith("guide:"):
                h.guide = data
            elif cid == f"{NATIVE}{SETTINGS}":
                try:
                    h.settings = json.loads(data or b"{}")
                except ValueError as e:
                    raise Refused(f"{src}: {e}") from None
            else:
                h.files[cid[len(NATIVE):]] = (data, src.stat().st_mode & 0o777 if src.is_file() else 0o644)
    h.settings = _scoped_settings(h.settings, scope, src=root / "native" / RUNTIME / SETTINGS, base=base)

    h.binding = h.local_binding = read_binding(root, h.name)
    commit = _git(root, "rev-parse", "HEAD")
    dirty = _git(root, "status", "--porcelain", "--", ".", f"../../bindings/{h.name}.yaml")
    h.source = {"commit": commit, "dirty": bool(dirty) if dirty is not None else None}
    if scope == "user":  # a project's manifest may be committed: no machine path in it
        h.source["path"] = str(root.resolve())
    return h


# --- channels: which lock to install -----------------------------------------------------------------------------

def _lock_at(root: Path) -> dict[str, Any]:
    f = root / "harness.lock"
    if not f.is_file():
        raise Refused(f"{root} is not a harness directory: {f} is missing")
    try:
        lock = yaml.safe_load(f.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        raise Refused(f"{f}: {e}") from None
    if not isinstance(lock, dict) or not lock.get("name"):
        raise Refused(f"{f}: not a harness lock")
    return lock


def channel_digest(root: Path, name: str, channel: str) -> str:
    f = root.resolve().parent.parent / "channels.yaml"  # resolved: a harness named as `.` has no parent to climb
    try:
        chans = ((yaml.safe_load(f.read_text(encoding="utf-8")) or {}).get(name) or {}) if f.is_file() else {}
    except (OSError, yaml.YAMLError) as e:
        raise Refused(f"{f}: {e}") from None
    if channel not in chans:
        have = ", ".join(sorted(chans)) or "none"
        raise Refused(f"{f} has no {name}@{channel} (channels: {have}); --channel checkout installs the checkout as is")
    return str(chans[channel])


@dataclass
class Source:
    root: Path  # the harness directory to install from
    channel: str
    digest: str  # the channel's harness_digest
    revision: int | None
    commit: str | None = None  # set when it came from the git history, not the working tree


def resolve(root: Path, channel: str, scratch: Path) -> Source:
    """Where `<harness>@<channel>` is: the checkout when its lock is the channel's digest, else the commit in the
    git history of harness.lock whose lock is, extracted under `scratch`."""
    lock = _lock_at(root)
    if channel == "checkout":
        return Source(root, channel, harness_digest(lock), int(lock.get("revision") or 0))
    want = channel_digest(root, lock["name"], channel)
    if harness_digest(lock) == want:
        return Source(root, channel, want, int(lock.get("revision") or 0))
    top = _git(root, "rev-parse", "--show-toplevel")
    if top:
        rel = root.resolve().relative_to(Path(top).resolve()).as_posix()
        for commit in (_git(Path(top), "log", "--format=%H", "--", f"{rel}/harness.lock") or "").split():
            try:
                old = yaml.safe_load(_git(Path(top), "show", f"{commit}:{rel}/harness.lock") or "")
            except yaml.YAMLError:
                continue
            if isinstance(old, dict) and harness_digest(old) == want:
                return Source(_extract(Path(top), commit, rel, lock["name"], scratch), channel, want,
                              int(old.get("revision") or 0), commit)
    raise Refused(f"{lock['name']}@{channel} is {want}, which is neither this checkout's lock "
                  f"(r{lock.get('revision')}, {harness_digest(lock)}) nor in its git history; fetch the full history "
                  f"(git fetch --unshallow), or choose another --channel")


def org_problem(repo: Path, h: Harness, from_checkout: bool) -> str | None:
    """Why installing `h` would not give the company's own flow: the checkout's targets.yaml names an org overlay that
    `h` was built without, or that changed since the build. None when it names none, or the public placeholder."""
    try:
        targets = yaml.safe_load((repo / "shared/work-system/targets.yaml").read_text(encoding="utf-8"))
        rel = str(targets["harnesses"][h.name]["org"]).rstrip("/")
        placeholder = yaml.safe_load((repo / rel / "org.yaml").read_text(encoding="utf-8")).get("placeholder")
    except (OSError, yaml.YAMLError, AttributeError, KeyError, TypeError):
        return None  # no overlay named, or one the doctor's org check reports as broken
    if placeholder is True:
        return None
    fix = ("" if from_checkout else "; install --channel candidate. If that refuses too") + \
        ("; in the team-harness checkout run scripts/build_generated.py and commit what it changes "
         "(docs/team-install.md, step 5), then install --channel candidate")
    skill = h.files.get("skills/release-approvals/SKILL.md", (b"", 0))[0]
    if f"org overlay's (`{rel}/org.yaml`)".encode() not in skill:  # the status sync_shared.org_markdown renders
        return f"{h.name} r{h.revision} was built without {rel}, so it carries the placeholder flow, not yours{fix}"
    if from_checkout:
        import sync_shared
        if any(h.root.resolve() in dst.resolve().parents for _, dst, _ in sync_shared.plan(repo)[0]):
            return f"{h.name} r{h.revision} was built before the last change to {rel} or shared/{fix}"
    return None


def _extract(top: Path, commit: str, rel: str, name: str, scratch: Path) -> Path:
    """`commit`'s harness directory (and its binding, when it had one) under scratch, laid out as in the repo."""
    paths = [rel]
    binding = f"bindings/{name}.yaml"
    if _git(top, "cat-file", "-e", f"{commit}:{binding}") is not None:
        paths.append(binding)
    tar = scratch / "harness.tar"
    with tar.open("wb") as fh:
        # the committed bytes the lock pins: no autocrlf conversion on the way out (Git for Windows turns it on)
        r = subprocess.run(["git", "-C", str(top), "-c", "core.autocrlf=false", "archive", "--format=tar", commit,
                            "--", *paths], stdout=fh, check=False)
    if r.returncode != 0:
        raise Refused(f"git archive {commit} {rel} failed")
    with tarfile.open(tar) as t:
        if hasattr(tarfile, "data_filter"):
            t.extractall(scratch / "repo", filter="data")
        else:  # Python before the extraction filters: git archive writes no links out of the tree
            t.extractall(scratch / "repo")  # noqa: S202
    return scratch / "repo" / rel


def _scoped_settings(s: dict[str, Any], scope: str, src: Path, base: Path | None = None) -> dict[str, Any]:
    """The harness's settings with only what this script merges, hook commands rewritten for the scope."""
    s = {k: v for k, v in s.items() if k != "$schema"}
    extra = set(s) - {"hooks", "permissions"}
    if extra:
        raise Refused(f"{src}: install_local.py merges only hooks and permissions, not {sorted(extra)}")
    for k, v in (s.get("permissions") or {}).items():
        if not isinstance(v, list):
            raise Refused(f"{src}: permissions.{k} is not a list of rules; install_local.py can't merge it")
    if scope == "project" or WINDOWS:
        s = copy.deepcopy(s)
        for event, groups in (s.get("hooks") or {}).items():
            guard = WINDOWS and event == "PreToolUse"
            for g in groups:
                for hk in g.get("hooks") or []:
                    if isinstance(hk.get("command"), str):
                        hk["command"] = _hook_command(hk["command"], scope, src, base, guard)
                        if guard and hk["command"].endswith(GUARD_EXIT):
                            hk.update(GUARD_FIELDS)
    return s


def _hook_command(cmd: str, scope: str, src: Path, base: Path | None, guard: bool = False) -> str:
    """A harness hook command as this machine runs it: unchanged for user scope on macOS and Linux. On Windows a
    guard's (PreToolUse) command ends in GUARD_EXIT, any other in EXIT_AS_PY."""
    end = GUARD_EXIT if guard else EXIT_AS_PY
    if not WINDOWS:
        return _HOME_HOOK.sub(r'"$CLAUDE_PROJECT_DIR"/.claude/hooks/\1', cmd) if scope == "project" else cmd
    m = _PY_HOOK.fullmatch(cmd)
    if m is None:
        if _HOME_HOOK.search(cmd):
            raise Refused(f"{src}: the hook command {cmd!r} has no native Windows form; install_local.py rewrites "
                          'only python3 "$HOME/.claude/hooks/<file>.py"')
        return cmd  # an echo and the like: no path, no interpreter
    name = m.group(1)
    if scope == "project":
        # CLAUDE_PROJECT_DIR read by Python, not the shell: one line for Git Bash and PowerShell alike
        return ('py -3 -c "import os,runpy;runpy.run_path(os.path.join(os.environ[\'CLAUDE_PROJECT_DIR\'],'
                f"'.claude','hooks','{name}'),run_name='__main__')\"" + end)
    path = Path(os.path.abspath(base or Path.home() / ".claude")).joinpath("hooks", name).as_posix()
    if any(c in path for c in '"$%`'):
        raise Refused(f'{path}: a hook path with ", $, % or ` can\'t be quoted for both Git Bash and PowerShell; '
                      "install with --home pointing elsewhere, or use --scope project")
    return f'py -3 "{path}"' + end


# --- settings.json merge ----------------------------------------------------------------------------------------

def _entries(s: dict[str, Any]) -> list[tuple[str, str, Any]]:
    """Every mergeable entry: ("hooks", event, group) and ("permissions", key, rule)."""
    out = [("hooks", ev, g) for ev, groups in (s.get("hooks") or {}).items() for g in groups]
    out += [("permissions", k, r) for k, rules in (s.get("permissions") or {}).items() for r in rules]
    return out


def _has(s: dict[str, Any], e: tuple[str, str, Any]) -> bool:
    return e[2] in ((s.get(e[0]) or {}).get(e[1]) or [])


def _remove(s: dict[str, Any], e: tuple[str, str, Any], keep: frozenset[tuple[str, ...]] = frozenset()) -> bool:
    """Take entry `e` out of `s`. A container left empty goes too, unless `keep` names it: the person had it before
    the install (their own `"hooks": {}` stays theirs, KAN-433)."""
    lst = (s.get(e[0]) or {}).get(e[1])
    if not isinstance(lst, list) or e[2] not in lst:
        return False
    lst.remove(e[2])
    if not lst and (e[0], e[1]) not in keep:  # it held only ours: leave no empty container behind
        del s[e[0]][e[1]]
        if not s[e[0]] and (e[0],) not in keep:
            del s[e[0]]
    return True


def _containers(s: Any) -> frozenset[tuple[str, ...]]:
    """The sections and keys `_remove` can empty that exist in `s`: ("hooks",), ("hooks", "PreToolUse"), ..."""
    out: set[tuple[str, ...]] = set()
    if isinstance(s, dict):
        for sec in ("hooks", "permissions"):
            if isinstance(s.get(sec), dict):
                out.add((sec,))
                out.update((sec, k) for k in s[sec])
    return frozenset(out)


def _add(s: dict[str, Any], e: tuple[str, str, Any]) -> None:
    s.setdefault(e[0], {}).setdefault(e[1], []).append(copy.deepcopy(e[2]))


def _record(e: tuple[str, str, Any]) -> dict[str, Any]:
    return {"section": e[0], "key": e[1], "value": e[2]}


def _unrecord(r: dict[str, Any]) -> tuple[str, str, Any]:
    return (r["section"], r["key"], r["value"])


def _describe(e: tuple[str, str, Any]) -> str:
    if e[0] == "permissions":
        return f"permissions.{e[1]} {e[2]}"
    cmds = "; ".join(hk.get("command", "?") for hk in e[2].get("hooks") or [])
    m = f" [{e[2]['matcher']}]" if e[2].get("matcher") else ""
    return f"{e[1]} hook{m} {cmds[:90] + ('...' if len(cmds) > 90 else '')}"


# --- plan, apply ------------------------------------------------------------------------------------------------

@dataclass
class SettingsPlan:
    """One settings file: what this install adds to it and how to put it back."""
    name: str
    lines: list[str] = field(default_factory=list)
    settings: dict[str, Any] | None = None  # the merged settings, None when unchanged
    records: list[dict[str, Any]] = field(default_factory=list)
    created: bool = False
    old_records: list[dict[str, Any]] = field(default_factory=list)  # the previous install's entries in this file
    original: str | None = None  # base64 of the file before this script first changed it

    def block(self, entries: list[dict[str, Any]]) -> dict[str, Any]:
        return {"created": self.created, "entries": entries,
                **({"original": self.original} if self.original is not None else {})}


@dataclass
class Plan:
    base: Path
    files: list[tuple[str, str]] = field(default_factory=list)  # (action, path) write|update|adopt|keep|remove
    left: list[str] = field(default_factory=list)  # managed files edited since: left alone
    conflicts: list[str] = field(default_factory=list)
    sfiles: dict[str, SettingsPlan] = field(default_factory=dict)  # settings.json, and settings.local.json
    gitignore: dict[str, Any] | None = None  # the line this install keeps in the project's .gitignore
    gitignore_add: bool = False  # ... and it is not there yet
    old_files: dict[str, str] = field(default_factory=dict)
    guide_rel: str | None = None
    guide_import: str | None = None  # the line CLAUDE.md needs, when it doesn't have it yet
    notes: list[str] = field(default_factory=list)
    test_cmds: list[str] = field(default_factory=list)  # the --test-cmd values the allow rules came from
    exclude: dict[str, Any] | None = None  # --gitignore: {"file": .git/info/exclude, "lines": [...]}
    exclude_change: bool = False  # ... and the file doesn't hold that block yet


def base_dir(scope: str, home: Path, target: Path) -> Path:
    return (home if scope == "user" else target).expanduser() / ".claude"


def read_manifest(base: Path) -> dict[str, Any] | None:
    """The manifest, with this machine's settings.local.json block from team-harness.local.json when there is one."""
    f = base / MANIFEST
    if not f.is_file():
        return None
    try:
        m = json.loads(f.read_text(encoding="utf-8"))
        loc = json.loads((base / MANIFEST_LOCAL).read_text(encoding="utf-8")) \
            if (base / MANIFEST_LOCAL).is_file() else {}
    except ValueError as e:
        raise Refused(f"{f}: {e}") from None
    if m.get("schema") != SCHEMA or (loc and loc.get("schema") != SCHEMA):
        raise Refused(f"{f}: not a {SCHEMA} manifest")
    if loc.get("settings_local"):
        m["settings_local"] = loc["settings_local"]
    return m


def _write_manifest(base: Path, m: dict[str, Any]) -> None:
    """The committed manifest holds what every machine shares; the per-OS hook entries go beside it, gitignored."""
    m = dict(m)
    local = m.pop("settings_local", None)
    if local:
        _write(base / MANIFEST_LOCAL, (json.dumps({"schema": SCHEMA, "settings_local": local}, indent=2) + "\n")
               .encode(), 0o644)
    elif (base / MANIFEST_LOCAL).is_file():
        (base / MANIFEST_LOCAL).unlink()
    _write(base / MANIFEST, (json.dumps(m, indent=2) + "\n").encode(), 0o644)


def _read_settings(base: Path, name: str = SETTINGS) -> dict[str, Any] | None:
    f = base / name
    if not f.exists():
        return None
    try:
        s = _parse_settings(f.read_bytes())
    except ValueError as e:
        raise Refused(f"{f}: not valid JSON ({e}); fix it first, nothing is merged into a file that can't be read")
    if not isinstance(s, dict):
        raise Refused(f"{f}: not a JSON object")
    return s


def split_settings(s: dict[str, Any], scope: str) -> dict[str, dict[str, Any]]:
    """Which file each part goes to. Project scope: hooks to settings.local.json (per machine, gitignored), as their
    command differs by OS; deny rules stay in the committed settings.json. User scope: all of it in settings.json."""
    if scope != "project":
        return {SETTINGS: s, SETTINGS_LOCAL: {}}
    return {SETTINGS: {k: v for k, v in s.items() if k != "hooks"},
            SETTINGS_LOCAL: {"hooks": s["hooks"]} if s.get("hooks") else {}}


def _parse_settings(data: bytes) -> Any:
    """settings.json as Claude Code reads it: UTF-8, a byte-order mark allowed (Windows editors write one)."""
    return json.loads(data.decode("utf-8-sig") or "{}")


def _inside(base: Path, rel: str) -> bool:
    try:
        (base / rel).resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


def plan_install(h: Harness, base: Path, allow: list[str] | None = None, exclude: bool = False,
                 test_cmds: list[str] | None = None) -> Plan:
    p = Plan(base=base, test_cmds=list(test_cmds or []))
    old = read_manifest(base)
    if old and old["harness"] != h.name:
        raise Refused(f"{base} has {old['harness']} installed; run --uninstall with that harness first "
                      "(one harness per scope)")
    managed: dict[str, str] = (old or {}).get("files") or {}
    p.old_files = dict(managed)
    want = dict(h.files)

    # the guide: always beside CLAUDE.md, loaded by one @import line, so CLAUDE.md stays the person's own file
    if h.guide is not None:
        p.guide_rel = f"team-harness/{h.name}.md"
        want[p.guide_rel] = (h.guide, 0o644)
        cur = base / "CLAUDE.md"
        if cur.is_dir():
            p.conflicts.append("CLAUDE.md: is a directory")
        elif not _imports(cur, _import_line(h.name)):
            p.guide_import = _import_line(h.name)

    for rel, (data, _) in sorted(want.items()):
        f = base / rel
        if not _inside(base, rel) or f.is_symlink():
            p.conflicts.append(f"{rel}: a symlink or outside {base}; not followed")
        elif f.is_dir():
            p.conflicts.append(f"{rel}: is a directory")
        elif not f.exists():
            p.files.append(("write", rel))
        elif (cur := f.read_bytes()) == data:
            p.files.append(("keep" if rel in managed else "adopt", rel))
        elif rel in managed and sha(cur) == managed[rel]:
            p.files.append(("update", rel))
        elif rel in managed:
            p.conflicts.append(f"{rel}: edited since this script installed it")
        else:
            p.conflicts.append(f"{rel}: exists and was not installed by this script")
    for rel in sorted(set(managed) - set(want)):
        f = base / rel
        if not f.is_file():
            continue
        if sha(f.read_bytes()) == managed[rel]:
            p.files.append(("remove", rel))
        else:
            p.left.append(rel)

    # settings: drop what we added that the harness no longer has, add what is new, keep the rest where it is
    parts = split_settings(h.settings, h.scope)
    if allow:  # the repository's own commands: per machine (Bash or PowerShell), so beside the hooks
        parts[SETTINGS_LOCAL] = {**parts[SETTINGS_LOCAL], "permissions": {"allow": list(allow)}}
    for name, part in parts.items():
        p.sfiles[name] = _plan_settings(base, name, part, ((old or {}).get(SECTION[name]) or {}), p.notes)

    if exclude:
        p.exclude = _plan_exclude(p, base, want)

    # project scope: settings.local.json must stay out of git, or one OS's hook commands get committed for all
    if h.scope == "project" and p.sfiles[SETTINGS_LOCAL].records:
        gi = (old or {}).get("gitignore") or {}
        ignore = base.parent / ".gitignore"
        if gi.get("line") and _imports(ignore, gi["line"]):
            p.gitignore = gi
        elif p.exclude is None and not all(_git_ignores(base.parent, f".claude/{n}")
                                           for n in (SETTINGS_LOCAL, MANIFEST_LOCAL)):
            p.gitignore = {"file": ".gitignore", "line": LOCAL_IGNORE,
                           "created": bool(gi.get("created")) or not ignore.exists()}
            p.gitignore_add = True
    return p


def _plan_settings(base: Path, name: str, part: dict[str, Any], old: dict[str, Any], notes: list[str]) -> SettingsPlan:
    sp = SettingsPlan(name=name)
    cur_s = _read_settings(base, name)
    sp.old_records = list(old.get("entries") or [])
    # created: as recorded while this script has entries in the file; else as the file stands now
    sp.created = bool(old.get("created")) if sp.old_records else cur_s is None
    # the bytes to put back on uninstall: kept from the install that first changed the file; taken now only while
    # the file holds nothing of ours (an install from before KAN-460 left no copy, and its file has our entries)
    sp.original = old.get("original")
    if sp.original is None and cur_s is not None and not sp.old_records:
        sp.original = base64.b64encode((base / name).read_bytes()).decode()
    s = copy.deepcopy(cur_s or {})
    ours = [_unrecord(r) for r in sp.old_records]
    new = _entries(part)
    keep = _kept(_original({"original": sp.original}))
    for e in ours:
        if e not in new and _remove(s, e, keep):
            sp.lines.append(f"- {_describe(e)}")
    for e in new:
        if e in ours and _has(s, e):
            sp.records.append(_record(e))
        elif e not in ours and _has(s, e):
            notes.append(f"{name} already has {_describe(e)}; it stays yours")
        elif e in ours and e[0] == "hooks" and _edited_group(s, e):
            notes.append(f"{name}: you edited {_describe(e)}; it is yours now and is not added again")
        else:
            _add(s, e)
            sp.records.append(_record(e))
            sp.lines.append(f"+ {_describe(e)}")
    if s != (cur_s or {}) or (cur_s is None and s):
        sp.settings = s
    return sp


def _git_ignores(project: Path, rel: str) -> bool:
    """Whether git already ignores `rel` in the project (a .gitignore pattern, info/exclude, a global excludes file)."""
    try:
        r = subprocess.run(["git", "-C", str(project), "check-ignore", "-q", "--no-index", rel], capture_output=True,
                           timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def repo_allow_rules(h: Harness, base: Path, home: Path, test_cmds: list[str], managed: Path | None,
                     notes: list[str]) -> list[str]:
    """The allow rules the doctor computes for the repository's test and check commands. The rules this script wrote
    before don't count as allowing, so a re-install computes them again and keeps them."""
    import doctor  # here: doctor imports this module

    managed = managed or doctor.MANAGED_SETTINGS
    old = (read_manifest(base) or {}).get(SECTION[SETTINGS_LOCAL]) or {}
    ours = tuple(r.get("value") for r in old.get("entries") or []
                 if r.get("section") == "permissions" and r.get("key") == "allow")
    try:
        a = doctor.allowlist(base.parent, home, managed, test_cmds, dict(os.environ), extra=(h.settings,),
                             ignore=ours)
    except (OSError, ValueError) as e:
        notes.append(f"no allow rules written: cannot read the managed settings {managed} ({e})")
        return []
    if a.note:
        notes.append(f"no allow rules from {a.note}")
    for why, cmds in (("a deny rule blocks it", a.denied), ("an ask rule names it", a.asked),
                      ("no rule can name it as written (quotes, escapes, a * or a subshell)", a.unsafe),
                      ("it is chained, and that program gets no standing rule; approve it each time", a.risky)):
        for cmd in cmds:
            notes.append(f"no allow rule for `{cmd}`: {why}")
    if a.managed_only and a.missing:
        notes.append("no allow rules written: your admin's managed settings allow only their own rules; ask them "
                     "to allow " + ", ".join(a.rules()))
        return []
    return a.rules()


def _exclude_file(project: Path) -> tuple[Path, str] | None:
    """The clone's .git/info/exclude (shared by its worktrees) and the project's path in the repository."""
    path = _git(project, "rev-parse", "--git-path", "info/exclude")
    prefix = _git(project, "rev-parse", "--show-prefix")
    if path is None or prefix is None:
        return None
    return (Path(path) if Path(path).is_absolute() else project / path), prefix


def _plan_exclude(p: Plan, base: Path, want: dict[str, Any]) -> dict[str, Any]:
    """--gitignore: every path this install writes, as one block of anchored lines (a skill as its directory)."""
    found = _exclude_file(base.parent)
    if found is None:
        raise Refused(f"--gitignore: {base.parent} is not in a git repository")
    f, prefix = found
    units = {f"skills/{r.split('/')[1]}/" if r.startswith("skills/") and r.count("/") > 1 else r for r in want}
    units |= {MANIFEST, LOCAL_IGNORE.removeprefix(".claude/")}
    if p.sfiles[SETTINGS].created:
        units.add(SETTINGS)
    old_import = (read_manifest(base) or {}).get("guide_import") or {}
    if old_import.get("created") or (p.guide_import and not (base / "CLAUDE.md").exists()):
        units.add("CLAUDE.md")
    lines = [f"/{prefix}.claude/{u}" for u in sorted(units)]
    text = f.read_text(encoding="utf-8") if f.is_file() else ""
    p.exclude_change = _with_block(text, lines) != text
    return {"file": f, "lines": lines}


def commit_and_ignore(p: Plan, base: Path) -> list[str]:
    """Project scope: which installed paths the repository commits and which it ignores, so a first PR carries
    neither by accident. --gitignore can't hide a change to a file git already tracks."""
    tops = {rel.split("/")[0] + ("/" if "/" in rel else "") for action, rel in p.files if action != "remove"}
    commit = sorted(tops | {SETTINGS} | ({"CLAUDE.md"} if p.guide_rel else set()))
    where = ", ".join(f".claude/{x}" for x in commit)
    out = [f"commit: {where}, once, in their own PR" if p.exclude is None else
           f"commit: nothing; --gitignore lists {where} in .git/info/exclude",
           f"ignore: {LOCAL_IGNORE} (this machine's hooks and allow rules) and .claude/{MANIFEST}"
           + (", both in .git/info/exclude" if p.exclude is not None else
              f"; only {LOCAL_IGNORE} is ignored for you: pass --gitignore to ignore .claude/{MANIFEST} too")]
    changed = {SETTINGS: p.sfiles[SETTINGS].settings is not None, "CLAUDE.md": p.guide_import is not None}
    for name in (n for n, c in changed.items() if c):
        if _git(base.parent, "ls-files", "--error-unmatch", f".claude/{name}") is not None:
            out.append(f"note: .claude/{name} is tracked, so this install's change to it shows in git and "
                       "--gitignore can't hide it: commit it in its own PR")
    return out


def _strip_block(text: str) -> str:
    out, inside = [], False
    for x in text.splitlines(keepends=True):
        if x.rstrip("\r\n") == EXCLUDE_BEGIN:
            inside = True
        elif not inside:
            out.append(x)
        elif x.rstrip("\r\n") == EXCLUDE_END:
            inside = False
    return "".join(out)


def _with_block(text: str, lines: list[str]) -> str:
    rest = _strip_block(text)
    if rest and not rest.endswith("\n"):
        rest += "\n"
    return rest + "\n".join([EXCLUDE_BEGIN, *lines, EXCLUDE_END]) + "\n"


def _commands(group: Any) -> set[str]:
    return {hk.get("command") for hk in (group.get("hooks") or []) if isinstance(hk, dict)} \
        if isinstance(group, dict) else set()


def _edited_group(s: dict[str, Any], e: tuple[str, str, Any]) -> bool:
    """A hook group this script added that is still there with the same commands, but edited (a matcher, a timeout)."""
    cmds = _commands(e[2])
    return bool(cmds) and any(_commands(g) == cmds for g in (s.get("hooks") or {}).get(e[1]) or [])


def _import_line(name: str) -> str:
    return f"@team-harness/{name}.md"


def _imports(claude_md: Path, line: str) -> bool:
    return claude_md.is_file() and line.encode() in claude_md.read_bytes().splitlines()


def _add_import(claude_md: Path, line: str) -> bool:
    """Append the line in the file's own line ending (CRLF from a Windows editor stays CRLF), bytes otherwise kept.
    True when the file had no final newline, so one was added before the line (removal takes it away again)."""
    data = claude_md.read_bytes() if claude_md.is_file() else b""
    eol = b"\r\n" if b"\r\n" in data else b"\n"
    joined = bool(data) and not data.endswith(b"\n")
    if joined:
        data += eol
    _write(claude_md, data + line.encode() + eol)
    return joined


def _remove_import(claude_md: Path, line: str, created: bool, joined: bool = False) -> bool:
    if not claude_md.is_file():
        return False
    lines = claude_md.read_bytes().splitlines(keepends=True)
    keep = [x for x in lines if x.rstrip(b"\r\n") != line.encode()]
    if keep == lines:
        return False
    if joined and keep and lines[-1].rstrip(b"\r\n") == line.encode():
        keep[-1] = keep[-1].rstrip(b"\r\n")  # the newline added before the line, when it was last
    if created and not b"".join(keep).strip():
        claude_md.unlink()
    else:
        _write(claude_md, b"".join(keep))
    return True


def _write(f: Path, data: bytes, mode: int | None = None) -> None:
    if f.is_symlink():  # settings.json or CLAUDE.md kept in dotfiles: write the file the link points at
        f = f.resolve()
    f.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=f.parent, prefix=f".{f.name}.")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(tmp, mode if mode is not None else (f.stat().st_mode & 0o777 if f.exists() else 0o644))
        os.replace(tmp, f)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _prune(base: Path, rel: str) -> None:
    d = (base / rel).parent
    while d != base and base in d.parents:
        try:
            d.rmdir()
        except OSError:
            return
        d = d.parent


def _settings_bytes(s: dict[str, Any], like: bytes = b"") -> bytes:
    """`s` as JSON. With `like`, the file's own line ending and byte-order mark (a Windows editor's CRLF and BOM)."""
    out = (json.dumps(s, indent=2, ensure_ascii=False) + "\n").encode()
    if b"\r\n" in like:
        out = out.replace(b"\n", b"\r\n")
    return (codecs.BOM_UTF8 + out) if like.startswith(codecs.BOM_UTF8) else out


def apply_install(h: Harness, p: Plan, scope: str, channel: str = "checkout") -> None:
    want = dict(h.files)
    if p.guide_rel:
        want[p.guide_rel] = (h.guide or b"", 0o644)
    digests: dict[str, str] = {}
    for action, rel in p.files:
        f = p.base / rel
        if action in ("write", "update"):
            _write(f, want[rel][0], want[rel][1])
        if action == "remove":
            f.unlink()
            _prune(p.base, rel)
        else:
            digests[rel] = sha(want[rel][0])
    old = read_manifest(p.base) or {}
    guide_import = dict(old.get("guide_import") or {})
    if p.guide_import:
        claude_md = p.base / "CLAUDE.md"
        guide_import = {"file": "CLAUDE.md", "line": p.guide_import,
                        "created": bool(guide_import.get("created")) or not claude_md.exists()}
        if _add_import(claude_md, p.guide_import):
            guide_import["joined"] = True

    def manifest(entries: dict[str, list[dict[str, Any]]], files: dict[str, str]) -> dict[str, Any]:
        m = {
            "schema": SCHEMA, "harness": h.name, "channel": channel, "revision": h.revision,
            "harness_digest": h.digest, "model": (h.lock.get("model") or {}).get("id"),
            "runtime_version": (h.lock.get("runtime") or {}).get("version"), "scope": scope, "source": h.source, "guide": p.guide_rel,
            "guide_import": guide_import or None,
            **{SECTION[n]: sp.block(entries[n]) for n, sp in p.sfiles.items()
               if n == SETTINGS or sp.records or sp.old_records or sp.original is not None},
            **({"gitignore": p.gitignore} if p.gitignore else {}),
            **({"test_cmds": p.test_cmds} if p.test_cmds else {}),
            **({"exclude": {"lines": p.exclude["lines"]}} if p.exclude else {}),
            "files": dict(sorted(files.items())),
        }
        return json.loads(json.dumps(m))  # as read back

    final = {n: sp.records for n, sp in p.sfiles.items()}
    if any(sp.settings is not None for sp in p.sfiles.values()) or p.gitignore_add or p.exclude_change:
        # name every entry, old and new, before a settings file changes: a failure between the writes then leaves
        # entries the manifest still claims, so a re-run or --uninstall removes them instead of taking them as yours
        pending = {n: sp.old_records + [r for r in sp.records if r not in sp.old_records] for n, sp in p.sfiles.items()}
        _write_manifest(p.base, manifest(pending, {**p.old_files, **digests}))
        if p.gitignore_add and p.gitignore:  # before the hooks land in settings.local.json
            if _add_import(p.base.parent / p.gitignore["file"], p.gitignore["line"]):
                p.gitignore["joined"] = True
            _write_manifest(p.base, manifest(pending, {**p.old_files, **digests}))
        if p.exclude_change and p.exclude:
            f = p.exclude["file"]
            _write(f, _with_block(f.read_text(encoding="utf-8") if f.is_file() else "", p.exclude["lines"]).encode())
        for n, sp in p.sfiles.items():
            if sp.settings is not None:
                f = p.base / n
                _write(f, _settings_bytes(sp.settings, like=f.read_bytes() if f.is_file() else b""))
    data = manifest(final, digests)
    cur = read_manifest(p.base)
    if cur is None or _strip_source(cur) != _strip_source(data):
        _write_manifest(p.base, data)


def _strip_source(m: dict[str, Any]) -> dict[str, Any]:
    """A manifest without its source block, so a re-run from another commit of the same lock writes nothing."""
    return {k: v for k, v in m.items() if k != "source"}


# --- printed, never run: MCP servers and plugins ----------------------------------------------------------------

def _var(name: str, header: str, binding: dict[str, Any]) -> str:
    val = str((((binding.get("mcp") or {}).get(name) or {}).get("headers") or {}).get(header) or "")
    m = re.fullmatch(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", val)
    return m.group(1) if m else re.sub(r"[^A-Z0-9]+", "_", f"{name}_MCP_{header}".upper())


def read_binding(root: Path, name: str) -> dict[str, Any]:
    """`bindings/<name>.yaml` beside the harness directory `root` (when installing from git history, the extracted
    commit's), or {} when there is none. `root` is resolved first: a harness named as `.` or `harnesses/x/..`
    would otherwise climb to the wrong directory and find no binding."""
    bfile = root.resolve().parent.parent / "bindings" / f"{name}.yaml"
    try:
        data = yaml.safe_load(bfile.read_text(encoding="utf-8")) if bfile.is_file() else {}
    except (OSError, yaml.YAMLError) as e:
        raise Refused(f"{bfile}: {e}") from None
    return data if isinstance(data, dict) else {}


# The shape relock.py requires of a local_only server, checked again here: its line is built from the checkout's
# working tree, which no relock may have checked, and is meant to be pasted into a shell.
_SERVER_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
_HEADER_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*$")
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PLAIN_WORD = re.compile(r"^[A-Za-z0-9_./:@+=-]+$")  # needs no quoting in a POSIX shell or PowerShell
_ENDPOINT = re.compile(r"^https://[A-Za-z0-9.-]+(?::[0-9]+)?(?:/[A-Za-z0-9._~/-]*)?$")
_WHOLE_REF = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")


def _local_server(name: Any, s: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """(lock-shaped entry, None) for a well-formed local_only server, or (None, why it is skipped)."""
    http = s.get("transport") == "http"
    if s.get("transport") not in ("http", "stdio"):
        return None, "its transport is neither http nor stdio"
    if not _SERVER_NAME.match(str(name)):
        return None, "its name is not letters, digits, - and _"
    m: dict[str, Any] = {"name": str(name), "transport": s["transport"]}
    if http:
        if not isinstance(s.get("endpoint"), str) or not _ENDPOINT.match(s["endpoint"]):
            return None, "its endpoint is not a plain https URL"
        m["endpoint"] = s["endpoint"]
    else:
        words = [s.get("command"), *(s.get("args") if isinstance(s.get("args"), list) else [None])]
        if not all(isinstance(w, str) and _PLAIN_WORD.match(w) for w in words):
            return None, "its command and args are not plain words"
        m["command"], m["args"] = s["command"], list(s["args"])
    vals = s.get("headers" if http else "env") or {}
    if not isinstance(vals, dict):
        return None, f"its {'headers' if http else 'env'} is not a mapping"
    for k, v in vals.items():
        ref = _WHOLE_REF.match(v) if isinstance(v, str) else None
        if not (_HEADER_NAME if http else _ENV_NAME).match(str(k)) or not ref or (not http and ref.group(1) != k):
            return None, (f"{'header' if http else 'env'} {k} is not " +
                          ("one `${VAR}`" if http else f"`${{{k}}}`"))
    if vals:
        m["header_names" if http else "env_names"] = sorted(map(str, vals))
    return m, None


def local_servers(binding: dict[str, Any], skipped: list[str] | None = None) -> list[dict[str, Any]]:
    """The binding's `local_only` servers (KAN-380), shaped as lock entries: name, transport, `endpoint` or `command`
    and `args`, and the names of their headers or env, never the values. relock.py checks them like any server and
    keeps them out of the lock, as no sandbox runs them. The checkout's working tree may not have been relocked, so
    the same shape is checked here: one that fails it is skipped, and why goes to `skipped`."""
    out = []
    for name, s in sorted((binding.get("mcp") or {}).items(), key=lambda kv: str(kv[0])):
        if not isinstance(s, dict) or s.get("local_only") is not True:
            continue
        m, why = _local_server(name, s)
        if m is not None:
            out.append(m)
        elif skipped is not None:
            skipped.append(f"{name}: {why}")
    return out


def mcp_servers(h: Harness, skipped: list[str] | None = None) -> list[tuple[dict[str, Any], bool]]:
    """(server, local_only) for the lock's servers, then the local_only servers of the checkout's binding. relock.py
    refuses a local_only server named like one the lock binds; one the lock still binds here (an older channel's
    lock) is skipped, with why in `skipped`."""
    lock = [(m, False) for m in (h.lock.get("binding") or {}).get("mcp") or []]
    have = {m.get("name") for m, _ in lock}
    local = []
    # getattr: doctor.py (KAN-372) passes only root, name and lock, and wants the lock's servers alone
    for m in local_servers(getattr(h, "local_binding", None) or {}, skipped):
        if m["name"] in have:
            if skipped is not None:
                skipped.append(f"{m['name']}: the lock binds a server of that name")
        else:
            local.append((m, True))
    return lock + local


def _shell_word(w: str) -> str:
    """`w` as one word for the shell the printed line is for: POSIX sh, or PowerShell on Windows (single quotes, so
    `$` and backticks stay literal). A plain word, which is every word of a checked server, is left as it is."""
    if _PLAIN_WORD.match(w):
        return w
    return "'" + w.replace("'", "''") + "'" if WINDOWS else shlex.quote(w)


def unset_variables(h: Harness) -> list[tuple[str, str]]:
    """(server, variable) for each variable a local_only server's printed line takes from the shell that is unset in
    this one. Its line is always filled by the shell (user or local scope), and Claude Code stores what it got: an
    unset variable is stored empty, and the server starts with that empty value even once the variable is set."""
    out = []
    for m in local_servers(h.local_binding):
        names = ([_var(m["name"], k, h.local_binding) for k in m.get("header_names") or []]
                 + list(m.get("env_names") or []))
        out += [(m["name"], v) for v in names if v not in os.environ]
    return out


def mcp_commands(h: Harness, scope: str, local_only: bool = False, skipped: list[str] | None = None) -> list[str]:
    """The `claude mcp add` lines for the lock's servers, or with `local_only` for the binding's laptop-only ones.

    A laptop-only server never goes into a project's committed `.mcp.json`: everyone who clones the repository, a
    sandbox included, would try to start it. So in project scope its line uses Claude Code's `local` scope (this
    machine, this project, kept in your own ~/.claude.json), run from the project."""
    add_scope = ("local" if scope == "project" else scope) if local_only else scope
    binding = (getattr(h, "local_binding", None) if local_only else getattr(h, "binding", None)) or {}

    # user and local scope: your shell fills $VAR when you run the command, so the value lands only in your own
    # ~/.claude.json; project scope: the literal ${VAR} goes into .mcp.json, which Claude Code expands at start (never
    # commit a token). On Windows the shell-filled line is for PowerShell, which reads a variable as $env:NAME
    def quoted(text: str, var: str) -> str:
        if add_scope != "project":
            return f'"{text}$env:{var}"' if WINDOWS else f'"{text}${var}"'
        return f"'{text}${{{var}}}'"

    out = []
    for m in (m for m, local in mcp_servers(h, skipped if local_only else None) if local == local_only):
        words = ["claude", "mcp", "add", "--scope", add_scope, "--transport", m.get("transport") or "stdio"]
        if m.get("transport") == "http":
            words += [_shell_word(m["name"]), _shell_word(m["endpoint"])]
            for k in m.get("header_names") or []:
                words += ["--header", quoted(f"{k}: ", _var(m["name"], k, binding))]
        else:
            # The name goes before --env: Claude Code's --env takes every word after it up to the next option, so a
            # name after it is read as one more variable and the add fails ("Invalid environment variable format").
            words.append(_shell_word(m["name"]))
            for k in m.get("env_names") or []:
                words += ["--env", quoted(f"{k}=", k)]
            words += ["--", *map(_shell_word, [m.get("command") or "", *map(str, m.get("args") or [])])]
        out.append(" ".join(words))
    return out


@dataclass
class OverlaySteps:
    """What install_local prints for Work Copilot (KAN-381): two commands, an example, and why it may not work yet."""
    commands: list[str]
    example: str = ""
    note: str = ""  # "(placeholder org: values are examples)" for a placeholder org
    problem: str = ""


def work_copilot_commands(repo: Path, harness: str, commit: str | None = None,
                          out: Path | None = None) -> OverlaySteps | None:
    """Commands that render the harness's org overlay for Work Copilot and apply it; None when it names no org.
    `commit` is the pinned revision being installed: the overlay is read there (`--at`), not from the checkout."""
    try:
        import work_copilot_overlay as wco
    except Exception as e:  # noqa: BLE001  (an optional extra: never let it stop an install)
        return OverlaySteps([], problem=f"cannot load scripts/work_copilot_overlay.py: {e}")
    problem, placeholder = "", False
    try:
        with wco.tree(repo, commit) as root:
            if not wco.org_for(root, harness):
                return None
            try:
                placeholder = wco.render(root, harness=harness)["placeholder"]
            except (ValueError, KeyError) as e:
                problem = f"the org overlay does not render yet: {str(e).splitlines()[0]}"
    except (OSError, ValueError, yaml.YAMLError, AttributeError, TypeError) as e:  # a malformed targets.yaml
        return OverlaySteps([], problem=f"cannot read the org overlay from shared/work-system/targets.yaml: {e}")
    # Never the current folder by default: install_local may run inside a company repository
    out = (out or wco.default_out()).expanduser().resolve()
    script = repo.resolve() / "scripts" / "work_copilot_overlay.py"
    at = f" --at {commit}" if commit else ""
    q = lambda w: wco.quote(w, WINDOWS)  # noqa: E731
    render = f"{wco.python(WINDOWS)} {q(str(script))} --harness {harness}{at} --out {q(str(out))}"
    apply, example = wco.apply_commands(out, WINDOWS)
    return OverlaySteps([render, apply], example, wco.PLACEHOLDER_NOTE if placeholder else "", problem)


def plugin_commands(h: Harness, scope: str) -> list[str]:
    out, seen = [], set()
    for c in h.lock.get("components") or []:
        if c["id"].startswith("plugin:") and c.get("enabled", True):
            name, _, mkt = c["id"][7:].rpartition("@")
            if mkt not in seen:
                seen.add(mkt)
                where = str(h.root.resolve() / "plugins" / mkt)
                quote = subprocess.list2cmdline([where]) if WINDOWS else shlex.quote(where)
                out.append(f"claude plugin marketplace add {quote}")
            out.append(f"claude plugin install {name}@{mkt} --scope {scope}")
    return out


# --- check, uninstall -------------------------------------------------------------------------------------------

def _added(f: Path, project: Path | None = None) -> set[str] | None:
    """The names under `mcpServers` in Claude Code's JSON file `f` (with `project`, under its `projects` entry for that
    directory, where `--scope local` adds a server); None when the file can't be read."""
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return set()
    except (OSError, ValueError):
        return None
    if project is not None:
        projects = data.get("projects") if isinstance(data, dict) else None
        projects = projects if isinstance(projects, dict) else {}
        data = next((projects[k] for k in (str(project), project.as_posix()) if k in projects), None)
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    return set(servers) if isinstance(servers, dict) else set()


def mcp_report(h: Harness, scope: str, base: Path, home: Path | None,
               skipped: list[str] | None = None) -> list[str]:
    """One line per MCP server the harness names: added to Claude Code where its printed line adds it or not, and for
    a stdio server whether its command is on PATH. Reported only: this script prints the add lines and never runs
    them, so a server a person chose not to add (an optional one such as Work Copilot) is not drift. User scope reads
    the active `.claude.json`; project scope reads `<target>/.mcp.json`, and for a laptop-only server the project's
    entry in the active `.claude.json` (`--scope local`). An explicit `--home` selects that home's file."""
    target = base.parent.resolve()
    if home is None:
        config_dir = os.environ.get("CLAUDE_CONFIG_DIR")
        profile = Path(config_dir) if config_dir else Path.home()
    else:
        profile = home.expanduser()
    user_file = profile / ".claude.json"
    where = {False: (user_file, None) if scope == "user" else (base.parent / ".mcp.json", None),
             True: (user_file, None) if scope == "user" else (user_file, target)}
    found = {k: _added(*v) for k, v in where.items()}
    out = []
    for m, local in mcp_servers(h, skipped):
        f, project = where[local]
        names = found[local]
        place = f"{f}" + (f" (project {target})" if project else "")
        kind = f"{m.get('transport') or 'stdio'}{', this machine only' if local else ''}"
        state = (f"unknown, {f} is unreadable" if names is None else f"added in {place}" if m["name"] in names else
                 f"not added in {place}: the dry run prints its `claude mcp add` line")
        if m.get("transport") != "http" and m.get("command"):
            cmd = shutil.which(str(m["command"]))
            state += f"; {m['command']} " + (f"at {cmd}" if cmd else "is not on PATH")
        out.append(f"{m['name']} ({kind}): {state}")
    return out


def check(h: Harness | None, lock_digest: str | None, lock_rev: int | None, base: Path,
          channel: str | None = None) -> list[str]:
    m = read_manifest(base)
    if m is None:
        return [f"not installed: {base / MANIFEST} is missing"]
    drift = []
    if h is not None and m["harness"] != h.name:
        drift.append(f"{base} has {m['harness']} installed, not {h.name}")
    gi = m.get("guide_import") or {}
    if gi.get("line") and not _imports(base / gi.get("file", "CLAUDE.md"), gi["line"]):
        drift.append(f"{gi.get('file', 'CLAUDE.md')} no longer has the line {gi['line']}")
    for rel, dg in sorted((m.get("files") or {}).items()):
        f = base / rel
        if not f.is_file():
            drift.append(f"missing: {rel}")
        elif sha(f.read_bytes()) != dg:
            drift.append(f"edited: {rel}")
    present = []
    for name, sec in SECTION.items():
        s = _read_settings(base, name) or {}
        for r in (m.get(sec) or {}).get("entries") or []:
            if not _has(s, _unrecord(r)):
                drift.append(f"{name} no longer has {_describe(_unrecord(r))}")
            else:
                present.append(r)
    ig = m.get("gitignore") or {}
    if ig.get("line") and not _imports(base.parent / ig.get("file", ".gitignore"), ig["line"]):
        drift.append(f"{ig.get('file', '.gitignore')} no longer has the line {ig['line']}, so {SETTINGS_LOCAL} "
                     "(this machine's hook commands) may be committed")
    if m.get("exclude"):
        found = _exclude_file(base.parent)
        if found is None or EXCLUDE_BEGIN not in (found[0].read_text(encoding="utf-8") if found[0].is_file() else ""):
            drift.append("the --gitignore block is gone from .git/info/exclude, so the install may be committed; "
                         "run --apply --gitignore")
    drift += probe_hooks(base, m.get("scope") or "user", present)
    if lock_digest and lock_digest != m["harness_digest"]:
        newer = lock_rev is not None and lock_rev > int(m["revision"])
        where = f"on the {channel} channel" if channel and channel != "checkout" else "in the checkout"
        drift.append(f"{'newer harness revision' if newer else 'the harness changed'}: r{lock_rev} {lock_digest} "
                     f"{where}, r{m['revision']} {m['harness_digest']} installed; run --apply to upgrade")
    return drift


# a call every guard lets through: a hook that doesn't exit 0 on it either didn't start or is broken
PROBE = {"session_id": "team-harness-probe", "tool_name": "Bash", "tool_input": {"command": "git status"}}


def _matches(matcher: str, tool: str) -> bool:
    """Whether a hook matcher selects `tool` as Claude Code reads it: empty or `*` is every tool, else a regex that
    must match the whole name (`Bash|Edit`, `(Bash|Edit)`, `Ba.*`). A matcher that isn't a valid regex is read as a
    `|` list."""
    if matcher in ("", "*"):
        return True
    try:
        return re.fullmatch(matcher, tool) is not None
    except re.error:
        return tool in matcher.split("|")


def _runs_hook_file(cmd: str) -> bool:
    """A guard: a command that runs a script from .claude/hooks (an echo reminder is not a guard)."""
    return ".claude/hooks/" in cmd or "'.claude','hooks'" in cmd


def _git_bash() -> str | None:
    """The bash.exe Claude Code runs hooks with on Windows: CLAUDE_CODE_GIT_BASH_PATH, else Git for Windows' own (found
    beside git.exe, then in Program Files). Never C:\\Windows\\System32\\bash.exe, which is WSL."""
    named = os.environ.get("CLAUDE_CODE_GIT_BASH_PATH")
    if named:
        if not Path(named).is_file():
            raise FileNotFoundError(f"CLAUDE_CODE_GIT_BASH_PATH names no file: {named}")
        return named
    candidates = []
    git = shutil.which("git")
    if git:
        g = Path(git).resolve()  # <Git>/cmd/git.exe, <Git>/bin/git.exe or <Git>/mingw64/bin/git.exe
        candidates += [g.parent.parent / "bin" / "bash.exe", g.parent.parent.parent / "bin" / "bash.exe"]
    for var in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)", "LOCALAPPDATA"):
        root = os.environ.get(var)
        if root:
            candidates += [Path(root) / "Git" / "bin" / "bash.exe", Path(root) / "Programs" / "Git" / "bin" / "bash.exe"]
    return next((str(c) for c in candidates if c.is_file()), None)


def hook_shell(cmd: str, shell: str | None = None) -> list[str]:
    """The argv Claude Code runs a shell-form hook command with: `sh -c` on macOS and Linux; on Windows Git Bash, or
    PowerShell where Git Bash isn't installed. An entry whose shell is "powershell" runs in PowerShell (`pwsh` off
    Windows, so its commands can be tested there). cmd never runs a hook, so probing through it would test the wrong
    shell."""
    if shell != "powershell":
        if os.name != "nt":
            return ["/bin/sh", "-c", cmd]
        bash = _git_bash()
        if bash:
            return [bash, "-c", cmd]
    ps = shutil.which("powershell") or shutil.which("pwsh") or "powershell"
    return [ps, "-NoProfile", "-NonInteractive", "-Command", cmd]


def probe_hooks(base: Path, scope: str, entries: list[dict[str, Any]]) -> list[str]:
    """Run each hook command these settings entries add once, as Claude Code would, and say which didn't run."""
    root = base.parent  # the project, or the home whose .claude this is
    env = dict(os.environ)
    if scope == "project":
        env["CLAUDE_PROJECT_DIR"] = str(root)
    elif not WINDOWS:
        env["HOME"] = str(root)  # the --home the commands were installed for
    out, seen = [], set()
    for r in entries:
        if r.get("section") != "hooks" or not isinstance(r.get("value"), dict):
            continue
        matcher = str(r["value"].get("matcher") or "")
        sees_bash_only = _matches(matcher, "Bash") and not _matches(matcher, "PowerShell")
        if WINDOWS and r.get("key") == "PreToolUse" and sees_bash_only:
            out.append(f"hook sees no PowerShell call, so its guard is OFF where Git Bash isn't installed: "
                       f"PreToolUse [{matcher}] (Claude Code's shell tool on Windows without Git Bash is PowerShell; "
                       "add PowerShell to the matcher, or install Git for Windows. A release cut before the guards "
                       "judged PowerShell has Bash-only matchers: install --channel candidate until one is promoted)")
        for hk in r["value"].get("hooks") or []:
            cmd = hk.get("command") if isinstance(hk, dict) and hk.get("type", "command") == "command" else None
            if not isinstance(cmd, str) or cmd in seen or not _runs_hook_file(cmd):
                continue
            seen.add(cmd)
            event = json.dumps({**PROBE, "hook_event_name": r["key"], "cwd": str(root)}).encode()
            # Run without the exit suffix: in PowerShell a `py` that doesn't start leaves $LASTEXITCODE empty, and
            # `exit` with nothing exits 0 (a guard's GUARD_EXIT exits 2), so only the bare command shows a hook that
            # can't start.
            shell = hk.get("shell")
            rc, said = _probe(cmd.removesuffix(GUARD_EXIT).removesuffix(EXIT_AS_PY), event, env, root, shell)
            if rc != 0:
                out.append(f"hook did not run, so its guard is OFF: {r['key']} {cmd!r} ({said})")
                continue
            if r.get("key") == "PreToolUse":
                # A guard blocks a call it can't read. Through the full command, as Claude Code runs it, that block
                # must still be exit 2: any other code is no verdict, and without Git Bash a hook failure.
                rc, said = _probe(cmd, b"not a tool call", env, root, shell)
                if rc != 2:
                    out.append(f"guard's block does not reach Claude Code as exit 2, so it may not block: "
                               f"PreToolUse {cmd!r} ({said})")
    return out


def _probe(cmd: str, event: bytes, env: dict[str, str], root: Path,
           shell: str | None = None) -> tuple[int | None, str]:
    """(exit code or None, what to show) after running one hook command through the hook shell with event on stdin."""
    try:
        res = subprocess.run(hook_shell(cmd, shell), input=event, capture_output=True, env=env,  # noqa: S603
                             cwd=root if root.is_dir() else None, timeout=30, check=False)
    except subprocess.TimeoutExpired:
        return None, "error: timed out after 30s"
    except OSError as e:
        return None, f"error: {e}"
    said = (res.stderr or res.stdout).decode("utf-8", "replace").strip()
    first = said.splitlines()[0] if said else "no output"
    return res.returncode, f"exit {res.returncode}: {first[:200]}"


def uninstall(base: Path) -> tuple[list[str], list[str]]:
    """(removed, left) after removing every file and settings entry this script installed."""
    m = read_manifest(base)
    if m is None:
        raise Refused(f"nothing to uninstall: {base / MANIFEST} is missing")
    removed, left = [], []
    for rel, dg in sorted((m.get("files") or {}).items()):
        f = base / rel
        if not f.is_file():
            continue
        if sha(f.read_bytes()) == dg:
            f.unlink()
            _prune(base, rel)
            removed.append(rel)
        else:
            left.append(f"{rel}: edited since it was installed, so it is yours now")
    for name, sec in SECTION.items():
        _uninstall_settings(base, name, m.get(sec) or {}, removed, left)
    ig = m.get("gitignore") or {}
    if ig.get("line") and _remove_import(base.parent / ig.get("file", ".gitignore"), ig["line"],
                                         bool(ig.get("created")), bool(ig.get("joined"))):
        removed.append(f"{ig.get('file', '.gitignore')}: the line {ig['line']}")
    found = _exclude_file(base.parent) if m.get("exclude") else None
    if found and found[0].is_file() and (text := found[0].read_text(encoding="utf-8")) != _strip_block(text):
        _write(found[0], _strip_block(text).encode())
        removed.append(f"{found[0]}: the team-harness block")
    gi = m.get("guide_import") or {}
    if gi.get("line") and _remove_import(base / gi.get("file", "CLAUDE.md"), gi["line"], bool(gi.get("created")),
                                         bool(gi.get("joined"))):
        removed.append(f"{gi.get('file', 'CLAUDE.md')}: the line {gi['line']}")
    (base / MANIFEST_LOCAL).unlink(missing_ok=True)
    (base / MANIFEST).unlink()
    return removed, left


def _uninstall_settings(base: Path, name: str, block: dict[str, Any], removed: list[str], left: list[str]) -> None:
    cur = _read_settings(base, name)
    if cur is None or not block:
        return
    s = copy.deepcopy(cur)
    original = _original(block)
    keep = _kept(original)
    for r in block.get("entries") or []:
        if _remove(s, _unrecord(r), keep):
            removed.append(f"{name}: {_describe(_unrecord(r))}")
        else:
            left.append(f"{name}: {_describe(_unrecord(r))}: changed or already gone")
    if not s and block.get("created"):
        (base / name).unlink()
    elif original is not None and _same_settings(original, s):
        if (base / name).read_bytes() != original:
            _write(base / name, original)  # the person's own bytes: indentation, key order, BOM, CRLF
    elif s != cur:
        _write(base / name, _settings_bytes(s, like=(base / name).read_bytes()))  # edited since: keep CRLF and BOM


def _kept(original: bytes | None) -> frozenset[tuple[str, ...]]:
    """The containers the person had before the install, which taking our entries out never removes."""
    try:
        return _containers(_parse_settings(original)) if original is not None else frozenset()
    except ValueError:
        return frozenset()


def _original(block: dict[str, Any]) -> bytes | None:
    b64 = block.get("original")
    try:
        return base64.b64decode(b64, validate=True) if isinstance(b64, str) else None
    except ValueError:
        return None


def _same_settings(original: bytes, s: dict[str, Any]) -> bool:
    try:
        return _pruned(_parse_settings(original)) == _pruned(s)
    except ValueError:
        return False


def _pruned(s: dict[str, Any]) -> dict[str, Any]:
    """`s` without the empty containers `_remove` takes out, so a person's own `"hooks": {}` still matches (KAN-433)."""
    out: dict[str, Any] = {}
    for k, v in s.items():
        if k in ("hooks", "permissions") and isinstance(v, dict):  # the only sections `_remove` empties
            v = {kk: vv for kk, vv in v.items() if vv != [] and vv != {}}
            if not v:
                continue
        out[k] = v
    return out


# --- CLI --------------------------------------------------------------------------------------------------------

def _header(h: Harness, src: Source, scope: str, base: Path) -> str:
    if src.commit:
        origin = f"commit {src.commit[:12]} (from git history)"
    else:
        origin = h.source.get("commit") or "no git commit"
        if h.source.get("dirty"):
            origin += ", uncommitted changes"
    chan = "the checkout as is" if src.channel == "checkout" else f"{h.name}@{src.channel}"
    return f"{chan}: {h.name} r{h.revision} {h.digest} from {origin} -> {scope} scope, {base}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("harness", type=Path, help="the harness directory (holds harness.lock)")
    ap.add_argument("--scope", choices=("user", "project"), required=True)
    ap.add_argument("--home", type=Path,
                    help="home for user-scope installs and the MCP report (default install home: your home)")
    ap.add_argument("--target", type=Path, default=Path.cwd(), help="project scope: the project directory")
    ap.add_argument("--channel", help="the channels.yaml channel to install (default stable; --check: the installed "
                                      "one); 'checkout' installs the checkout as it is")
    ap.add_argument("--overlay-out", type=Path, metavar="FILE",
                    help="where the printed Work Copilot overlay command writes its file (default: "
                         "team-harness/work-copilot-overlay.json in your own config folder, never the current folder)")
    ap.add_argument("--allow-dirty", action="store_true",
                    help="install from a checkout with uncommitted changes in the harness (or not in git)")
    ap.add_argument("--test-cmd", action="append", default=[],
                    help="project scope: a test or check command to allow (repeatable; ai-dlc.toml's are read too)")
    ap.add_argument("--gitignore", action="store_true",
                    help="project scope: keep the installed files out of git in .git/info/exclude (never committed)")
    ap.add_argument("--managed-settings", type=Path, default=None, help=argparse.SUPPRESS)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="print the plan and write nothing (the default)")
    mode.add_argument("--apply", action="store_true", help="install or upgrade")
    mode.add_argument("--check", action="store_true", help="exit 1 when the install drifted or the channel moved")
    mode.add_argument("--uninstall", action="store_true", help="remove what this script installed")
    a = ap.parse_args(argv)
    base = base_dir(a.scope, a.home if a.home is not None else Path.home(), a.target)
    try:
        with tempfile.TemporaryDirectory(prefix="team-harness-") as scratch:
            return _run(a, base, Path(scratch))
    except Refused as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"error: {e.filename or ''}: {e.strerror or e}".replace("error: : ", "error: "), file=sys.stderr)
        return 2


def _run(a: argparse.Namespace, base: Path, scratch: Path) -> int:
    if a.uninstall:
        name = _lock_at(a.harness)["name"]
        m = read_manifest(base)
        if m and m["harness"] != name:
            raise Refused(f"{base} has {m['harness']} installed, not {name}; name that harness")
        removed, left = uninstall(base)
        for r in removed:
            print(f"  removed {r}")
        for r in left:
            print(f"  warning: left {r}", file=sys.stderr)
        print(f"uninstalled from {base}")
        return 0
    if a.check:
        name = _lock_at(a.harness)["name"]
        m = read_manifest(base)
        channel = a.channel or (m or {}).get("channel") or "stable"
        src = resolve(a.harness, channel, scratch)
        unreadable: list[str] = []  # why the harness or the checkout's binding can't be read: drift, said as itself
        try:
            h: Harness | None = load_harness(src.root, a.scope, base)
        except Refused as e:
            h, unreadable = None, [f"cannot read the harness: {e}"]
        if h is not None and src.commit:
            try:
                h.local_binding = read_binding(a.harness, h.name)
            except Refused as e:
                unreadable.append(f"cannot read the checkout's binding: {e}")
        drift = unreadable + check(h, src.digest, src.revision, base, channel)
        if h and (org := org_problem(a.harness.resolve().parent.parent, h, src.commit is None)):
            drift.append(org)
        if h and h.problems:
            drift += [f"checkout: {x}" for x in h.problems]
        for d in drift:
            print(f"  {d}")
        skipped: list[str] = []
        if h is not None and (servers := mcp_report(h, a.scope, base, a.home, skipped)):
            print("MCP servers (reported, not drift: this script never adds them):")
            for line in servers:
                print(f"  {line}")
        for x in skipped:
            print(f"  warning: local_only server skipped: {x}", file=sys.stderr)
        print(f"{'drift' if drift else 'clean'}: {name}@{channel} in {base}")
        return 1 if drift else 0

    src = resolve(a.harness, a.channel or "stable", scratch)
    h = load_harness(src.root, a.scope, base)
    if src.commit:
        h.local_binding = read_binding(a.harness, h.name)
        h.source = {"commit": src.commit, "dirty": False}
        if a.scope == "user":
            h.source["path"] = str(a.harness.resolve())
    elif h.source.get("dirty") is not False and not a.allow_dirty:
        why = "has uncommitted changes" if h.source.get("dirty") else "is not in a git checkout"
        raise Refused(f"{a.harness} {why}, so it may not be what {h.name}@{src.channel} pins; commit or stash them, "
                      "or pass --allow-dirty")
    if h.problems:
        raise Refused("the checkout doesn't match its lock, so it isn't what the lock pins:\n  "
                      + "\n  ".join(h.problems) + "\nrun scripts/relock.py, or check out a committed revision")
    if org := org_problem(a.harness.resolve().parent.parent, h, src.commit is None):
        raise Refused(org)
    old = read_manifest(base) or {}
    notes: list[str] = []
    test_cmds = list(a.test_cmd or old.get("test_cmds") or []) if a.scope == "project" else []
    if a.scope != "project" and (a.test_cmd or a.gitignore):
        raise Refused("--test-cmd and --gitignore are for --scope project: allow rules and ignores are per repository")
    allow = repo_allow_rules(h, base, (a.home or Path.home()).expanduser(), test_cmds, a.managed_settings, notes) \
        if a.scope == "project" else []
    p = plan_install(h, base, allow, exclude=a.gitignore or bool(old.get("exclude")), test_cmds=test_cmds)
    p.notes += notes
    print(_header(h, src, a.scope, base))
    for action, rel in p.files:
        if action != "keep":
            print(f"  {action:<7} {rel}" + ("  (already these bytes)" if action == "adopt" else ""))
    kept = sum(1 for x, _ in p.files if x == "keep")
    if kept:
        print(f"  keep    {kept} file(s) unchanged")
    if p.guide_import:
        print(f"  CLAUDE.md + {p.guide_import}")
    for sp in p.sfiles.values():
        for line in sp.lines:
            print(f"  {sp.name} {line}")
    if p.gitignore_add and p.gitignore:
        print(f"  {p.gitignore['file']} + {p.gitignore['line']}")
    if p.exclude_change and p.exclude:
        print(f"  {p.exclude['file']} + team-harness block, {len(p.exclude['lines'])} path(s)")
    for rel in p.left:
        print(f"  warning: {rel} is no longer in the harness but was edited; left in place", file=sys.stderr)
    for n in p.notes:
        print(f"  note: {n}")
    if a.scope == "project":
        for line in commit_and_ignore(p, base):
            print(f"  {line}")
    if a.scope == "user" and (h.settings.get("hooks") or h.settings.get("permissions")):
        print("  note: user scope applies these hooks and deny rules to every Claude Code session on this machine; "
              "--scope project limits them to one repository")
    if p.conflicts:
        print("refused, nothing written:", file=sys.stderr)
        for c in p.conflicts:
            print(f"  conflict: {c}", file=sys.stderr)
        return 1
    runtime, model = h.lock["runtime"], h.lock["model"]
    print(f"  pinned: Claude Code {runtime.get('version')}, model {model.get('id')} (not installed by this script)")
    cmds = mcp_commands(h, a.scope)
    # the shell fills a variable in a user-scope line (PowerShell reads it as $env:NAME); a project-scope line writes
    # ${NAME} into .mcp.json, which Claude Code fills from its own environment when it starts
    shell_var = "$env:NAME" if WINDOWS else "$VARIABLE"
    if cmds:
        where = "" if a.scope == "user" else f", from {a.target}"
        var = shell_var if a.scope == "user" else "variable"
        print(f"MCP servers: run these yourself{where}, after setting each {var} from your secret manager "
              "(its value is the whole header, such as `Bearer <token>`):")
        for c in cmds:
            print(f"  {c}")
    skipped: list[str] = []
    local = mcp_commands(h, a.scope, local_only=True, skipped=skipped)
    if local:
        where = "" if a.scope == "user" else f", from {a.target}"
        print(f"MCP servers for this machine only, if you use them (bindings/{h.name}.yaml marks them local_only: "
              f"no sandbox runs them): run these yourself{where}, after setting each {shell_var} to this machine's "
              "own value:")
        for c in local:
            print(f"  {c}")
        add_scope = "local" if a.scope == "project" else a.scope
        for server, var in unset_variables(h):
            print(f"  warning: {var} is not set in this shell. Set it before you run the {server} line: Claude Code "
                  f"stores the value the line gives it, an unset one as empty, and starts {server} with that even "
                  f"after you set {var}. To change it later, run `claude mcp remove --scope {add_scope} {server}` "
                  "and its line again.", file=sys.stderr)
    for x in skipped:
        print(f"  warning: local_only server skipped: {x}", file=sys.stderr)
    plugins = plugin_commands(h, a.scope)
    if plugins:
        print("Plugins: run these yourself:")
        for c in plugins:
            print(f"  {c}")
    overlay = work_copilot_commands(a.harness.resolve().parent.parent, h.name, src.commit, a.overlay_out)
    if overlay:
        if overlay.commands:
            note = f" {overlay.note}" if overlay.note else ""
            print(f"Work Copilot{note}: give it the company overlay's work site, knowledge space, Jira project and "
                  "room (one file feeds both; its doctor then names it):")
            for c in overlay.commands:
                print(f"  {c}")
            print(f"  {overlay.example}")
        if overlay.problem:
            print(f"  note: Work Copilot overlay: {overlay.problem}")
    m = read_manifest(base)
    changes = (any(x != "keep" for x, _ in p.files) or any(sp.settings is not None for sp in p.sfiles.values())
               or p.guide_import is not None or p.gitignore_add or p.exclude_change or m is None
               or m.get("channel") != src.channel or list(m.get("test_cmds") or []) != p.test_cmds)
    if not a.apply:
        print("dry run: nothing written; run again with --apply" if changes else "up to date")
        return 0
    apply_install(h, p, a.scope, src.channel)
    print(f"installed {h.name}@{src.channel} r{h.revision} into {base}" if changes else "up to date")
    dead = probe_hooks(base, a.scope, [r for sp in p.sfiles.values() for r in sp.records])
    for d in dead:
        print(f"error: {d}", file=sys.stderr)
    if any(d.startswith("hook did not run") for d in dead):
        print("installed, but Claude Code skips a hook that can't start: fix the interpreter or path, then run "
              "--check", file=sys.stderr)
    if any(d.startswith("guard's block") for d in dead):
        print("installed, but Claude Code reads only exit 2 as a guard's block: check the hook shell keeps the "
              "guard's exit code, then run --check", file=sys.stderr)
    return 1 if dead else 0


if __name__ == "__main__":
    sys.exit(main())
