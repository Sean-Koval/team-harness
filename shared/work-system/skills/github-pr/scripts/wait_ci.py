"""Wait for a pull request's CI and print one line per check, with the log tail of each failed job.

One blocking call instead of polling by hand. It reads the checks with the GitHub CLI (`gh pr checks --json`) until
none is pending, a check fails (unless `--all`) or `--timeout` passes. It waits `--interval` seconds (10) after the
first read, half as long again after each read after that, never more than 90 seconds and never past the timeout.
For a failed GitHub Actions job it prints the last `--tail` lines of the failed steps' log (`gh run view --job
--log-failed`), or of the job's whole log from the read-only jobs logs endpoint while the run is still going.
It only reads: it never changes, approves or lands a PR, and never re-runs a check.

    python wait_ci.py            # the PR of the current branch
    python wait_ci.py 42 --repo owner/name --timeout 900

Exit codes: 0 every check passed or was skipped; 1 a check failed or was cancelled; 2 timed out with checks still
pending, or no checks were reported; 3 the GitHub CLI failed (not installed, not signed in, no PR, no answer).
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
JOB_LINK = re.compile(r"^https?://([^/]+)/([^/]+)/([^/]+)/actions/runs/\d+/job/(\d+)")
STEP_COLUMNS = re.compile(r"^[^\t]*\t[^\t]*\t")
TIMESTAMP = re.compile(r"^﻿?\d{4}-\d\d-\d\dT[\d:.]+Z ?")
NO_CHECKS = "no checks reported"
NO_CHECKS_GRACE = 120  # seconds a new PR may show no checks before that counts as the answer
CALL_TIMEOUT = 120
MIN_CALL = 30  # a read at or past the deadline still gets this long, so the last answer is not lost to a 1s limit
BACKOFF = 1.5
MAX_WAIT = 90
MAX_LINE = 200
LABEL = {"pass": "PASS", "fail": "FAIL", "cancel": "CANCELLED", "skipping": "SKIPPED", "pending": "PENDING"}


class GhError(Exception):
    pass


class Gh:
    """The GitHub CLI, each call given the time left before the deadline, at least MIN_CALL and at most CALL_TIMEOUT
    seconds."""

    def __init__(self, cli: str, deadline: float):
        self.cli, self.deadline = cli, deadline

    def __call__(self, args: list[str]) -> subprocess.CompletedProcess:
        limit = min(CALL_TIMEOUT, max(MIN_CALL, self.deadline - time.monotonic()))
        try:
            return subprocess.run([self.cli, *args], capture_output=True, encoding="utf-8", errors="replace",
                                  stdin=subprocess.DEVNULL, timeout=limit, check=False)
        except subprocess.TimeoutExpired as e:
            raise GhError(f"the GitHub CLI did not answer within {limit:.0f}s") from e
        except OSError as e:
            raise GhError(f"the GitHub CLI did not run: {e}") from e


def read_checks(gh: Gh, target: list[str]) -> list[dict] | None:
    """The PR's checks, or None while GitHub reports none (an empty list included). gh exits non-zero while checks
    pend or fail, so the output decides, not the exit code."""
    r = gh(["pr", "checks", *target, "--json", FIELDS])
    try:
        checks = json.loads(r.stdout)
    except ValueError:
        checks = None
    if isinstance(checks, list):
        return checks or None
    if NO_CHECKS in (r.stderr or "").lower():
        return None
    raise GhError((r.stderr or r.stdout or f"exit {r.returncode}").strip().splitlines()[-1])


def log_tail(gh: Gh, repo: list[str], link: str, lines: int) -> list[str]:
    """The last lines of a failed Actions job's log, without gh's job and step columns and the timestamps. The failed
    steps' log comes only once the whole run has finished; until then, the job's own log from the API."""
    m = JOB_LINK.search(link or "")
    if not m or lines <= 0:
        return []
    try:
        text = _job_log(gh, repo, *m.groups())
    except GhError as e:
        return [f"(log not available: {e})"[:MAX_LINE]]
    if isinstance(text, str):
        return [f"(log not available: {text})"[:MAX_LINE]]
    kept = [TIMESTAMP.sub("", ln).rstrip() for ln in text]
    kept = [ln for ln in kept if ln.strip()][-lines:]
    return [ln if len(ln) <= MAX_LINE else ln[:MAX_LINE - 3] + "..." for ln in kept]


def _job_log(gh: Gh, repo: list[str], host: str, owner: str, name: str, job: str) -> list[str] | str:
    """The job's log lines, or why there are none."""
    r = gh(["run", "view", "--job", job, "--log-failed", *(repo or ["--repo", f"{owner}/{name}"])])
    text = [STEP_COLUMNS.sub("", ln) for ln in r.stdout.splitlines()] if r.returncode == 0 else []
    if not text:
        api = gh(["api", f"repos/{owner}/{name}/actions/jobs/{job}/logs",
                  *(["--hostname", host] if host != "github.com" else [])])
        if api.returncode != 0:
            return ((api.stderr or r.stderr or "").strip().splitlines() or [f"exit {api.returncode}"])[-1]
        text = api.stdout.splitlines()
    return text


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("pr", nargs="?", help="PR number, URL or branch (default: the current branch's PR)")
    parser.add_argument("--repo", "-R", help="OWNER/REPO, when not run inside the repository")
    parser.add_argument("--timeout", type=float, default=1800, help="seconds to wait in all (1800)")
    parser.add_argument("--interval", type=float, default=10,
                        help=f"seconds before the second read (10); each wait is {BACKOFF}x the last, up to {MAX_WAIT}")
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
    gh = Gh(cli, deadline)
    wait = max(0.0, args.interval)
    try:
        while True:
            checks = read_checks(gh, target)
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
            time.sleep(min(wait, deadline - now))
            wait = min(wait * BACKOFF, MAX_WAIT)
        for c in sorted(checks, key=lambda c: (c.get("bucket") != "fail", c.get("name") or "")):
            bucket = c.get("bucket") or "pending"
            name = " / ".join(x for x in (c.get("workflow"), c.get("name")) if x)
            if bucket in ("fail", "cancel"):
                print(f"{LABEL[bucket]} {name}  {c.get('link') or ''}".rstrip())
                for line in log_tail(gh, repo, c.get("link") or "", args.tail) if bucket == "fail" else []:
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
