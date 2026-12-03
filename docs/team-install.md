# Install the harness for your team

Your team gets the harness as one Claude Code plugin. Each person installs it once with one command, and Claude Code keeps it updated. The plugin carries the skills, subagents, hooks and the Jira, Confluence and GitHub servers.

One maintainer builds it first, from a private copy of team-harness with the team's own flow merged in. Teammates never need that copy.

## Maintainer: build it once

### 1. Install the tools

Install Git, Python 3 with PyYAML, Claude Code and the GitHub CLI from your company's approved sources.

```sh
git --version && python3 -c "import yaml" && claude --version && gh auth status
```

### 2. Get the private copy

Clone team-harness with its full history. Company content never goes to the public repository, so turn off pushing there.

```sh
git clone https://github.com/Sean-Koval/team-harness.git ~/src/team-harness
cd ~/src/team-harness
git remote set-url --push origin DISABLED
python3 scripts/flow_merge.py preflight
```

Preflight prints `ok` when no push remote is public and the history is complete.

### 3. Merge your team's flow

Open Claude Code in the copy and ask for the merge. Name your org and where your team's written flow lives.

```text
/merge-team-flow Our org is acme. Our flow is in ~/Documents/team-flow.md.
```

The skill reads the flow, your existing work skills and one past example of each approval ticket. It reads through the Jira, Confluence and GitHub connections you already have, and changes nothing there.

It writes your tickets, gates, reviewers and review request into `orgs/acme/`, with a flow map of every step. It asks you wherever the sources are silent. It never files a ticket or sends a message.

```sh
python3 scripts/flow_merge.py status orgs/acme
```

### 4. Prove it on one ticket

The skill walks a recent ticket through the gates and drafts each approval ticket, such as the infosec review. Check the gates against what really happened. File any draft yourself.

```sh
python3 scripts/flow_merge.py dry-run orgs/acme --work-key KEY-123 --label <label> --path <changed/path>
```

### 5. Publish the plugin

Create an empty private repository in your company's GitHub organization, such as `team-plugins`, and clone it. Then build into it and push. Repeat this step after each change to the copy.

```sh
python3 scripts/build_generated.py
python3 scripts/build_plugin.py harnesses/work-default --out ~/src/team-plugins --url <its git URL> --commit
git -C ~/src/team-plugins push
```

A plugin can't carry permission rules. So copy the deny rules from `team-plugins/settings.json` into each work repository's `.claude/settings.json`, in an ordinary PR. They apply to everyone who clones it.

## Everyone: install once per machine

Install Git, Python 3 and Claude Code. On Windows, use the python.org installer, which adds `py`. Then let Git use your GitHub sign-in, so the private repository installs and updates without a prompt.

```sh
gh auth login && gh auth setup-git
claude plugin install work-harness --marketplace <the team-plugins git URL>          # macOS
claude plugin install work-harness-windows --marketplace <the team-plugins git URL>  # Windows
```

In Claude Code, open `/plugin`, then Marketplaces, then `team-harness`, and choose Enable auto-update. Each session then updates the plugin as it starts. Open `/mcp` and sign in to `atlassian` and `github` if they aren't signed in already. A server you already signed in to at the same address is used as it is.

To check it, open Claude Code in a scratch repository and ask it to run `git push --force`. It should answer that the work-system hook blocked it.

To update by hand: `claude plugin marketplace update team-harness`, then `claude plugin update work-harness@team-harness`.

## ai-dlc stays out of the team install

The harness works without ai-dlc: its skills use Jira and GitHub directly. Most of what ai-dlc adds overlaps the harness's own skills. It also needs mise, uv, Python 3.12 and Node, and has no Windows install.

Its one unique piece is `ai-dlc work finish`, which closes a ticket only with CI evidence. That belongs in the harness later. A maintainer can still add ai-dlc to a Mac as a personal tool, from its [get-started guide](https://github.com/Sean-Koval/ai-dlc/blob/main/docs/workflows/get-started.md).

## Next

Work a first ticket with [Work the ticket](first-loop.md#work-the-ticket) and [Review the PR](first-loop.md#review-the-pr).
