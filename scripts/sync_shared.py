#!/usr/bin/env python3
"""Render the shared work-system layer into every harness that carries it, or check that it is in sync.

`shared/work-system/` is the one place the work-system skills and hook are edited. `targets.yaml` names the
harnesses, the pieces each one carries, and each harness's profile (`profiles/<harness>.yaml`). A shared file may hold
`{{name}}` placeholders; the profile's `params` fill them, so nothing person- or company-specific lives in a shared
file and each harness gets concrete text. For each target harness this:

- renders `shared/work-system/skills/<name>/` into `harnesses/<h>/skills/<name>/` (the whole directory), for every
  shared skill directory (a new one needs no edit to targets.yaml) plus the harness's own `skills:` from targets.yaml;
- renders the hook into `harnesses/<h>/native/claude-code/hooks/`, and each shared or harness-specific
  `session_hooks:` entry beside it, with the entry's `data:` files (such as a price table) copied there too;
- renders `guide_fragment:` into the harness's `CLAUDE.md` (and `AGENTS.md`, its copy), between the markers FRAGMENT_BEGIN and FRAGMENT_END (a
  write appends the block when the markers are missing); the rest of the guide is the harness's own;
- renders `env_example:` into `harnesses/<h>/.env.example`, the session's environment contract (names only);
- renders each `agents:` file (a Claude Code subagent, `<stage>.md`) into `harnesses/<h>/native/claude-code/agents/`,
  its `model:` filled from the profile's `model_*` tiers and its `tools:` allowlist's MCP servers from the profile's
  `mcp_bindings` (`{{stage_mcp_tools}}`), so the lock pins them with the other native files, and deletes any other
  `.md` there that the harness does not declare as its own (`own_agents:`);
- deletes any `harnesses/<h>/skills/<name>/` that it does not produce and that the harness does not declare as its
  own (`own_skills:` in targets.yaml), so an org skill that is removed or renamed does not linger and get re-pinned;
- checks that the harness's `native/claude-code/settings.json` registers the hook on PreToolUse for Bash and MCP
  tools, and each session hook on its event (it never edits settings.json: that file is the harness's own);
- with an org, renders the regex that finds an approval ticket into `flightdeck/specs/<h>.yaml`, on each line that
  ends with SPEC_MARK, from the org's approval summaries (KAN-353), so the behavior specs match the org's wording.

A harness may also name a company's org overlay (`org: orgs/<org>` in targets.yaml). Its `org.yaml`
(`team-harness.org/v1`) is validated; its `params` may set only `tracker`, `artifact_check_repo` and the `kb_*` keys,
and win over the profile's for those (the merge rule, the wall and the rest stay the profile's); it fills the generated
placeholders `{{org_status}}`, `{{org_ticket_types}}`, `{{org_gates}}` and `{{org_review_request}}` (markdown); and
each of its `skills/<name>/` (at least `org-process`, the company's own flow skill) is copied into the harness's
skills verbatim, never rendered, so a company document may hold `{{ }}` freely. suite-default never takes an org: that
is the work/home wall.

A placeholder the profile does not fill is an error, never an empty string.

    python scripts/sync_shared.py            # write the copies
    python scripts/sync_shared.py --check    # CI: exit 1 when a copy differs, a skill copy is left over, a
                                             # placeholder is unfilled, a hook is not registered, an org is
                                             # invalid, or suite-default names an org

After a write, re-pin each changed harness (`python scripts/relock.py harnesses/<h> --write`) and re-render its
environments (`python scripts/render_envs.py harnesses/<h>`).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import string
import subprocess
import sys
from functools import cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SHARED = ROOT / "shared" / "work-system"
PLACEHOLDER = re.compile(r"\{\{\s*([a-z_][a-z0-9_]*)\s*\}\}")

# The artifact check's files (KAN-517): a scaffolded repository calls the reusable workflow and runs the check at the
# last commit that changed any of them, filled into {{artifact_check_sha}} at build time (KAN-559), so no PR commits
# the pin and it moves only when the check does.
SCAFFOLD_CI = "skills/scaffold-artifact/templates/mcp-server/.github/workflows/ci.yml"
COMMITTED_PIN = re.compile(r"/\.github/workflows/artifact-check\.yml@([0-9a-f]{40})$", re.M)
UNPINNED = "unpinned"  # no full history: scaffold.py leaves the job out rather than pin a guess
ARTIFACT_CHECK_PATHS = (".github/workflows/artifact-check.yml", "actions/artifact-check",
                        "shared/work-system/hooks/usage_session_end.py", "shared/work-system/hooks/prices.json")


@cache
def artifact_check_sha(root: Path = ROOT) -> str | None:
    """The last commit in `root`'s history that changed the artifact check, or None when it has no full history to
    read it from (not a git checkout, or a shallow clone, where the answer would depend on the depth)."""
    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True,
                              timeout=60).stdout.strip()
    if not (root / ".git").exists():  # a copy with no history of its own: never read an enclosing repository's
        return None
    try:
        if git("rev-parse", "--is-shallow-repository") != "false":
            return None
        sha = git("log", "-1", "--format=%H", "--", *ARTIFACT_CHECK_PATHS)
    except (OSError, subprocess.SubprocessError):
        return None
    return sha if re.fullmatch(r"[0-9a-f]{40}", sha) else None


def committed_pin(harness_dir: Path) -> str | None:
    """The pin in the harness's checked-out scaffold copy (on main, the committed build): a shallow build keeps it
    rather than guess or fail."""
    try:
        m = COMMITTED_PIN.search((harness_dir / SCAFFOLD_CI).read_text(encoding="utf-8"))
    except OSError:
        return None
    return m[1] if m else None


# The work/home wall: these harnesses never carry a company's org overlay.
NO_ORG = frozenset({"suite-default"})
ORG_SCHEMA_V1 = "team-harness.org/v1"
ORG_SCHEMA = "team-harness.org/v2"  # v2 adds review teams, stages and the v2 gate keys; v1 files still validate
ORG_SCHEMAS = {ORG_SCHEMA_V1, ORG_SCHEMA}
ORG_KEYS_V1 = {"schema", "name", "placeholder", "params", "ticket_types", "gates", "review_request"}
ORG_KEYS = ORG_KEYS_V1 | {"reviewers", "stages"}
TICKET_KEYS = {"id", "project", "issue_type", "role", "summary"}
GATE_KEYS_V1 = {"id", "ticket", "when", "pr_line", "links", "filed_by", "approved_statuses"}
GATE_KEYS = GATE_KEYS_V1 | {"approved_on", "approvers", "needs_approval", "github_review", "scope", "stage", "approved_field"}
WHEN_KEYS_V1 = {"paths", "labels"}
WHEN_KEYS = WHEN_KEYS_V1 | {"issue_types", "projects"}  # the work ticket's issue type and project
# approved_on: ticket, a separate approval ticket; work, recorded on the work ticket. (Not `on:`, which YAML reads as
# the boolean true.)
GATE_ON = {"ticket", "work"}
SCOPES = {"pr", "repo"}  # repo: one approval ticket for the repository, reused across PRs
REVIEWER_KEYS = {"name", "github_team"}
STAGE_KEYS = {"name", "branches"}
REVIEWER_ID = re.compile(r"^[a-z][a-z0-9-]*$")
GITHUB_TEAM = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9][A-Za-z0-9_.-]*$")  # org/team-slug
JIRA_FIELD = re.compile(r"^(customfield_[0-9]+|[a-z][A-Za-z0-9]*)$")
REVIEW_KEYS = {"room", "template"}
ROLES = {"work", "approval"}
LINKS = {"pr", "work", "repo"}
FILED_BY = {"agent", "person"}
SUMMARY_FIELDS = {"work_key", "pr_title", "pr_url", "repo"}
TEMPLATE_FIELDS = SUMMARY_FIELDS | {"summary", "gate_lines", "risk"}
RESERVED_PR_LINES = {"jira", "docs", "decision"}  # the PR check's own lines
# What an org may override: where tickets and pages go. The merge rule, the wall, the approval steps and the rest are
# the harness profile's, so a company fork cannot turn on merging or drop the wall from org.yaml.
ORG_PARAMS = frozenset({"tracker", "artifact_check_repo"})  # artifact_check_repo: the company's own copy
ORG_PARAM_PREFIXES = ("kb_",)
PR_LINE = re.compile(r"^[A-Za-z][A-Za-z0-9 _-]*$")


# A behavior spec's line whose regex is the org's approval summaries' (KAN-353): `where: {input: {regex: "..."}}`
# followed by this comment. Only the quoted regex is rendered; the rest of the spec file is the harness's own.
SPEC_MARK = "# the org's approval summaries: scripts/sync_shared.py"
SPEC_LINE = re.compile(r'^(?P<head>\s*where: \{input: \{regex: )"(?:[^"\\]|\\.)*"(?P<tail>\}\}\s*'
                       + re.escape(SPEC_MARK) + r')$', re.MULTILINE)
NEVER = "a^"  # a regex no input matches: an org without a fixed summary prefix files nothing the specs can see

FRAGMENT_BEGIN = "<!-- BEGIN shared/work-system/{name}: rendered by scripts/sync_shared.py; edit it there -->"
FRAGMENT_END = "<!-- END shared/work-system/{name} -->"


def with_fragment(guide: str, name: str, fragment: str) -> str | None:
    """`guide` with the block between the fragment's markers replaced by `fragment` (appended when there are no
    markers); None when the markers are broken (one without the other, or out of order)."""
    begin, end = FRAGMENT_BEGIN.format(name=name), FRAGMENT_END.format(name=name)
    block = f"{begin}\n{fragment.strip()}\n{end}\n"
    i, j = guide.find(begin), guide.find(end)
    if i < 0 and j < 0:
        return guide.rstrip("\n") + "\n\n" + block
    if i < 0 or j < i:
        return None
    return guide[:i] + block + guide[j + len(end):].removeprefix("\n")


def _files(d: Path) -> dict[str, bytes]:
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file()}


def render(data: bytes, params: dict[str, str], where: str, problems: list[str]) -> bytes:
    """`data` with every {{name}} replaced by params[name]; an unfilled name is recorded in `problems`."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data

    def sub(m: re.Match) -> str:
        name = m.group(1)
        if name not in params:
            hint = " (it needs an org: in targets.yaml)" if name.startswith("org_") else ""
            problems.append(f"{where}: placeholder {{{{{name}}}}} is not in the profile{hint}")
            return m.group(0)
        return str(params[name]).strip()

    return PLACEHOLDER.sub(sub, text).encode("utf-8")


