"""Run a repository's required checks and print one line per check, with the tail of each failure.

The checks come from the first of these that has any:

1. `--check NAME=COMMAND`, repeated;
2. `ai-dlc.toml`: `[checks.commands]`, only the names in `[checks].required` when it lists them, in that order;
3. the `## Verification` list in AGENTS.md (or CLAUDE.md), one line per check: `- lint: `ruff check src tests``.

Each command runs in the repository root through the platform's shell: /bin/sh on Linux and macOS, cmd.exe on
Windows (from Git Bash and PowerShell alike), so a command must be one that shell can run. Output is short:
`PASS name (3.1s)` or `FAIL name (exit 1, 3.1s)` followed by the last `--tail` lines of that check's output, then one
summary line.

Exit codes: 0 every check passed; 1 a check failed or timed out; 2 no checks to run, a bad argument or ai-dlc.toml,
or a refused check. A tripwire refuses, before anything runs, a check whose command runs the GitHub CLI or pushes:
checks build and test, the session does the rest. It is a tripwire for mistakes, not a security control: a command
can still reach GitHub in ways it does not see.
Standard library only, Python 3.10+.
"""

from __future__ import annotations

import argparse
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

HEADING = re.compile(r"^#{1,6}\s+Verification\s*$")
ANY_HEADING = re.compile(r"^#{1,6}\s")
ITEM = re.compile(r"^\s*[-*]\s+([A-Za-z0-9_.-]+):\s+`([^`]+)`\s*$")
# The tripwire: a check builds and tests; GitHub and pushes stay with the session, where the hook sees them.
REFUSED = re.compile(r"(?:^|[\s;&|(`])(?:gh(?:\.exe)?\s|git(?:\.exe)?\s+push\b)")
MAX_LINE = 200
ESCAPES = {"b": "\b", "t": "\t", "n": "\n", "f": "\f", "r": "\r", "e": "\x1b", '"': '"', "\\": "\\"}
BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")
BLANK = re.compile(r"[ \t]*")
HEX = re.compile(r"[0-9A-Fa-f]+")
SECTION = re.compile(r"^\[\s*([A-Za-z0-9_.-]+)\s*\]\s*(?:#.*)?$")


class ConfigError(Exception):
    pass


def _string(s: str, i: int) -> tuple[str, int] | None:
    """The TOML basic ("...") or literal ('...') string at s[i], and the index after it; None for anything else
    (a multi-line string, a bad escape)."""
    q = s[i:i + 1]
    if q not in ('"', "'") or s.startswith(q * 3, i):
        return None
    out, j = [], i + 1
    while j < len(s):
        c = s[j]
        if c == q:
            return "".join(out), j + 1
        if c == "\\" and q == '"':
            e = s[j + 1:j + 2]
            n = {"u": 4, "U": 8}.get(e, 0)
            digits = s[j + 2:j + 2 + n]
            if e in ESCAPES:
                out.append(ESCAPES[e])
            elif n and HEX.fullmatch(digits) and int(digits, 16) < 0x110000:
                out.append(chr(int(digits, 16)))
            else:
                return None
            j += 2 + n
            continue
        out.append(c)
        j += 1
    return None


def _ends(s: str, j: int) -> bool:
    """Nothing but blanks or a comment from s[j] on."""
    rest = s[j:].strip()
    return not rest or rest.startswith("#")


def _key(s: str) -> tuple[list[str], int] | None:
    """A key's dotted parts (bare or quoted) and the index after its `=`."""
    parts, j = [], 0
    while True:
        j = BLANK.match(s, j).end()
        quoted = _string(s, j)
        bare = BARE_KEY.match(s, j)
        if quoted:
            parts.append(quoted[0])
            j = quoted[1]
        elif bare:
            parts.append(bare.group())
            j = bare.end()
        else:
            return None
        j = BLANK.match(s, j).end()
        if s[j:j + 1] == "=":
            return parts, j + 1
        if s[j:j + 1] != ".":
            return None
        j += 1


def _array(lines: list[str], i: int, s: str) -> tuple[list[str], int] | None:
    """An array of strings starting at s (after `=`), perhaps over several lines: its items and the next line."""
    s = s.lstrip()
    if not s.startswith("["):
        return None
    items, pos = [], 1
    while True:
        while pos < len(s) and s[pos] in " \t,":
            pos += 1
        if pos >= len(s) or s[pos] == "#":
            if i >= len(lines):
                return None
            s, pos, i = lines[i], 0, i + 1
            continue
        if s[pos] == "]":
            return (items, i) if _ends(s, pos + 1) else None
        found = _string(s, pos)
        if not found:
            return None
        items.append(found[0])
        pos = found[1]


def _unreadable(n: int, line: str) -> ConfigError:
    return ConfigError(f"ai-dlc.toml line {n + 1}: {line!r} needs Python 3.11 or later to read; write [checks] "
                       "required as an array of strings and each [checks.commands] entry as name = \"command\"")


