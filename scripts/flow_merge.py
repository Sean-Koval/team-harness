#!/usr/bin/env python3
"""Checks for merging a team's written work flow into its org overlay, on the work machine (merge-team-flow skill).

    python3 scripts/flow_merge.py preflight              # is this checkout a private company copy with full history?
    python3 scripts/flow_merge.py status orgs/<org>      # is the overlay complete: valid, no placeholder, no open ask?
    python3 scripts/flow_merge.py dry-run orgs/<org> --work-key WORK-12 --title "WORK-12: add x" --issue-type Story

The `merge-team-flow` skill (.claude/skills/merge-team-flow/) does the reading and mapping with the person. This
script is the part that must not depend on judgement: it refuses a checkout whose push remote is the public
upstream, says what still blocks the overlay, and walks one hypothetical ticket through the gates with the same code
the work-system PR check runs. It reads files and git only (and `gh api` for a remote's visibility); it files,
sends and pushes nothing. The dry run prints drafts for a person to review and file.

Exit 0 when nothing blocks, 1 when something does, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "actions/work-system-pr"))

import check as pr_check  # noqa: E402  (the work-system PR check: the dry run judges gates with its code)
import skill_rules  # noqa: E402
import sync_shared  # noqa: E402
from doctor import ORG_PLACEHOLDERS  # noqa: E402  (the public example's values, one list for doctor and this)

# The public upstream. Company content never goes there, so no push remote of the private copy may point at it.
PUBLIC_UPSTREAM = re.compile(r"github\.com[:/]+sean-koval/team-harness(?:\.git)?/?$", re.IGNORECASE)
GITHUB_REMOTE = re.compile(r"github\.com[:/]+(?P<owner>[^/\s]+)/(?P<repo>[^/\s]+?)(?:\.git)?/?$", re.IGNORECASE)
# flow-map.md: a row is done when its Status is one of these; anything else (ask, open, blank) still needs the person.
DONE = {"mapped", "skill", "not encoded"}
ASK_MARK = re.compile(r"\bASK:", re.IGNORECASE)
TEMPLATE = re.compile(r"<[^<>|]+>")  # the template row's <...> cells
PLACEHOLDER_SKILL = ("(placeholder)", "Replace this file with your company's flow skill")
FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)

Runner = Callable[[list[str]], tuple[int, str]]


def run(cmd: list[str], cwd: Path = ROOT) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, str(e)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


# ---- preflight -----------------------------------------------------------------------------------------------------

def push_remotes(remote_v: str) -> dict[str, str]:
    """{remote: push URL} from `git remote -v`."""
    out = {}
    for line in remote_v.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[2] == "(push)":
            out[parts[0]] = parts[1]
    return out


def preflight(runner: Runner, *, visibility: bool = True) -> tuple[list[str], list[str]]:
    """(blocking problems, notes) for using this checkout as the company's private copy."""
    problems: list[str] = []
    notes: list[str] = []
    code, out = runner(["git", "rev-parse", "--is-shallow-repository"])
    if code != 0:
        return [f"not a git checkout ({out.strip()})"], notes
    if out.strip() == "true":
        problems.append("the checkout is shallow: the overlay's build pins commits of this repository, so it needs "
                        "full history (`git fetch --unshallow`)")
    code, out = runner(["git", "remote", "-v"])
    remotes = push_remotes(out if code == 0 else "")
    for name, url in sorted(remotes.items()):
        if PUBLIC_UPSTREAM.search(url):
            problems.append(f"remote {name!r} pushes to the public upstream ({url}). Company content must never go "
                            f"there: make it fetch-only (`git remote set-url --push {name} DISABLED`), or work in "
                            "the company's private copy")
            continue
        m = GITHUB_REMOTE.search(url)
        if not (visibility and m):
            continue
        code, vis = runner(["gh", "api", f"repos/{m['owner']}/{m['repo']}", "--jq", ".private"])
        if code != 0:
            notes.append(f"could not read whether remote {name!r} ({url}) is private; check it by hand")
        elif vis.strip() == "false":
            problems.append(f"remote {name!r} ({url}) is a public repository; push company content only to a "
                            "private one")
    if not remotes:
        notes.append("no push remote: a laptop-only overlay (KAN-375's first step); nothing can be pushed by mistake")
    code, out = runner(["git", "status", "--porcelain"])
    if code == 0 and out.strip():
        notes.append("the working tree has uncommitted changes; start the merge on a clean branch")
    return problems, notes


# ---- status --------------------------------------------------------------------------------------------------------

def flow_map_rows(text: str) -> list[dict[str, str]]:
    """The rows of the first markdown table in flow-map.md whose header has a Status column."""
    rows: list[dict[str, str]] = []
    header: list[str] | None = None
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            if header and rows:
                break
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if header is None:
            if any(c.lower() == "status" for c in cells):
                header = [c.lower() for c in cells]
            continue
        if set("".join(cells)) <= set("-: "):
            continue
        rows.append(dict(zip(header, cells + [""] * (len(header) - len(cells)))))
    return rows