def _profile(shared: Path, h: str, entry: dict, problems: list[str]) -> dict[str, str]:
    path = entry.get("profile")
    if not path:
        problems.append(f"{h}: targets.yaml names no profile")
        return {}
    try:
        return (yaml.safe_load((shared / path).read_text(encoding="utf-8")) or {}).get("params") or {}
    except (OSError, yaml.YAMLError) as e:
        problems.append(f"{h}: cannot read {path}: {e}")
        return {}


def _json_params(h: str, params: dict) -> list[str]:
    """The hook reads `mcp_bindings` (role -> list of server names) and `wiki_write_allow` (list of site and space
    pairs) as JSON; a value it cannot read makes it refuse every MCP call, so a bad one is caught here first."""
    out = []
    for name, ok in (("mcp_bindings", lambda d: isinstance(d, dict) and all(
                          isinstance(v, list) and all(isinstance(s, str) for s in v) for v in d.values())),
                     ("wiki_write_allow", lambda d: isinstance(d, list) and all(
                          isinstance(e, dict) and e.get("site") and e.get("space") for e in d))):
        if name not in params:
            continue
        try:
            good = ok(json.loads(str(params[name])))
        except ValueError:
            good = False
        if not good:
            out.append(f"{h}: params.{name} is not valid JSON of the shape the work-system hook reads")
    return out


