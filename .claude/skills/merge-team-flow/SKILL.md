---
name: merge-team-flow
description: Use on the work machine, in the company's private copy of team-harness, when the person wants their team's written work flow (tickets, requirements, PRs, reviews, who to message) and their existing work skills merged into the work-default harness. Reads what the work machine has, maps every step into the org overlay, asks the person for anything it can't find, proves the result with a dry run, and drafts approval tickets for the person to file. Never invents company content, never files or sends anything, never pushes to the public repository.
---

# Merge the team's flow into the harness

The team's flow is known only on the work machine: the doc the team wrote, the skills already in use, past tickets.
This skill moves it into `orgs/<org>/` of the company's private copy, step by step, with the person. It does not
know any company's process. Every ticket type, project key, team, approver, room and person comes from something
you read on this machine or from the person's answer, never from a guess or from the public example.

## Rules

- Read only. Use the work session's own connections (the tracker, the wiki, GitHub, already signed in) to read
  tickets, pages and PRs. Create, edit, transition, comment, post and send nothing. A draft goes in your reply.
- Write only inside this checkout: `orgs/<org>/`, the `org:` line of `shared/work-system/targets.yaml`, and, if the
  connections step needs it, `bindings/work-default.yaml`. Never edit `shared/`, a profile, or anything under
  `harnesses/` (those are generated).
- No company content leaves the company. Before writing anything, run the preflight. Push only to the private
  copy's remote, and only a branch for the person's review.
- Don't guess. Where the sources are silent or disagree, write `ASK:` in the flow map and ask the person. One
  question at a time, with what you found.
- Some rules belong to the harness profile, not the org: who may merge (at work, a person), the wall between
  personal and work content, and the approval steps. If the team's flow differs, record the step as `not encoded`
  with the reason and tell the person. Never weaken them.

## Steps

### 0. Preflight

```sh
python3 scripts/flow_merge.py preflight
```

Stop on any `fix:` line. A checkout whose push remote is the public `Sean-Koval/team-harness`, a public repository
or a shallow clone can't hold the overlay. Disabling the public push (`git remote set-url --push origin DISABLED`)
makes a laptop-only copy. Then make a branch: `git switch -c <ticket-key>-team-flow`.

### 1. Gather what the machine knows

Ask the person for the team's written flow: a file path, or a wiki page the session can open. Then read, without
changing anything:

- the flow doc, end to end;
- their existing work skills: `~/.claude/skills/`, the work repository's `.claude/skills/`, and its `CLAUDE.md` or
  `AGENTS.md` (CI gates, ticket rules, deploy steps, the ESS ops skill);
- one recent real example of each approval ticket the flow names (such as the last infosec review), and one merged
  PR that went through the whole flow;
- the tracker's real project keys, issue types and status names for those tickets.

Name each source in the flow map. If a source can't be opened, say so and ask for another.

### 2. Check the connections

```sh
claude mcp list
```

The harness reaches the tracker and GitHub through the servers named in `bindings/work-default.yaml`: `atlassian`
and `github`, at the endpoints there. Servers the person already signed in to (OAuth) are used as they are, and
are not a new access request.

- Same name and endpoint: nothing to do.
- Same service, another name: tell the person to add it under the harness's name with the same endpoint, then sign
  in once with `/mcp`.
- Another endpoint (GitHub Enterprise, a company gateway): change only that server's `endpoint` in
  `bindings/work-default.yaml` and record it as a flow-map row. Never put a credential in the file.

### 3. Start the overlay

If `orgs/<org>/` doesn't exist, copy `orgs/example-co/` to it and set `name: <org>`. Copy
`.claude/skills/merge-team-flow/flow-map.md` to `orgs/<org>/flow-map.md`.

### 4. Map every step

Write one row per step of the team's flow, in order, then fill the place it lands:

| The flow says | Lands in |
| --- | --- |
| a kind of ticket (work, approval, change) | `org.yaml` `ticket_types`: project, issue type, summary |
| a team that reviews or approves | `org.yaml` `reviewers`: name, GitHub team if any |
| an approval needed before merge | `org.yaml` `gates`: when it applies, who files it, the PR line, the approved statuses |
| environments or a release step | `org.yaml` `stages`, and the gate's `stage` |
| where review is asked for, and the message | `org.yaml` `review_request`: room, template |
| what a ticket's description must hold, contacts, SLAs, escalation, who to message | `skills/org-process/SKILL.md`, under its sections |
| a separate task with its own steps (such as ESS ops) | its own skill, `skills/<name>/SKILL.md`, copied as it is (tool names become roles), `name:` equal to the directory |
| the tracker and wiki | `org.yaml` `params`: `tracker`, `kb_*` |

`gates` decide what the PR check holds the merge for, so fill `when` exactly as the flow says (labels, paths, issue
types, projects) and ask when it says "sometimes". `filed_by: person` where the flow says a person files it.

Write `org-process` in the team's words: replace the placeholder, keep `name: org-process` and its sections. Skills
must say what to do by role (the tracker, the wiki), not by a tool's name. Where `org.yaml` and `org-process`
disagree, `org-process` wins, so make them agree.

Each row ends `mapped`, `skill`, `not encoded` (with the reason) or `ASK: <question>`. Ask the open questions now.

### 5. Check it

```sh
python3 scripts/flow_merge.py status orgs/<org>
```

Repeat until it prints `ok`. It fails on an invalid `org.yaml`, the example's values, the placeholder skill, a tool
name in a skill, and any open flow-map row. Then set `placeholder: false`, point `targets.yaml` at the org, and
build:

```sh
python3 scripts/build_generated.py
python3 scripts/sync_shared.py --check
python3 -m pytest -q tests/test_org_overlay.py tests/test_skill_tool_names.py tests/test_flow_merge.py
```

### 6. Walk one real ticket

Pick a recent ticket the person knows. Run the dry run with its key, labels, issue type and changed paths:

```sh
python3 scripts/flow_merge.py dry-run orgs/<org> --work-key KEY-123 --title "KEY-123: <title>" \
  --issue-type Story --label <label> --path <changed/path> --repo <repo>
```

Show the person which gates apply and why, and ask whether that matches what really happened on that ticket. Then
write each approval ticket's full draft from `org-process`: summary, description with every required section, links,
approvers. Put the drafts in your reply for the person to review and file. Don't file them.

### 7. Hand it back

Restore the generated files, then commit only the overlay:

```sh
python3 scripts/build_generated.py --restore
git add orgs/<org> shared/work-system/targets.yaml bindings/work-default.yaml flightdeck/specs
git commit -m "<ticket-key>: merge the team's flow into the org overlay"
```

If the copy has a private remote, push the branch and open a PR there for the person to merge. Otherwise leave the
commit local. Report: the steps mapped, the steps not encoded and why, the drafts, and what's left for the person.
The overlay reaches nobody until its build is committed: once it is on the copy's `main`, the person builds and
commits the company candidate (`docs/team-install.md`, step 5). Until then the installer refuses.
