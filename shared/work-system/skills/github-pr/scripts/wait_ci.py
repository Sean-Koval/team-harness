"""Wait for a pull request's CI and print one line per check, with the log tail of each failed job.

One blocking call instead of polling by hand. It reads the checks with the GitHub CLI (`gh pr checks --json`) every
`--interval` seconds until none is pending, a check fails (unless `--all`) or `--timeout` passes. For a failed
GitHub Actions job it prints the last `--tail` lines of the failed steps' log (`gh run view --job --log-failed`).
It only reads: it never changes, approves or lands a PR, and never re-runs a check.

    python wait_ci.py            # the PR of the current branch
    python wait_ci.py 42 --repo owner/name --timeout 900

Exit codes: 0 every check passed or was skipped; 1 a check failed or was cancelled; 2 timed out with checks still
pending, or no checks were reported; 3 the GitHub CLI failed (not installed, not signed in, no PR).
Standard library only, Python 3.10+; runs the same from Git Bash, PowerShell and a POSIX shell.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time

FIELDS = "name,state,bucket,link,workflow"
JOB_LINK = re.compile(r"/actions/runs/(\d+)/job/(\d+)")
LOG_PREFIX = re.compile(r"^[^\t]*\t[^\t]*\t(?:﻿)?(?:\d{4}-\d\d-\d\dT[\d:.]+Z ?)?")
NO_CHECKS = "no checks reported"
NO_CHECKS_GRACE = 120  # seconds a new PR may show no checks before that counts as an answer
CALL_TIMEOUT = 120
MAX_LINE = 200
LABEL = {"pass": "PASS", "fail": "FAIL", "cancel": "CANCELLED", "skipping": "SKIPPED", "pending": "PENDING"}


class GhError(Exception):
    pass


def gh(cli: str, args: list[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([cli, *args], capture_output=True, encoding="utf-8", errors="replace",
                              stdin=subprocess.DEVNULL, timeout=CALL_TIMEOUT, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GhError(f"the GitHub CLI did not run: {e}") from e


def read_checks(cli: str, target: list[str]) -> list[dict] | None:
    """The PR's checks, or None while GitHub reports none. gh exits non-zero while checks pend or fail, so the
    output decides, not the exit code."""
    r = gh(cli, ["pr", "checks", *target, "--json", FIELDS])
    try:
        checks = json.loads(r.stdout)
    except ValueError:
        checks = None
    if isinstance(checks, list):
        return checks
    if NO_CHECKS in (r.stderr or "").lower():
        return None
    raise GhError((r.stderr or r.stdout or f"exit {r.returncode}").strip().splitlines()[-1])


def log_tail(cli: str, repo: list[str], link: str, lines: int) -> list[str]:
    """The last lines of a failed Actions job's failed steps, without gh's job, step and timestamp columns."""
    m = JOB_LINK.search(link or "")
    if not m or lines <= 0:
        return []
    r = gh(cli, ["run", "view", "--job", m.group(2), "--log-failed", *repo])
    if r.returncode != 0:
        why = ((r.stderr or "").strip().splitlines() or [f"exit {r.returncode}"])[-1]
        return [f"(log not available: {why})"[:MAX_LINE]]
    kept = [LOG_PREFIX.sub("", ln).rstrip() for ln in r.stdout.splitlines()]
    kept = [ln for ln in kept if ln.strip()][-lines:]
    return [ln if len(ln) <= MAX_LINE else ln[:MAX_LINE - 3] + "..." for ln in kept]


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("pr", nargs="?", help="PR number, URL or branch (default: the current branch's PR)")
    parser.add_argument("--repo", "-R", help="OWNER/REPO, when not run inside the repository")
    parser.add_argument("--timeout", type=float, default=1800, help="seconds to wait in all (1800)")
    parser.add_argument("--interval", type=float, default=30, help="seconds between reads (30)")
    parser.add_argument("--tail", type=int, default=30, help="log lines to print per failed job (30)")
    parser.add_argument("--all", action="store_true", help="wait for every check even after one fails")
    parser.add_argument("--required", action="store_true", help="only the checks the branch requires")
    args = parser.parse_args(argv)

    cli = shutil.which("gh")
    if not cli:
        print("the GitHub CLI (gh) is not on PATH", file=sys.stderr)
        return 3
    repo = ["--repo", args.repo] if args.repo else []
    target = ([args.pr] if args.pr else []) + repo + (["--required"] if args.required else [])
    start = time.monotonic()
    deadline = start + args.timeout
    try:
        while True:
            checks = read_checks(cli, target)
            buckets = [c.get("bucket") or "pending" for c in checks or []]
            failed = any(b in ("fail", "cancel") for b in buckets)
            done = checks is not None and "pending" not in buckets
            now = time.monotonic()
            if done or (failed and not args.all):
                break
            if checks is None and now - start >= min(NO_CHECKS_GRACE, args.timeout):
                print(f"no checks reported after {now - start:.0f}s")
                return 2
            if now >= deadline:
                break
            time.sleep(max(0.0, min(args.interval, deadline - now)))
        for c in sorted(checks, key=lambda c: (c.get("bucket") != "fail", c.get("name") or "")):
            bucket = c.get("bucket") or "pending"
            name = " / ".join(x for x in (c.get("workflow"), c.get("name")) if x)
            if bucket in ("fail", "cancel"):
                print(f"{LABEL[bucket]} {name}  {c.get('link') or ''}".rstrip())
                for line in log_tail(cli, repo, c.get("link") or "", args.tail) if bucket == "fail" else []:
                    print(f"  {line}")
            else:
                print(f"{LABEL.get(bucket, bucket.upper())} {name}")
    except GhError as e:
        print(f"gh failed: {e}", file=sys.stderr)
        return 3
    count = {b: buckets.count(b) for b in LABEL}
    waited = time.monotonic() - start
    print(f"{count['pass']} passed, {count['fail'] + count['cancel']} failed, {count['pending']} pending, "
          f"{count['skipping']} skipped ({waited:.0f}s)")
    if count["fail"] or count["cancel"]:
        return 1
    if count["pending"]:
        print(f"timed out after {args.timeout:g}s with checks pending")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