STAGE_READ_ROLES = ("tracker", "wiki", "ai-dlc")


def stage_mcp_tools(params: dict) -> str:
    """The generated `{{stage_mcp_tools}}` (KAN-544): the MCP part of the stage subagents' `tools:` allowlist, one
    `mcp__<server>__*` for each server the profile binds as tracker, wiki or ai-dlc (`mcp_bindings`), spelled as
    Claude Code spells a server in a tool name. A stage reaches no other server's tools (the GitHub server's, say).
    The names are the lock's (`binding.mcp`, which doctor holds an install to): a server added under another name,
    such as a connector or a run-time WORK_SYSTEM_MCP_BINDINGS entry, is not in the list. Empty when the bindings
    name none, or can't be read (`_json_params` reports that)."""
    try:
        bindings = json.loads(str(params.get("mcp_bindings") or "{}"))
    except ValueError:
        return ""
    if not isinstance(bindings, dict):
        return ""
    servers = {re.sub(r"[^A-Za-z0-9_-]", "_", s) for role in STAGE_READ_ROLES
               if isinstance(bindings.get(role), list) for s in bindings[role] if isinstance(s, str) and s}
    return ", ".join(f"mcp__{s}__*" for s in sorted(servers))


def _fields(template: str) -> set[str]:
    """The {field} names in a str.format template; ValueError when it is malformed (an unmatched brace)."""
    return {f for _, f, _, _ in string.Formatter().parse(template) if f}


def _template_problems(where: str, template: str, allowed: set[str]) -> list[str]:
    """Problems with a {field} template: malformed, an unknown field, or a doubled brace (which would reach the
    agent as a literal `{{x}}`)."""
    if "{{" in template or "}}" in template:
        return [f"{where}: doubled braces ({{{{ or }}}}) are not allowed; use {{field}} with one of {sorted(allowed)}"]
    try:
        fields = _fields(template)
    except ValueError as e:
        return [f"{where}: malformed template ({e})"]
    return [f"{where} field {{{f}}} is not one of {sorted(allowed)}" for f in sorted(fields - allowed)]


def _unknown(where: str, d: dict, allowed: set[str], problems: list[str], v2_only: set[str] = frozenset()) -> None:
    for k in sorted(set(d) - allowed, key=str):
        hint = f" (it needs schema {ORG_SCHEMA!r})" if k in v2_only else ""
        problems.append(f"{where}: unknown key {k!r}{hint}")


def _str_list(v: object) -> bool:
    return isinstance(v, list) and bool(v) and all(isinstance(x, str) and x.strip() for x in v)


def _validate_reviewers(org: dict, where: str, problems: list[str]) -> dict[str, dict]:
    reviewers = org.get("reviewers", {})
    if not isinstance(reviewers, dict):
        problems.append(f"{where}: reviewers must be a mapping of review team ids (sre: {{name: SRE}})")
        return {}
    out: dict[str, dict] = {}
    for rid, r in reviewers.items():
        w = f"{where}: reviewers.{rid}"
        if not isinstance(rid, str) or not REVIEWER_ID.match(rid):
            problems.append(f"{w}: a review team id is lower case letters, digits and - (like architecture-board)")
            continue
        if not isinstance(r, dict):
            problems.append(f"{w}: must be a mapping with name (and optionally github_team)")
            continue
        _unknown(w, r, REVIEWER_KEYS, problems)
        if not isinstance(r.get("name"), str) or not r["name"].strip():
            problems.append(f"{w}: name is required (a string)")
        if "github_team" in r and (not isinstance(r["github_team"], str) or not GITHUB_TEAM.match(r["github_team"])):
            problems.append(f"{w}: github_team must be <org>/<team-slug>")
        out[rid] = r
    return out


def _validate_stages(org: dict, where: str, problems: list[str]) -> set[str]:
    stages = org.get("stages", [])
    if not isinstance(stages, list):
        problems.append(f"{where}: stages must be a list of {{name, branches}}")
        return set()
    names: set[str] = set()
    for i, st in enumerate(stages):
        w = f"{where}: stages[{i}]"
        if not isinstance(st, dict):
            problems.append(f"{w}: not a mapping")
            continue
        _unknown(w, st, STAGE_KEYS, problems)
        name = st.get("name")
        if not isinstance(name, str) or not name.strip():
            problems.append(f"{w}: name is required (a string)")
        elif name in names:
            problems.append(f"{w}: stage {name!r} is not unique")
        else:
            names.add(name)
        if "branches" in st and not _str_list(st["branches"]):
            problems.append(f"{w}: branches must be a non-empty list of branch globs")
    return names


