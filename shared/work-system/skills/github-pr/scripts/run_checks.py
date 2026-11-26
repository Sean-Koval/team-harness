"""Run a repository's required checks and print one line per check, with the tail of each failure.

The checks come from the `## Verification` list in the repository's AGENTS.md (or CLAUDE.md), one line per check:

    - lint: `ruff check src tests`

or from `--check NAME=COMMAND`, repeated. Each command runs in the repository root through the platform's shell, so
it works the same from Git Bash, PowerShell and a POSIX shell. Output is short: `PASS name (3.1s)` or
`FAIL name (exit 1, 3.1s)` followed by the last `--tail` lines of that check's output, then one summary line.

Exit codes: 0 every check passed; 1 a check failed or timed out; 2 no checks to run, or a bad argument.
A check whose command runs the GitHub CLI or pushes is refused: checks build and test, the session does the rest.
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
# A check builds and tests; it never talks to GitHub or pushes. Those stay with the session, where the hook sees them.
REFUSED = re.compile(r"(?:^|[\s;&|(`])(?:gh(?:\.exe)?\s|git(?:\.exe)?\s+push\b)")
MAX_LINE = 200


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
                        help="a check to run instead of the Verification list (repeatable)")
    parser.add_argument("--only", action="append", default=[], metavar="NAME", help="run only these checks")
    parser.add_argument("--tail", type=int, default=20, help="lines of a failing check's output to print (20)")
    parser.add_argument("--timeout", type=float, default=1800, help="seconds before a check is stopped (1800)")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    checks = args.check or verification_list(root)
    if not checks:
        print(f"no checks: {root} has no Verification list in AGENTS.md or CLAUDE.md; pass --check NAME=COMMAND",
              file=sys.stderr)
        return 2
    if args.only:
        unknown = sorted(set(args.only) - {n for n, _ in checks})
        if unknown:
            print(f"unknown check: {', '.join(unknown)} (have: {', '.join(n for n, _ in checks)})", file=sys.stderr)
            return 2
        checks = [(n, c) for n, c in checks if n in args.only]

    failed = 0
    for name, command in checks:
        if REFUSED.search(command):
            failed += 1
            print(f"FAIL {name} (refused: a check builds and tests; it does not reach GitHub)")
            continue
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