def _profile_keys(root: Path) -> set[str]:
    targets = yaml.safe_load((root / "shared/work-system/targets.yaml").read_text(encoding="utf-8"))
    prof = targets["harnesses"]["work-default"]["profile"]
    data = yaml.safe_load((root / "shared/work-system" / prof).read_text(encoding="utf-8")) or {}
    return set(data.get("params") or {})


def status(org_dir: Path, root: Path = ROOT) -> tuple[list[str], list[str]]:
    """(blocking problems, notes) for the overlay in `org_dir`."""
    problems: list[str] = []
    notes: list[str] = []
    rel = org_dir.resolve().relative_to(root.resolve()).as_posix() if org_dir.resolve().is_relative_to(
        root.resolve()) else str(org_dir)
    f = org_dir / "org.yaml"
    if not f.is_file():
        return [f"{rel}/org.yaml is missing: copy orgs/example-co/ to {rel}/ first"], notes
    text = f.read_text(encoding="utf-8")
    org = yaml.safe_load(text)
    problems += sync_shared.validate_org(org, f"{rel}/org.yaml", _profile_keys(root))
    if isinstance(org, dict):
        if org.get("name") != org_dir.name:
            problems.append(f"{rel}/org.yaml: name must be {org_dir.name!r}, the directory's name")
        if org.get("placeholder") is not False:
            problems.append(f"{rel}/org.yaml: placeholder is not false; set it once every flow-map row is done")
    left = [p for p in ORG_PLACEHOLDERS if p in text]
    if left:
        problems.append(f"{rel}/org.yaml still holds the example's values: {', '.join(left)}")
    if ASK_MARK.search(text):
        problems.append(f"{rel}/org.yaml has an open ASK: comment; get the answer and replace it")

    skills = org_dir / "skills"
    proc = skills / "org-process" / "SKILL.md"
    if not proc.is_file():
        problems.append(f"{rel}/skills/org-process/SKILL.md is missing")
    elif any(m in proc.read_text(encoding="utf-8") for m in PLACEHOLDER_SKILL):
        problems.append(f"{rel}/skills/org-process/SKILL.md is still the public placeholder")
    for skill in sorted(skills.glob("*/SKILL.md")) if skills.is_dir() else []:
        body = skill.read_text(encoding="utf-8")
        where = skill.relative_to(org_dir).as_posix()
        m = FRONTMATTER.match(body.replace("\r\n", "\n"))
        meta = yaml.safe_load(m.group(1)) if m else None
        if not isinstance(meta, dict) or meta.get("name") != skill.parent.name:
            problems.append(f"{rel}/{where}: frontmatter name must be {skill.parent.name!r}")
        for md in sorted(skill.parent.rglob("*.md")):
            t = md.read_text(encoding="utf-8")
            if (hit := skill_rules.ATLASSIAN_TOOL.search(t)):
                problems.append(f"{rel}/{md.relative_to(org_dir).as_posix()} names the tool {hit.group(0)!r}; "
                                "say what to do by role (the tracker, the wiki), not by tool name")
            if ASK_MARK.search(t):
                problems.append(f"{rel}/{md.relative_to(org_dir).as_posix()} has an open ASK:")

    fm = org_dir / "flow-map.md"
    if not fm.is_file():
        problems.append(f"{rel}/flow-map.md is missing: every step of the team's flow needs a row")
    else:
        rows = flow_map_rows(fm.read_text(encoding="utf-8"))
        if not rows:
            problems.append(f"{rel}/flow-map.md has no table with a Status column")
        for r in rows:
            st = r.get("status", "").strip().lower()
            step = r.get("step") or r.get("#") or "?"
            if st not in DONE:
                problems.append(f"flow-map: step {step!r} is {st or 'blank'!r}, not one of {sorted(DONE)}")
            elif TEMPLATE.search(" ".join(r.values())):
                problems.append(f"flow-map: step {step!r} still holds the template's <...> text")
            elif st != "not encoded" and not (r.get("lands in") or "").strip():
                problems.append(f"flow-map: step {step!r} says {st} but names no place under 'Lands in'")
        notes.append(f"flow-map: {len(rows)} steps, {sum(r.get('status', '').lower() in DONE for r in rows)} done")

    targets = yaml.safe_load((root / "shared/work-system/targets.yaml").read_text(encoding="utf-8"))
    if (targets["harnesses"]["work-default"].get("org") or "").rstrip("/") != rel:
        notes.append(f"shared/work-system/targets.yaml does not point work-default at {rel} yet")
    return problems, notes


# ---- dry run -------------------------------------------------------------------------------------------------------