def _validate_gate_v2(g: dict, w: str, types: dict[str, dict], reviewers: dict[str, dict], stages: set[str],
                      problems: list[str]) -> None:
    """The v2 keys of one gate, and how they combine."""
    on = g.get("approved_on", "ticket")
    if on not in GATE_ON:
        problems.append(f"{w}: approved_on must be ticket or work")
        return
    needs = g.get("needs_approval", True)
    if not isinstance(needs, bool):
        problems.append(f"{w}: needs_approval must be true or false")
    review = g.get("github_review", False)
    if not isinstance(review, bool):
        problems.append(f"{w}: github_review must be true or false")
    scope = g.get("scope", "pr")
    if scope not in SCOPES:
        problems.append(f"{w}: scope must be pr or repo")
    if "approvers" in g:
        if g["approvers"] not in reviewers:
            problems.append(f"{w}: approvers {g['approvers']!r} is not a reviewers id")
        elif review is True and not reviewers[g["approvers"]].get("github_team"):
            problems.append(f"{w}: github_review needs reviewers.{g['approvers']}.github_team")
    elif review is True:
        problems.append(f"{w}: github_review needs approvers (a reviewers id with a github_team)")
    if "stage" in g and g["stage"] not in stages:
        problems.append(f"{w}: stage {g['stage']!r} is not one of the stages")
    field = g.get("approved_field")
    if field is not None:
        if not isinstance(field, dict) or set(field) != {"field", "values"} or not isinstance(field.get("field"), str) \
                or not JIRA_FIELD.match(field["field"]) or not _str_list(field.get("values")):
            problems.append(f"{w}: approved_field must be {{field: customfield_NNNNN, values: [names]}}")
    approved = "approved_statuses" in g or field is not None
    if needs is False and (approved or review is True):
        problems.append(f"{w}: needs_approval: false takes no approved_statuses, approved_field or github_review")
    links = g.get("links", [])
    if on == "work":
        for k in ("ticket", "pr_line", "filed_by"):
            if k in g:
                problems.append(f"{w}: an approved_on: work gate is approved on the work ticket, so it has no {k}")
        if not any(t.get("role") == "work" for t in types.values()):
            problems.append(f"{w}: approved_on: work needs a ticket_types entry with role work")
        if scope != "pr":
            problems.append(f"{w}: an approved_on: work gate is per PR (scope: pr)")
        if isinstance(links, list) and set(links) - {"pr"}:
            problems.append(f"{w}: an approved_on: work gate may link only pr (the work ticket links the PR)")
        if needs is False:
            problems.append(f"{w}: an approved_on: work gate is an approval; needs_approval: false has nothing to record")
        elif not approved and review is not True:
            problems.append(f"{w}: an approved_on: work gate needs approved_statuses, approved_field or github_review")
        elif approved and not (isinstance(links, list) and "pr" in links):
            problems.append(f"{w}: an approved_on: work gate approved in Jira needs links: [pr], so the approval is "
                            "for this PR's work ticket")
    elif scope == "repo" and isinstance(links, list):
        if set(links) & {"pr", "work"}:
            problems.append(f"{w}: a scope: repo ticket is shared by the repository's PRs, so it links repo, not "
                            "pr or work")
        if "repo" not in links:
            problems.append(f"{w}: a scope: repo gate needs links: [repo]")


def validate_org(org: object, where: str, profile_keys: set[str] | None = None) -> list[str]:
    """Problems with an org.yaml (team-harness.org/v1 or v2); empty when it is valid."""
    problems: list[str] = []
    if not isinstance(org, dict):
        return [f"{where}: not a mapping"]
    v2 = org.get("schema") == ORG_SCHEMA
    if org.get("schema") not in ORG_SCHEMAS:
        problems.append(f"{where}: schema must be {ORG_SCHEMA!r} (or the older {ORG_SCHEMA_V1!r})")
    _unknown(where, org, ORG_KEYS if v2 else ORG_KEYS_V1, problems, ORG_KEYS - ORG_KEYS_V1)
    if not isinstance(org.get("name"), str) or not org.get("name"):
        problems.append(f"{where}: name must be a non-empty string")
    if not isinstance(org.get("placeholder", False), bool):
        problems.append(f"{where}: placeholder must be true or false")
    reviewers = _validate_reviewers(org, where, problems) if v2 else {}
    stages = _validate_stages(org, where, problems) if v2 else set()

    params = org.get("params") or {}
    if not isinstance(params, dict):
        problems.append(f"{where}: params must be a mapping")
        params = {}
    for k, v in params.items():
        if not isinstance(v, str):
            problems.append(f"{where}: params.{k} must be a string")
        if str(k).startswith("org_"):
            problems.append(f"{where}: params.{k}: org_* placeholders are generated from org.yaml")
        elif k not in ORG_PARAMS and not str(k).startswith(ORG_PARAM_PREFIXES):
            problems.append(f"{where}: params.{k} cannot be set by an org (only tracker, artifact_check_repo and kb_* "
                            f"may be; the merge rule, the wall and the rest stay the harness profile's)")
        elif profile_keys is not None and k not in profile_keys:
            problems.append(f"{where}: params.{k} is not a profile parameter (org params override the profile's)")

    for k in ("ticket_types", "gates"):
        if not isinstance(org.get(k) or [], list):
            problems.append(f"{where}: {k} must be a list")
    types: dict[str, dict] = {}
    for i, t in enumerate(org.get("ticket_types") if isinstance(org.get("ticket_types"), list) else []):
        w = f"{where}: ticket_types[{i}]"
        if not isinstance(t, dict):
            problems.append(f"{w}: not a mapping")
            continue
        _unknown(w, t, TICKET_KEYS, problems)
        for k in ("id", "project", "issue_type", "role"):
            if not isinstance(t.get(k), str) or not t.get(k):
                problems.append(f"{w}: {k} is required (a string)")
        if t.get("role") is not None and t.get("role") not in ROLES:
            problems.append(f"{w}: role must be one of {sorted(ROLES)}")
        if "summary" in t:
            if not isinstance(t["summary"], str):
                problems.append(f"{w}: summary must be a string")
            else:
                errs = _template_problems(f"{w}: summary", t["summary"], SUMMARY_FIELDS)
                problems.extend(errs)
                if not errs and {"work_key", "pr_title"} <= _fields(t["summary"]):
                    problems.append(f"{w}: summary uses both {{work_key}} and {{pr_title}}, but the PR title already "
                                    f"starts with the work key; drop {{work_key}}")
        if isinstance(t.get("id"), str):
            if t["id"] in types:
                problems.append(f"{w}: ticket type id {t['id']!r} is not unique")
            types[t["id"]] = t
    if not types:
        problems.append(f"{where}: ticket_types must list at least one ticket type")

    gate_ids: set[str] = set()
    pr_lines: set[str] = set()
    for i, g in enumerate(org.get("gates") if isinstance(org.get("gates"), list) else []):
        w = f"{where}: gates[{i}]"
        if not isinstance(g, dict):
            problems.append(f"{w}: not a mapping")
            continue
        _unknown(w, g, GATE_KEYS if v2 else GATE_KEYS_V1, problems, GATE_KEYS - GATE_KEYS_V1)
        on_work = v2 and g.get("approved_on") == "work"
        if True in g:
            problems.append(f"{w}: a key reads as true: YAML reads `on:` as a boolean; write approved_on: instead")
        for k in ("id",) if on_work else ("id", "ticket", "pr_line", "filed_by"):
            if not isinstance(g.get(k), str) or not g.get(k):
                problems.append(f"{w}: {k} is required (a string)")
        if isinstance(g.get("id"), str):
            if g["id"] in gate_ids:
                problems.append(f"{w}: gate id {g['id']!r} is not unique")
            gate_ids.add(g["id"])
        if isinstance(g.get("pr_line"), str):
            line = g["pr_line"]
            if not PR_LINE.match(line):
                problems.append(f"{w}: pr_line {line!r} must be a word or two (letters, digits, space, - or _)")
            if line.lower() in RESERVED_PR_LINES:
                problems.append(f"{w}: pr_line {line!r} is one of the PR check's own lines")
            if line.lower() in pr_lines:
                problems.append(f"{w}: pr_line {line!r} is not unique")
            pr_lines.add(line.lower())
        ticket = g.get("ticket")
        if isinstance(ticket, str) and ticket and not on_work:
            if ticket not in types:
                problems.append(f"{w}: ticket {ticket!r} is not a ticket_types id")
            elif types[ticket].get("role") != "approval":
                problems.append(f"{w}: ticket {ticket!r} must have role approval (only approval tickets gate a PR)")
        when = g.get("when")
        when_keys = WHEN_KEYS if v2 else WHEN_KEYS_V1
        if when != "always":
            if not isinstance(when, dict) or not when or set(when) - when_keys:
                more = ", {issue_types: [names]}, {projects: [keys]}" if v2 else ""
                problems.append(f"{w}: when must be always, {{paths: [globs]}}, {{labels: [names]}}{more}")
            else:
                for k, v in when.items():
                    if not isinstance(v, list) or not v or not all(isinstance(x, str) and x for x in v):
                        problems.append(f"{w}: when.{k} must be a non-empty list of strings")
        if g.get("filed_by") is not None and g.get("filed_by") not in FILED_BY:
            problems.append(f"{w}: filed_by must be agent or person")
        links = g.get("links", [])
        if not isinstance(links, list) or set(links) - LINKS:
            problems.append(f"{w}: links must be a list of {sorted(LINKS)}")
        statuses = g.get("approved_statuses")
        if statuses is not None and not _str_list(statuses):
            problems.append(f"{w}: approved_statuses must be a non-empty list of status names")
        if v2:
            _validate_gate_v2(g, w, types, reviewers, stages, problems)
    if not gate_ids:
        problems.append(f"{where}: gates must list at least one gate")

    rr = org.get("review_request")
    if not isinstance(rr, dict):
        problems.append(f"{where}: review_request must be a mapping with room and template")
    else:
        _unknown(f"{where}: review_request", rr, REVIEW_KEYS, problems)
        for k in ("room", "template"):
            if not isinstance(rr.get(k), str) or not rr.get(k).strip():
                problems.append(f"{where}: review_request.{k} is required (a string)")
        if isinstance(rr.get("template"), str):
            problems.extend(_template_problems(f"{where}: review_request.template", rr["template"], TEMPLATE_FIELDS))
    return problems