def _parse_toml_lines(text: str) -> tuple[dict[str, str], list[str] | None]:
    """[checks.commands] and [checks].required on Python 3.10, which has no tomllib. It reads plain tables, string
    values and an array of strings; anything else about checks (an inline or dotted table, a multi-line string) is a
    ConfigError naming the line, never a guess."""
    lines = text.splitlines()
    section, commands, required, i = "", {}, None, 0
    while i < len(lines):
        n, line = i, lines[i].strip()
        i += 1
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            m = SECTION.match(line)
            section = m.group(1) if m else "?"
            if (not m and "checks" in line) or (section.startswith("checks.") and section != "checks.commands"):
                raise _unreadable(n, line)
            continue
        key = _key(line)
        if section not in ("", "checks", "checks.commands") or (section == "" and (not key or key[0][0] != "checks")):
            continue
        if not key or section == "" or len(key[0]) > 1 or (section == "checks" and key[0][0] == "commands"):
            raise _unreadable(n, line)
        parts, j = key
        if section == "checks" and parts[0] == "required":
            found = _array(lines, i, line[j:])
            if found is None:
                raise _unreadable(n, line)
            required, i = found
        elif section == "checks.commands":
            value = line[j:].lstrip()
            found = _string(value, 0)
            if not found or not _ends(value, found[1]):
                raise _unreadable(n, line)
            commands[parts[0]] = found[0]
    return commands, required


def ai_dlc_checks(root: Path) -> list[tuple[str, str]]:
    """The (name, command) pairs of ai-dlc.toml's [checks.commands], the required ones when [checks] names them."""
    path = root / "ai-dlc.toml"
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        import tomllib
    except ImportError:
        commands, required = _parse_toml_lines(text)
    else:
        try:
            checks = tomllib.loads(text).get("checks") or {}
        except ValueError as e:
            raise ConfigError(f"ai-dlc.toml: {e}") from e
        commands = {k: v for k, v in (checks.get("commands") or {}).items() if isinstance(v, str)}
        required = checks.get("required") if isinstance(checks.get("required"), list) else None
    if not required:
        return list(commands.items())
    missing = [n for n in required if n not in commands]
    if missing:
        raise ConfigError(f"ai-dlc.toml: required check {', '.join(missing)} has no command in [checks.commands]")
    return [(n, commands[n]) for n in required]


def verification_list(root: Path) -> list[tuple[str, str]]:
    """The (name, command) pairs under the first `Verification` heading of AGENTS.md, else CLAUDE.md."""
    for name in ("AGENTS.md", "CLAUDE.md"):
        path = root / name
        if not path.is_file():
            continue
        checks: list[tuple[str, str]] = []
        inside = False
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if HEADING.match(line):
                inside = True
                continue
            if inside and ANY_HEADING.match(line):
                break
            m = ITEM.match(line) if inside else None
            if m:
                checks.append((m.group(1), m.group(2).strip()))
        if checks:
            return checks
    return []


def tail(output: str, lines: int) -> list[str]:
    """The last `lines` non-empty lines, each cut to MAX_LINE characters."""
    kept = [ln.rstrip() for ln in output.splitlines() if ln.strip()][-lines:] if lines > 0 else []
    return [ln if len(ln) <= MAX_LINE else ln[:MAX_LINE - 3] + "..." for ln in kept]


def run_one(command: str, root: Path, timeout: float) -> tuple[int | None, str, float]:
    """(exit code or None on timeout, combined output, seconds). On a timeout the whole process tree is stopped."""
    start = time.monotonic()
    group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    proc = subprocess.Popen(command, shell=True, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, **group)
    try:
        raw, _ = proc.communicate(timeout=timeout)
        code: int | None = proc.returncode
    except subprocess.TimeoutExpired:
        stop_tree(proc)
        raw, _ = proc.communicate()
        code = None
    return code, raw.decode("utf-8", errors="replace"), time.monotonic() - start


def stop_tree(proc: subprocess.Popen) -> None:
    """Stop a check and everything it started, so a hung child cannot hold the output open."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, check=False)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()


def parse_check(value: str) -> tuple[str, str]:
    name, sep, command = value.partition("=")
    if not sep or not name.strip() or not command.strip():
        raise argparse.ArgumentTypeError(f"expected NAME=COMMAND, got {value!r}")
    return name.strip(), command.strip()


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="repository root (default: here)")
    parser.add_argument("--check", type=parse_check, action="append", default=[], metavar="NAME=COMMAND",
                        help="a check to run instead of ai-dlc.toml or the Verification list (repeatable)")
    parser.add_argument("--only", action="append", default=[], metavar="NAME", help="run only these checks")
    parser.add_argument("--tail", type=int, default=20, help="lines of a failing check's output to print (20)")
    parser.add_argument("--timeout", type=float, default=1800, help="seconds before a check is stopped (1800)")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    try:
        checks = args.check or ai_dlc_checks(root) or verification_list(root)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    if not checks:
        print(f"no checks: {root} has no ai-dlc.toml [checks.commands] and no Verification list in AGENTS.md or "
              "CLAUDE.md; pass --check NAME=COMMAND", file=sys.stderr)
        return 2
    if args.only:
        unknown = sorted(set(args.only) - {n for n, _ in checks})
        if unknown:
            print(f"unknown check: {', '.join(unknown)} (have: {', '.join(n for n, _ in checks)})", file=sys.stderr)
            return 2
        checks = [(n, c) for n, c in checks if n in args.only]

    refused = [n for n, c in checks if REFUSED.search(c)]
    for name in refused:
        print(f"REFUSED {name}: a check builds and tests; it does not run the GitHub CLI or push")
    if refused:
        return 2

    failed = 0
    for name, command in checks:
        code, output, secs = run_one(command, root, args.timeout)
        if code == 0:
            print(f"PASS {name} ({secs:.1f}s)")
            continue
        failed += 1
        why = f"timed out after {args.timeout:g}s" if code is None else f"exit {code}, {secs:.1f}s"
        print(f"FAIL {name} ({why})")
        for line in tail(output, args.tail):
            print(f"  {line}")
    print(f"{len(checks) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
