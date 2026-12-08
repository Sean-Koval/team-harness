---
name: github-pr
description: Use when finishing work that becomes one or more pull requests, when writing a PR description, when answering review comments, or before merging. Covers who opens the PR on each surface, the title and body contract the PR check enforces, change-set descriptions, the merge rule, and what never to do on GitHub.
---

# Pull requests

One ticket, one branch, one PR for each changed repository. Everything is reviewed in GitHub. The work-system PR check
fails any PR that breaks the contract below, whichever surface opened it.

## Who opens it

- **In a hangar job:** hangar pushes and opens the PR as its GitHub App, with the key in the branch and the title. In
  a change set, it opens one PR per changed repository and links them. You end your turn with the description below.
  Don't open PRs yourself with `gh` or the `github` MCP server's write tools, so that the links, trailers and landing
  order stay right.
- **In a local or cloud session:** push the branch and open the PR yourself:

  `gh pr create --draft --title '<KEY>: <what changes>' --body-file <file>`

  Mark it ready for review once the repository's checks pass, unless it carries the label `needs-owner-review` or
  its body has an `Owner review:` line (read both: `gh pr view <n> --json labels,body`). That PR stays a draft until
  the ticket's owner has reviewed it and marks it ready: never mark it ready, remove the label, drop its `Owner review:` line
  or open a new PR for its branch yourself. In a cloud session whose branch name was assigned,
  keep that branch: the title and the `Jira:` line link the PR.

## The contract

- **Title:** `<KEY>: <what changes>`, under 72 characters.
- **Body:** use the repository's PR template when it has one. Otherwise, in this order:
  - `Jira: <KEY>` on its own line, with the same key as the title.
  - `Docs: <files or Confluence page you updated, or "none needed - why">` (`work-docs`).
  - `Decision: <KEY>`, only when the PR implements a Decision that binds code; the PR then adds the ADR.
  - **What and why:** two to five lines, about this repository's change only.
  - **Depends on:** in a change set, what this PR needs from the sibling PRs ("needs database's migration 0042 merged
    first"), or "none".
  - **How it was verified:** the commands you ran in this checkout and what they showed; for a UI change, link the
    walkthrough video from CI (the verify-<app> skill's). The PR check fails a source change whose section is empty.
  - **Risk and rollout:** migrations, flags, resources created, anything a reviewer must do.
  - **Not done:** anything in the ticket you left out, and why.

## Approvals

Every PR goes through the company's review steps: use the `release-approvals` skill once the PR is open. It files one approval ticket per gate the company's org overlay declares (`org-process` describes the flow), adds each gate's line to the PR body, and drafts a review request that a person posts.

## Checks and reviews

- Before you open or update the PR, delegate a lint-style review of the branch's diff to the `review-lint`
  subagent (it runs on claude-opus-5-5), and fix what you confirm. It checks the contract above and mechanical
  mistakes; correctness and design stay with you and the reviewers.
- Run the repository's required checks in one call from its root: `python <this skill>/scripts/run_checks.py`, with
  the path to this skill's folder. It runs `--check NAME=COMMAND`, else `ai-dlc.toml`'s required
  `[checks.commands]`, else the `## Verification` list in `AGENTS.md`. It prints one line per check, the tail of each
  failure and a summary, and exits non-zero when a check fails. On Windows the commands run under cmd.exe.
- After a push, wait for CI with one call, not by polling: `python <this skill>/scripts/wait_ci.py [<PR>]`. It returns
  when the checks finish, one fails or 30 minutes pass (`--timeout`), with the failed job's log tail. It only reads
  the PR. Exit 1 is a failure, 2 a timeout or no checks, 3 a `gh` error.
- If a check fails, read its log, fix the cause and push. Re-run a check once only when its log shows an
  infrastructure failure, and say so in the PR.
- Answer every review comment, with a commit that addresses it or a short reason you disagree.
- Never approve your own PR, dismiss a review, push to `main`, push to another repository's branch, or change branch
  protection.

**Merging: never.** You never merge, approve a PR, enable auto-merge or dismiss a review at work. The approvers the company's org overlay declares approve (or merge) the PR from their gate tickets (`release-approvals`); hangar lands change sets only after each repository's own approvers approve. The hook refuses `gh pr merge`.