def _cell(s: object) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ").strip()


def _code(s: object) -> str:
    return f"`{_cell(s)}`"


def _when(when: object) -> str:
    if when == "always":
        return "always"
    say = {"paths": "a changed path matches {}", "labels": "the PR or work ticket has label {}",
           "issue_types": "the work ticket is a {}", "projects": "the work ticket is in project {}"}
    return " or ".join(say[k].format(", ".join(_code(x) for x in v)) for k, v in (when or {}).items())


def _approved_when(g: dict, reviewers: dict[str, dict]) -> str:
    if g.get("needs_approval") is False:
        return "nothing waits on it (filed for the record)"
    parts = []
    if g.get("approved_statuses"):
        parts.append("status " + " or ".join(_cell(x) for x in g["approved_statuses"]))
    field = g.get("approved_field")
    if field:
        parts.append(f"field `{_cell(field['field'])}` is " + " or ".join(_cell(x) for x in field["values"]))
    if g.get("github_review"):
        team = reviewers[g["approvers"]]["github_team"]
        parts.append(f"an approving GitHub review of the PR's latest commit from a member of `@{_cell(team)}`")
    return " and ".join(parts) or "the approvers say so"


def _literal(s: str) -> str:
    """`s` as a regex that matches it literally, in the subset Python `re` and RE2 (DuckDB) share."""
    return "".join("\\" + c if c in "\\.^$|?*+()[]{}" else c for c in s)


def approval_regex(org: dict) -> str:
    """The regex a behavior spec matches an approval ticket's create call on: each approval ticket type's summary up
    to its first `{field}`, case-insensitive. A summary that starts with a field has no fixed text to match and is
    left out; with none left, the regex matches nothing."""
    prefixes = []
    for t in org["ticket_types"]:
        fixed = (t.get("summary") or "").split("{", 1)[0].strip() if t["role"] == "approval" else ""
        if fixed and fixed not in prefixes:
            prefixes.append(fixed)
    if not prefixes:
        return NEVER
    # `\b` only before an ASCII word character: Python `re` and RE2 disagree on where a word starts in other scripts
    return "(?i)(" + "|".join(("\\b" if p[0].isascii() and p[0].isalnum() else "") + _literal(p)
                              for p in prefixes) + ")"


def render_spec(text: str, regex: str) -> tuple[str, int]:
    """(the spec file with every SPEC_MARK line's regex set to `regex`, how many lines it has)."""
    quoted = json.dumps(regex)  # a JSON string is a YAML double-quoted scalar
    return SPEC_LINE.subn(lambda m: m["head"] + quoted + m["tail"], text)