def dry_run(org_path: Path, *, work_key: str, title: str, issue_type: str, labels: list[str], paths: list[str],
            base: str = "main", repo: str = "REPO", pr_url: str = "PR-URL") -> list[str]:
    """What the harness would do for one hypothetical ticket: the gates, with why each applies, and a draft of each
    approval ticket and of the review request. Text only: nothing is filed or sent."""
    org = pr_check.load_org(str(org_path / "org.yaml"))
    pr = {"title": title, "body": "", "html_url": pr_url, "labels": [{"name": x} for x in labels],
          "base": {"ref": base, "repo": {"html_url": ""}}}
    files = [{"filename": p} for p in paths]
    gates, _, _ = pr_check.check_gates(pr, files, org, work_key=work_key, work_labels=labels,
                                       work_issue_type=issue_type, allow_unverified=True)
    out = [f"# Dry run: {title}", ""]
    if org.get("placeholder"):
        out += ["This org is a placeholder (placeholder: true): agents file no approval ticket on it.", ""]
    out += ["## Gates at merge", "", *pr_check.gate_summary(gates), ""]
    summary = title.split(":", 1)[1].strip() if ":" in title else title
    fields = {"work_key": work_key, "pr_title": title, "pr_url": pr_url, "repo": repo}
    types = {t["id"]: t for t in org["ticket_types"]}
    reviewers = org.get("reviewers") or {}
    stages = {s["name"]: s for s in org.get("stages") or []}
    project = work_key.rsplit("-", 1)[0]
    out += ["## Drafts for a person to review (nothing is filed or sent)", ""]
    gate_lines = []
    for g in org["gates"]:
        hit, why = pr_check._applies(g.get("when", "always"), set(labels), files, labels, issue_type, project)
        if not hit:
            continue
        later = g.get("stage") in stages and not stages[g["stage"]].get("branches")
        when = f"at {g['stage']} (a later step)" if later else "before merge"
        who = (reviewers.get(g.get("approvers") or "") or {}).get("name") or g.get("approvers") or "?"
        if g.get("approved_on") == "work":
            out += [f"### {g['id']} ({when})", f"Approved on the work ticket {work_key} by {who}: link the PR there "
                    "and ask for the review as org-process says.", ""]
            continue
        t = types[g["ticket"]]
        title_line = t["summary"].format(**fields) if t.get("summary") else "(no summary template: see org-process)"
        by = "a person files it; the agent asks in the PR" if g["filed_by"] == "person" else "the agent files it"
        out += [f"### {g['id']} ({when}; {by})",
                f"- Ticket: {t['issue_type']} in {t['project']}" + (", one per repository" if g.get("scope") == "repo"
                                                                     else ""),
                f"- Summary: {title_line}",
                f"- Links: {', '.join(g.get('links') or []) or 'none'}",
                f"- Approvers: {who}" + ("; filed for the record, nothing waits on it"
                                          if g.get("needs_approval") is False else ""),
                f"- PR line: `{g['pr_line']}: <KEY>`",
                f"- Description: as org-process says for `{g['ticket']}`", ""]
        if not later:
            gate_lines.append(f"{g['pr_line']}: <KEY>")
    rr = org["review_request"]
    out += [f"### Review request (for {rr['room']}; a person posts it)", "", "```text",
            rr["template"].format(**fields, summary=summary, gate_lines="\n".join(gate_lines), risk="<risk>").rstrip(),
            "```"]
    return out


# ---- cli -----------------------------------------------------------------------------------------------------------

def _report(problems: list[str], notes: list[str], ok: str) -> int:
    for n in notes:
        print(f"note: {n}")
    for p in problems:
        print(f"fix: {p}")
    print(ok if not problems else f"{len(problems)} to fix")
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("preflight", help="is this checkout safe to hold company content?")
    p.add_argument("--no-visibility", action="store_true", help="skip asking GitHub whether each remote is private")
    s = sub.add_parser("status", help="what still blocks the overlay")
    s.add_argument("org", type=Path, help="the org directory, such as orgs/acme")
    d = sub.add_parser("dry-run", help="walk one hypothetical ticket through the gates and print the drafts")
    d.add_argument("org", type=Path)
    d.add_argument("--work-key", required=True, help="a work ticket key, such as WORK-12")
    d.add_argument("--title", help="the PR title (default: '<key>: dry run')")
    d.add_argument("--issue-type", default="Story", help="the work ticket's issue type")
    d.add_argument("--label", action="append", default=[], help="a label on the PR or work ticket (repeat)")
    d.add_argument("--path", action="append", default=[], help="a changed path (repeat)")
    d.add_argument("--base", default="main", help="the branch the PR merges into")
    d.add_argument("--repo", default="REPO", help="the repository's name")
    a = ap.parse_args(argv)
    if a.cmd == "preflight":
        return _report(*preflight(run, visibility=not a.no_visibility), "ok: this checkout can hold the overlay")
    org = a.org if a.org.is_absolute() else Path.cwd() / a.org
    if a.cmd == "status":
        return _report(*status(org), "ok: the overlay is complete; build it and run the dry run")
    try:
        lines = dry_run(org, work_key=a.work_key, title=a.title or f"{a.work_key}: dry run", issue_type=a.issue_type,
                        labels=a.label, paths=a.path, base=a.base, repo=a.repo)
    except (ValueError, KeyError, OSError) as e:
        print(f"fix: {e} (run `status` first)")
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
