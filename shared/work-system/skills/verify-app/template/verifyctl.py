"""Bring one app up, check it, record evidence and take it down again, as JSON an agent can read.

verifyctl.py --help lists the commands; verifyctl.py <command> --help explains one. Every command reads verify.json
beside this file (or --config) and prints one JSON object. --dry-run prints what a command would run instead.
Standard library only, so it runs before the app's own dependencies are installed.
"""
import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(path):
    cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    base = Path(path).resolve().parent
    cfg["cwd"] = str((base / cfg.get("cwd", ".")).resolve())
    cfg["state"] = base / cfg.get("state_dir", ".verify")
    cfg["url"] = cfg["base_url"].rstrip("/") + cfg.get("health_path", "/")
    return cfg


def out(ok, **fields):
    print(json.dumps({"ok": ok, **fields}, indent=2))
    return 0 if ok else 1


def run_all(cfg, key, dry):
    done = []
    for cmd in cfg.get(key, []):
        if not dry:
            r = subprocess.run(cmd, cwd=cfg["cwd"], capture_output=True, text=True)
            if r.returncode:
                raise RuntimeError(f"{key} step {cmd} exited {r.returncode}: {(r.stderr or r.stdout)[-400:]}")
        done.append(cmd)
    return done


def healthy(url, timeout=2.0):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status < 400, f"HTTP {r.status}"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}"
    except (urllib.error.URLError, OSError) as e:
        return False, str(getattr(e, "reason", e))


def log_tail(cfg):
    log = cfg["state"] / "app.log"
    return log.read_text(encoding="utf-8", errors="replace")[-800:] if log.exists() else ""


def pid_of(cfg):
    f = cfg["state"] / "app.pid"
    return int(f.read_text()) if f.exists() else None


def launch(cfg, dry):
    if dry:
        return out(True, dry_run=True, seed=cfg.get("seed", []), launch=cfg["launch"], cwd=cfg["cwd"], wait_for=cfg["url"])
    if healthy(cfg["url"])[0]:
        return out(False, error=f"something already answers at {cfg['url']}",
                   fix="run `verifyctl.py cleanup`, or stop whatever holds that port, then launch again")
    cfg["state"].mkdir(parents=True, exist_ok=True)
    seeded = run_all(cfg, "seed", dry)
    log = open(cfg["state"] / "app.log", "w", encoding="utf-8")
    extra = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    proc = subprocess.Popen(cfg["launch"], cwd=cfg["cwd"], stdout=log, stderr=subprocess.STDOUT, **extra)
    (cfg["state"] / "app.pid").write_text(str(proc.pid))
    deadline = time.monotonic() + cfg.get("start_timeout", 30)
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return out(False, error=f"the app exited with {proc.returncode} before it was healthy",
                       log=log_tail(cfg), fix="read the log above; fix the launch command in verify.json")
        if healthy(cfg["url"])[0]:
            return out(True, pid=proc.pid, url=cfg["base_url"], seeded=seeded, test_user=cfg.get("test_user"))
        time.sleep(0.2)
    return out(False, error=f"no healthy answer at {cfg['url']} after {cfg.get('start_timeout', 30)}s",
               log=log_tail(cfg), fix="run `verifyctl.py cleanup`, then raise start_timeout or fix health_path")


def doctor(cfg, dry):
    if dry:
        return out(True, dry_run=True, would_check=cfg["url"])
    ok, detail = healthy(cfg["url"])
    if ok:
        return out(True, url=cfg["url"], status=detail, pid=pid_of(cfg))
    return out(False, url=cfg["url"], error=f"the app is not healthy: {detail}", log=log_tail(cfg),
               fix="run `verifyctl.py launch` first; if it is running, read the log and the health_path in verify.json")


def evidence(cfg, dry):
    cmd = cfg.get("evidence", ["npx", "playwright", "test"])
    folder = HERE / cfg.get("evidence_dir", "evidence")
    if dry:
        return out(True, dry_run=True, evidence=cmd, folder=str(folder))
    env = {**os.environ, "BASE_URL": cfg["base_url"]}
    r = subprocess.run(cmd, cwd=HERE, env=env, shell=os.name == "nt", stdout=sys.stderr)  # stdout stays JSON
    files = sorted(str(p) for p in folder.rglob("*") if p.suffix in {".webm", ".zip", ".png"}) if folder.exists() else []
    return out(r.returncode == 0, exit_code=r.returncode, folder=str(folder), files=files,
               fix=None if r.returncode == 0 else "open the trace with `npx playwright show-trace <trace.zip>`")


def cleanup(cfg, dry):
    pid = pid_of(cfg)
    if dry:
        return out(True, dry_run=True, would_stop=pid, cleanup=cfg.get("cleanup", []))
    if pid:
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
            else:
                os.killpg(pid, signal.SIGTERM)
                for _ in range(50):
                    os.killpg(pid, 0)
                    time.sleep(0.1)
                os.killpg(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    cleaned = run_all(cfg, "cleanup", dry)
    shutil.rmtree(cfg["state"], ignore_errors=True)
    return out(True, stopped=pid, cleaned=cleaned)


def plan(cfg, dry):
    return out(True, steps=[
        {"step": "launch", "seed": cfg.get("seed", []), "run": cfg["launch"], "cwd": cfg["cwd"]},
        {"step": "doctor", "check": cfg["url"]},
        {"step": "evidence", "run": cfg.get("evidence", ["npx", "playwright", "test"])},
        {"step": "cleanup", "run": cfg.get("cleanup", [])}])


COMMANDS = {
    "launch": (launch, "Seed test data, start the app in the background and wait until health_path answers."),
    "doctor": (doctor, "Check the app answers health_path; on failure say what to do next."),
    "evidence": (evidence, "Run the recorded Playwright walkthrough; list the videos, traces and screenshots."),
    "cleanup": (cleanup, "Stop the app started by launch and run the cleanup commands. Safe to run twice."),
    "plan": (plan, "Print the four steps and their commands without running anything."),
}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", default=str(HERE / "verify.json"), help="verify.json to read (default: beside this file)")
    p.add_argument("--dry-run", action="store_true", help="print what would run, run nothing")
    sub = p.add_subparsers(dest="command", required=True)
    for name, (_, text) in COMMANDS.items():
        sub.add_parser(name, help=text, description=text)
    args = p.parse_args(argv)
    try:
        return COMMANDS[args.command][0](load(args.config), args.dry_run)
    except (OSError, KeyError, ValueError, RuntimeError) as e:
        return out(False, error=f"{type(e).__name__}: {e}", fix="check verify.json against the example in the skill")


if __name__ == "__main__":
    sys.exit(main())