def org_markdown(org: dict, org_path: str) -> dict[str, str]:
    """The generated {{org_*}} placeholders for a valid org (v1 or v2)."""
    types = {t["id"]: t for t in org["ticket_types"]}
    reviewers = org.get("reviewers") or {}
    stages = org.get("stages") or []
    rows = ["| Ticket type | Project | Issue type | Role | Summary |", "| --- | --- | --- | --- | --- |"]
    for t in org["ticket_types"]:
        rows.append(f"| {_code(t['id'])} | {_code(t['project'])} | {_cell(t['issue_type'])} | {t['role']} | "
                    f"{_code(t['summary']) if t.get('summary') else '-'} |")
    head = []
    if reviewers:
        head.append("Review teams: " + "; ".join(
            f"{_cell(r['name'])} (`{rid}`" + (f", GitHub team `@{_cell(r['github_team'])}`" if r.get("github_team")
                                              else "") + ")" for rid, r in reviewers.items()) + ".")
    if stages:
        head.append("Stages, in order: " + "; ".join(
            f"{_cell(st['name'])} (" + (f"merges into {', '.join(_code(b) for b in st['branches'])}"
                                         if st.get("branches") else "a later step: the PR check does not hold the "
                                         "merge for it") + ")" for st in stages) + ".")
    gates = ["| Gate | Stage | Approved on | Approvers | Applies when | Links | Filed by | PR line | Approved when |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for g in org["gates"]:
        if g.get("approved_on") == "work":
            where, filed, line = "the work ticket", "-", "-"
        else:
            t = types[g["ticket"]]
            where = f"{_code(g['ticket'])} in {_code(t['project'])}"
            if g.get("scope") == "repo":
                where += ", one per repository (reuse an open one)"
            filed, line = g["filed_by"], f"`{_cell(g['pr_line'])}: <KEY>`"
        who = _cell(reviewers[g["approvers"]]["name"]) if g.get("approvers") else "-"
        gates.append(f"| {_code(g['id'])} | {_cell(g.get('stage') or 'every')} | {where} | {who} | "
                     f"{_when(g['when'])} | {', '.join(g.get('links') or []) or '-'} | {filed} | {line} | "
                     f"{_approved_when(g, reviewers)} |")
    rr = org["review_request"]
    review = (f"Room: {rr['room'].strip()}. Template:\n\n````text\n{rr['template'].rstrip()}\n````")
    if org.get("placeholder"):
        status = (f"**The org overlay is not applied.** This harness carries the public placeholder "
                  f"(`{org_path}`, `placeholder: true`): its projects and room are not real. File no ticket and add "
                  f"no gate line. Say in the PR and on the work ticket that the company's org overlay is not "
                  f"applied, and list the gates below that would apply. Still draft the review request.")
    else:
        status = (f"The gates below are the `{org['name']}` org overlay's (`{org_path}/org.yaml`). Run them as "
                  f"written.")
    return {"org_status": status, "org_ticket_types": "\n".join(rows),
            "org_gates": "\n\n".join([*head, "\n".join(gates)]),
            "org_review_request": review, "org_approval_regex": approval_regex(org)}


def _org(root: Path, h: str, entry: dict, profile: dict[str, str], problems: list[str],
         warnings: list[str]) -> tuple[Path | None, dict[str, str]]:
    """(the org directory, the params it adds) for the harness's `org:`, or (None, {}) when it names none."""
    rel = entry.get("org")
    if not rel:
        return None, {}
    if h in NO_ORG:
        problems.append(f"{h}: takes no org overlay (the work/home wall); remove org: {rel} from targets.yaml")
        return None, {}
    d = (root / rel).resolve()
    if not d.is_relative_to((root / "orgs").resolve()) or not (d / "org.yaml").is_file():
        problems.append(f"{h}: org {rel} must be a directory under orgs/ with an org.yaml")
        return None, {}
    try:
        org = yaml.safe_load((d / "org.yaml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        problems.append(f"{h}: cannot read {rel}/org.yaml: {e}")
        return None, {}
    errs = validate_org(org, f"{rel}/org.yaml", set(profile))
    if not errs and org["name"] != d.name:
        errs.append(f"{rel}/org.yaml: name {org['name']!r} must be the directory's name {d.name!r}")
    if not (d / "skills" / "org-process" / "SKILL.md").is_file():
        errs.append(f"{rel}: skills/org-process/SKILL.md is missing (the company's own flow skill goes there)")
    problems.extend(errs)
    if errs:
        return None, {}
    if org.get("placeholder"):
        warnings.append(f"{h}: {rel} is a placeholder org (placeholder: true): agents file no approval tickets")
    return d, {**(org.get("params") or {}), **org_markdown(org, rel.rstrip("/"))}


_NAME = re.compile(r"^name:\s*['\"]?([^'\"\n]+?)['\"]?\s*$", re.MULTILINE)


def _skill_name(skill_md: Path) -> str | None:
    """The frontmatter `name:` of a SKILL.md, if it has one."""
    text = skill_md.read_text(encoding="utf-8", errors="replace")
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    m = _NAME.search(text[3:end if end > 0 else len(text)])
    return m.group(1).strip() if m else None


_HARNESSES = re.compile(r"^harnesses:\s*\[([^\]\n]*)\]\s*$", re.MULTILINE)


def _skill_harnesses(skill_md: Path) -> list[str] | None:
    """The frontmatter `harnesses: [a, b]` of a SKILL.md: the only harnesses it ships to. None when absent."""
    text = skill_md.read_text(encoding="utf-8", errors="replace")
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    m = _HARNESSES.search(text[3:end if end > 0 else len(text)])
    if not m:
        return None
    return [n.strip().strip("'\"") for n in m.group(1).split(",") if n.strip()]


def shared_skills(shared: Path, t: dict, harnesses: dict, problems: list[str]) -> dict[str, list[str]]:
    """The shared skills each harness carries, so a new shared skill ships with no edit to targets.yaml (KAN-433).

    Every directory under `shared/work-system/skills/` ships to every harness, except: one that a harness names in its
    own `skills:` goes to that harness only, and one whose SKILL.md frontmatter has `harnesses: [..]` goes to those
    only (a work-only skill says so where it is written). A directory without a SKILL.md, or whose SKILL.md names
    another skill, is an error rather than a skill shipped half-made; one whose name starts with `.` or `_` is
    skipped. The top-level `skills:` list may still name skills; a name there must ship to every harness."""
    skills_dir = shared / "skills"
    present = sorted(d.name for d in skills_dir.iterdir()
                     if d.is_dir() and not d.name.startswith((".", "_"))) if skills_dir.is_dir() else []
    own = {s for e in harnesses.values() for s in ((e or {}).get("skills") or [])}
    common: dict[str, list[str]] = {h: [] for h in harnesses}
    limited: set[str] = set()
    for s in present:
        md = skills_dir / s / "SKILL.md"
        if not md.is_file():
            problems.append(f"shared/work-system/skills/{s}: no SKILL.md, so it is not a skill (add one or remove "
                            "the directory)")
            continue
        if _skill_name(md) != s:
            problems.append(f"shared/work-system/skills/{s}/SKILL.md must have frontmatter name: {s}")
            continue
        if s in own:
            continue
        only = _skill_harnesses(md)
        if only is not None:
            limited.add(s)
            for h in only:
                if h not in harnesses:
                    problems.append(f"shared/work-system/skills/{s}/SKILL.md: harnesses names {h}, which "
                                    "targets.yaml does not list")
        for h in harnesses:
            if only is None or h in only:
                common[h].append(s)
    for s in t.get("skills") or []:
        if s not in present:
            problems.append(f"targets.yaml: skills names {s}, which is not a directory under shared/work-system/skills/")
        elif s in own or s in limited:
            problems.append(f"targets.yaml: {s} is in skills (every harness) but ships to only some harnesses")
    return common


def plan(root: Path = ROOT, warnings: list[str] | None = None
         ) -> tuple[list[tuple[Path, Path, dict[str, bytes] | None]], list[str]]:
    """(source, destination, rendered files) for every copy that is out of sync, and problems. A left-over skill
    directory is (it, it, None): `write` deletes it. Notes that are not errors (a placeholder org) are appended to
    `warnings`."""
    warnings = [] if warnings is None else warnings
    shared = root / "shared" / "work-system"
    t = yaml.safe_load((shared / "targets.yaml").read_text(encoding="utf-8"))
    stale: list[tuple[Path, Path, dict[str, bytes] | None]] = []
    problems: list[str] = []
    hook_src = shared / t["hook"]
    harnesses = t["harnesses"]
    if isinstance(harnesses, list):  # the older form: a plain list, no profiles
        harnesses = {h: {} for h in harnesses}
    common = shared_skills(shared, t, harnesses, problems)
    for h, entry in harnesses.items():
        entry = entry or {}
        hd = root / "harnesses" / h
        if not hd.is_dir():
            problems.append(f"{h}: harnesses/{h} does not exist")
            continue
        params = _profile(shared, h, entry, problems)
        org_dir, org_params = _org(root, h, entry, params, problems, warnings)
        params = {**params, **org_params}  # the org wins
        if params.pop("artifact_check_sha", None) is not None:
            problems.append(f"{h}: artifact_check_sha is read from git history; a profile cannot set it")
        params["artifact_check_sha"] = artifact_check_sha(root) or committed_pin(hd) or UNPINNED
        if params["artifact_check_sha"] == UNPINNED:
            warnings.append(f"{h}: no full git history and no committed pin, so the scaffold's CI is built without its "
                            f"artifact-check job (build from a full clone, fetch-depth: 0, as CI does)")
        problems += _json_params(h, params)
        sources = [(shared / "skills" / s, s, True) for s in common.get(h, []) + list(entry.get("skills") or [])]
        own = set(entry.get("own_skills") or [])
        for s in sorted(own & {n for _, n, _ in sources}):
            problems.append(f"{h}: own_skills names {s}, which the shared layer renders")
        if org_dir is not None:
            for d in sorted(p for p in (org_dir / "skills").iterdir() if p.is_dir()):
                if d.name in {n for _, n, _ in sources} | own:
                    problems.append(f"{h}: org skill {d.name} has the name of a shared or harness skill")
                    continue
                if (d / "SKILL.md").is_file() and _skill_name(d / "SKILL.md") != d.name:
                    problems.append(f"{h}: {d.relative_to(root)}/SKILL.md must have frontmatter name: {d.name}")
                sources.append((d, d.name, False))  # the company's own files: copied verbatim, never rendered
        for src, s, rendered in sources:
            dst = hd / "skills" / s
            if not src.is_dir():
                problems.append(f"{h}: shared skill {s} does not exist")
                continue
            where = f"{h}: {src.relative_to(root)}"
            want = {rel: render(b, params, f"{where}/{rel}", problems) if rendered else b
                    for rel, b in _files(src).items()}
            if not dst.is_dir() or want != _files(dst):
                stale.append((src, dst, want))
        produced = {s for _, s, _ in sources} | own
        skills_dir = hd / "skills"
        org_failed = bool(entry.get("org")) and org_dir is None and h not in NO_ORG
        for d in sorted(p for p in skills_dir.iterdir() if p.is_dir()) if skills_dir.is_dir() and not org_failed else []:
            if d.name not in produced:
                stale.append((d, d, None))  # left over: an org skill removed or renamed, or a dropped shared skill
        dst = hd / "native" / "claude-code" / "hooks" / hook_src.name
        want_hook = render(hook_src.read_bytes(), params, f"{h}: {t['hook']}", problems)
        if not dst.is_file() or dst.read_bytes() != want_hook:
            stale.append((hook_src, dst, {"": want_hook}))
        session_hooks = [*(t.get("session_hooks") or []), *(entry.get("session_hooks") or [])]
        for sh in session_hooks:
            for rel in [sh["file"], *(sh.get("data") or [])]:
                src = shared / rel
                dst = hd / "native" / "claude-code" / "hooks" / src.name
                want_hook = render(src.read_bytes(), params, f"{h}: {rel}", problems)
                if not dst.is_file() or dst.read_bytes() != want_hook:
                    stale.append((src, dst, {"": want_hook}))
        if t.get("guide_fragment"):
            src = shared / t["guide_fragment"]
            fragment = render(src.read_bytes(), params, f"{h}: {t['guide_fragment']}", problems).decode("utf-8")
            for name in ("CLAUDE.md", "AGENTS.md"):  # AGENTS.md is CLAUDE.md's copy (check_registry.py)
                guide = hd / name
                if name != "CLAUDE.md" and not guide.is_file():
                    continue
                current = guide.read_text(encoding="utf-8") if guide.is_file() else ""
                want_guide = with_fragment(current, t["guide_fragment"], fragment)
                if want_guide is None:
                    problems.append(f"{h}: {name} has broken {t['guide_fragment']} markers (one without the other)")
                elif want_guide != current:
                    stale.append((src, guide, {"": want_guide.encode("utf-8")}))
        agents_dir = hd / "native" / "claude-code" / "agents"
        agent_params = {**params, "stage_mcp_tools": stage_mcp_tools(params)}
        if t.get("agents") and not agent_params["stage_mcp_tools"]:
            problems.append(f"{h}: mcp_bindings binds no tracker, wiki or ai-dlc server, so the stage subagents "
                            "could read no ticket")
        for rel in t.get("agents") or []:
            src = shared / rel
            dst = agents_dir / src.name
            want_agent = render(src.read_bytes(), agent_params, f"{h}: {rel}", problems)
            if not dst.is_file() or dst.read_bytes() != want_agent:
                stale.append((src, dst, {"": want_agent}))
        made = {Path(rel).name for rel in t.get("agents") or []} | set(entry.get("own_agents") or [])
        for f in sorted(agents_dir.glob("*.md")) if agents_dir.is_dir() else []:
            if f.name not in made:
                stale.append((f, f, None))  # left over: a dropped or renamed stage would otherwise stay pinned
        if t.get("env_example"):
            src = shared / t["env_example"]
            dst = hd / ".env.example"
            want_env = render(src.read_bytes(), params, f"{h}: {t['env_example']}", problems)
            if not dst.is_file() or dst.read_bytes() != want_env:
                stale.append((src, dst, {"": want_env}))
        spec = root / "flightdeck" / "specs" / f"{h}.yaml"
        if org_dir is not None and spec.is_file():
            current = spec.read_text(encoding="utf-8")
            want_spec, marked = render_spec(current, org_params["org_approval_regex"])
            if not marked:
                warnings.append(f"{h}: flightdeck/specs/{h}.yaml has no line marked {SPEC_MARK!r}")
            elif want_spec != current:
                stale.append((org_dir / "org.yaml", spec, {"": want_spec.encode("utf-8")}))
        settings = hd / "native" / "claude-code" / "settings.json"
        try:
            registered = json.loads(settings.read_text(encoding="utf-8")).get("hooks", {})
            pre = registered.get("PreToolUse", [])
        except (OSError, ValueError) as e:
            problems.append(f"{h}: cannot read {settings.relative_to(root)}: {e}")
            continue
        for sh in session_hooks:
            if not any(x.get("command") == sh["command"] for e in registered.get(sh["event"], [])
                       if "matcher" not in sh or e.get("matcher") == sh["matcher"]
                       for x in e.get("hooks", [])):
                matcher = f" with matcher {sh['matcher']!r}" if "matcher" in sh else ""
                problems.append(f"{h}: settings.json does not register {sh['command']!r} on {sh['event']}{matcher}")
        entries = [e for e in pre if any(x.get("command") == t["hook_command"] for x in e.get("hooks", []))]
        matchers = " ".join(e.get("matcher", "") for e in entries)
        if not entries:
            problems.append(f"{h}: settings.json does not register {t['hook_command']!r} on PreToolUse")
        elif any(tool not in matchers for tool in ("Bash", "PowerShell", "Read", "Edit", "Write", "mcp__")):
            problems.append(f"{h}: the work-system hook must match Bash, PowerShell, Read, Edit, Write and mcp__ tools "
                            f"(matcher: {matchers!r})")
    return stale, problems


def write(stale: list[tuple[Path, Path, dict[str, bytes] | None]], root: Path = ROOT) -> None:
    for src, dst, files in stale:
        if files is None:
            shutil.rmtree(dst) if dst.is_dir() else dst.unlink()
            print(f"removed {dst.relative_to(root)} (no longer produced)")
            continue
        if src.is_dir():
            if dst.exists():
                shutil.rmtree(dst)
            for rel, data in files.items():
                (dst / rel).parent.mkdir(parents=True, exist_ok=True)
                (dst / rel).write_bytes(data)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(files[""])
            shutil.copymode(src, dst)
        print(f"synced {dst.relative_to(root)}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="exit 1 when a copy differs; write nothing")
    ap.add_argument("--specs", action="store_true",
                    help="with --check, check only the behavior specs, the one rendered source a PR commits (KAN-353)")
    args = ap.parse_args(argv)
    warnings: list[str] = []
    stale, problems = plan(warnings=warnings)
    if args.specs:
        specs = ROOT / "flightdeck" / "specs"
        stale = [s for s in stale if s[1].parent == specs]
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    if args.check:
        for src, dst, files in stale:
            if files is None:
                print(f"error: {dst.relative_to(ROOT)} is not produced by the shared layer, the org, own_skills or "
                      "own_agents (removed or renamed?); python scripts/sync_shared.py deletes it", file=sys.stderr)
                continue
            where = src.relative_to(ROOT).as_posix() if src.name == "org.yaml" else "shared/work-system/"
            print(f"error: {dst.relative_to(ROOT)} differs from the rendering of {src.relative_to(ROOT)} "
                  f"(edit {where}, then python scripts/sync_shared.py)", file=sys.stderr)
    elif not problems:
        write(stale)
    for p in problems:
        print(f"error: {p}", file=sys.stderr)
    if (args.check and stale) or problems:
        return 1
    print("shared work-system layer in sync")
    return 0


if __name__ == "__main__":
    sys.exit(main())
