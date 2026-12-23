# Your first ticket with Claude Code

Pick one low-risk Jira ticket with clear acceptance criteria and a test command.

- **Maintainer.** Follow the [team adoption guide](adopt-work-skills.md) to prepare and distribute a pinned private `work-default@candidate` with the company overlay.
- **Engineer.** Use the approved revision in one company repo. Try the [fictional rehearsal](../evals/three-tool-pilot/README.md) first if helpful. Add AI-DLC and Work Copilot using the [connection runbook](../evals/three-tool-pilot/connect.md).

## Install the work harness

Use company accounts for Claude Code, GitHub and Atlassian. Keep work files on company systems. Get the private checkout pinned to the maintainer's approved commit with the [company overlay](../orgs/README.md) built in.

The install below assumes Python 3.10 or later with PyYAML and the private harness checkout at `~/src/team-harness`. Open a terminal in the **work repository**. On Windows, follow the [PowerShell commands](work-laptop-runbook.md#powershell).

```sh
harness_repo="$HOME/src/team-harness"
python3 "$harness_repo/scripts/install_local.py" "$harness_repo/harnesses/work-default" --scope project --channel candidate
python3 "$harness_repo/scripts/install_local.py" "$harness_repo/harnesses/work-default" --scope project --channel candidate --apply
python3 "$harness_repo/scripts/install_local.py" "$harness_repo/harnesses/work-default" --scope project --channel candidate --check
```

These commands preview, apply and check the project install. Expect `clean: work-default@candidate`. The CLI defaults to `stable`. The public example files zero approval tickets.

Use the installer's printed GitHub command if your team uses that binding. For approved Atlassian Cloud session sign-in, add a missing `atlassian` registration from the work repo.

```sh
claude mcp add --scope project --transport http atlassian https://mcp.atlassian.com/v1/mcp
```

Open Claude Code's `/mcp`, sign in and verify a known ticket. This registration uses no static header. CI uses a separate approved credential.

Run the doctor with the repository's own test command in place of `make test`. Repeat `--test-cmd` for each check and add `--github-host` for your company’s host if it uses GitHub Enterprise.

```sh
python3 "$harness_repo/scripts/doctor.py" "$harness_repo/harnesses/work-default" --scope project --skip capture --test-cmd "make test"
```

Review the doctor output before assigning a ticket. The install writes its suggested allow rules to `.claude/settings.local.json` when you give it the same `--test-cmd`. If you are skipping AI-DLC, add `--skip mcp:ai-dlc`. The `org` check compares the configured overlay with the installed skills and reports missing or leftover placeholder values.

Check the installed `.claude/skills/org-process/SKILL.md` and `.claude/skills/release-approvals/SKILL.md` against the approved candidate. Resolve problems with Claude Code, hooks, the channel, or required GitHub and Atlassian access before starting.

## Work the ticket

```sh
claude
```

Ask Claude Code to “Pick up KEY-123. Read our org process, make the change, run the ticket’s checks and prepare the PR for review.” Substitute your Jira key.

The agent creates a keyed branch, makes and tests the change, and opens a draft PR. Check `git status` and stage only the ticket's files.

The loop needs neither ai-dlc nor hangar. The agent says once that it read no knowledge repository. Then it works from the repository's own `AGENTS.md`, decisions and specs. If it asks for a `/workspace` folder or stops for want of ai-dlc, the install is old: upgrade it.

**When it has a question.** The agent files a Decision ticket that blocks yours and stops that part of the work. Where your project has no Decision type, it files a Task labelled `type:decision`. Answer on that ticket, close it, and tell the agent to go on.

**Moving tickets.** The agent never does. Move yours yourself where Jira has no automation for it.

Inspect the owning code first. If a feature bypasses a working shared button, make lint reject the direct import. Verify the design-system wrapper can still import the primitive.

Label a known standards ticket `standards-change`. Check that the bound single-issue read delivered `implement-standard` before the next affected action. If a rule emerges mid-ticket, look for a timely skill read. After a miss, open the skill before editing and record the manual recovery. [Where to put a team standard](working-with-standards.md)

## Review the PR

- Check the keyed title, `Jira:` and `Docs:` lines, diff and tests. Check rollout and rollback where relevant.
- The agent files or reuses agent-owned approval tickets and adds their links and gate lines. For approval on the work ticket, check the PR link there.
- Check the gate summary against the installed company process. Verify each applicable SRE, database or architecture approval at the stage its owner requires. Keep any unverified requirement with its human owner and follow the company’s merge rules.
- Read and post the drafted review request. A person approves and merges.

For a pilot handoff, give a second engineer an ordinary new-caller ticket without naming the skill. Record whether they found the rule in time and whether the ordinary PR check caught a deliberate violation and allowed a valid variation. Link the actual CI run from Jira.

See the [work laptop runbook](work-laptop-runbook.md) for prerequisites, install cleanup and optional local transcript capture.
