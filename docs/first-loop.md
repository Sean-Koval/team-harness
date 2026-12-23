# Your first ticket with Claude Code

Pick one low-risk Jira ticket with clear acceptance criteria and a test command.

- **Maintainer.** Prepare the company's private copy with [Install the harness](team-install.md#maintainer-prepare-the-private-copy). To bring in an existing work skill, use the [team adoption guide](adopt-work-skills.md).
- **Engineer.** Use the approved revision in one company repo. The first loop uses the team harness only.

## Check the install

Use company accounts for Claude Code, GitHub and Atlassian. Keep work files on company systems.

First follow [Install the harness](team-install.md#everyone-install-in-one-work-repository). Then run this in the **work repository**. On Windows, use the PowerShell check on that page.

```sh
harness_repo="$HOME/src/team-harness"
python3 "$harness_repo/scripts/install_local.py" "$harness_repo/harnesses/work-default" --scope project --channel candidate --check
```

Expect `clean: work-default@candidate`. The check reads every file the install wrote under `.claude/`, including `.claude/skills/org-process/SKILL.md` and `.claude/skills/release-approvals/SKILL.md`. It fails and names the file when one is missing or edited. It also fails when the install lacks your company's flow.

Read those two skills once against your team's real process. The public example files zero approval tickets. Resolve problems with Claude Code, hooks, the channel, or required GitHub and Atlassian access before starting. In Claude Code's `/mcp`, open a known ticket to prove the sign-in.

## Work the ticket

```sh
claude
```

Ask Claude Code to “Pick up KEY-123. Read our org process, make the change, run the ticket’s checks and prepare the PR for review.” Substitute your Jira key.

The agent creates a keyed branch, makes and tests the change, and opens a draft PR. Check `git status` and stage only the ticket's files.

Inspect the owning code first. If a feature bypasses a working shared button, make lint reject the direct import. Verify the design-system wrapper can still import the primitive.

Label a known standards ticket `standards-change`. Check that the bound single-issue read delivered `implement-standard` before the next affected action. If a rule emerges mid-ticket, look for a timely skill read. After a miss, open the skill before editing and record the manual recovery. [Where to put a team standard](working-with-standards.md)

## Review the PR

- Check the keyed title, `Jira:` and `Docs:` lines, diff and tests. Check rollout and rollback where relevant.
- The agent files or reuses agent-owned approval tickets and adds their links and gate lines. For approval on the work ticket, check the PR link there.
- Check the gate summary against the installed company process. Verify each applicable SRE, database or architecture approval at the stage its owner requires. Keep any unverified requirement with its human owner and follow the company’s merge rules.
- Read and post the drafted review request. A person approves and merges.

For a pilot handoff, give a second engineer an ordinary new-caller ticket without naming the skill. Record whether they found the rule in time and whether the ordinary PR check caught a deliberate violation and allowed a valid variation. Link the actual CI run from Jira.

See the [work laptop runbook](work-laptop-runbook.md) for what the install changes and optional local transcript capture.
