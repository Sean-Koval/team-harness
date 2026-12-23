# Install the harness

This is the only page with install steps; every other page links here. There are two routes, and the first loop uses the first.

| When | Route |
| --- | --- |
| The first loop | The project install: pinned to one commit, in one work repository, checked by the doctor |
| From the second loop | [The team plugin](#from-the-second-loop-the-team-plugin): one install per machine, updated by Claude Code |

A maintainer prepares the company's private copy once. Then each engineer installs from it.

## Maintainer: prepare the private copy

### 1. Install the tools

Install Git, Python 3.10 or later with PyYAML, Claude Code and the GitHub CLI from your company's approved sources.

```sh
git --version && python3 -c "import yaml" && claude --version && gh auth status
```

### 2. Make the private copy

Create an empty private repository in your company's GitHub organization. Company content never goes to the public repository, so turn off pushing there.

```sh
git clone https://github.com/Sean-Koval/team-harness.git ~/src/team-harness
cd ~/src/team-harness
git remote set-url --push origin DISABLED
git remote add company <the private repository's git URL>
git push -u company main
python3 scripts/flow_merge.py preflight
```

Preflight prints `ok` when no push remote is public and the history is complete.

### 3. Merge your team's flow

Open Claude Code in the copy and ask for the merge. Name your org and where your team's written flow lives.

```text
/merge-team-flow Our org is acme. Our flow is in ~/Documents/team-flow.md.
```

The skill reads the flow, your work skills and one past example of each approval ticket. It uses the Jira, Confluence and GitHub connections you already have, and changes nothing there.

It writes your tickets, gates, reviewers and review request into `orgs/acme/`, with a flow map of every step. It asks you wherever the sources are silent. It never files a ticket or sends a message.

### 4. Prove it on one ticket

The skill walks a recent ticket through the gates and drafts each approval ticket. Check the gates against what really happened. File any draft yourself.

```sh
python3 scripts/flow_merge.py status orgs/acme
python3 scripts/flow_merge.py dry-run orgs/acme --work-key KEY-123 --label <label> --path <changed/path>
```

### 5. Build and commit the company candidate

Merge the overlay into the copy's `main`, then build from it. Repeat this after every change to the copy. Until the build is committed, the installer refuses, because it would install the public placeholder instead of your flow.

```sh
git switch main && git pull
python3 scripts/build_generated.py
git add -A harnesses channels.yaml environments
git commit -m "Build the company candidate"
git push
```

If the copy runs the `generated` workflow, it commits this build after each merge, so pull instead. Give engineers the copy's URL and this commit.

## Everyone: install in one work repository

Install the tools from step 1 and clone the private copy to `~/src/team-harness`. On Windows, use the python.org installer, which adds `py`.

Run these in the **work repository**, with its own test command in place of `make test`. They preview, apply and check the install.

macOS:

```sh
harness_repo="$HOME/src/team-harness"
harness() { python3 "$harness_repo/scripts/install_local.py" "$harness_repo/harnesses/work-default" --scope project --channel candidate "$@"; }
harness --test-cmd "make test"
harness --test-cmd "make test" --apply
harness --check
```

Windows (PowerShell):

```powershell
$harnessRepo = Join-Path $HOME 'src/team-harness'
$workHarness = Join-Path $harnessRepo 'harnesses/work-default'
$installer = Join-Path $harnessRepo 'scripts/install_local.py'
py -3 $installer $workHarness --scope project --channel candidate --test-cmd "make test"
py -3 $installer $workHarness --scope project --channel candidate --test-cmd "make test" --apply
py -3 $installer $workHarness --scope project --channel candidate --check
```

Expect `clean: work-default@candidate`. Add `--gitignore` to the apply to keep the install out of your pull requests.

Connect Jira and Confluence, then sign in to `atlassian` through `/mcp` in Claude Code. The preview prints the GitHub line, if your team uses that server.

```sh
claude mcp add --scope project --transport http atlassian https://mcp.atlassian.com/v1/mcp
```

Last, run the doctor.

macOS:

```sh
python3 "$harness_repo/scripts/doctor.py" "$harness_repo/harnesses/work-default" --scope project --skip capture --skip mcp:ai-dlc --test-cmd "make test"
```

Windows (PowerShell):

```powershell
py -3 (Join-Path $harnessRepo 'scripts/doctor.py') $workHarness --scope project --skip capture --skip mcp:ai-dlc --test-cmd "make test"
```

Add `--skip mcp:github` if your team doesn't use that server, and `--github-host` for GitHub Enterprise. If it asks for `ATLASSIAN_MCP_AUTHORIZATION`, sign in through `/mcp` instead.

Its `org` line must name your company. To see the guard work, ask Claude Code to run `git push --force`: the work-system hook blocks it. Fix what it lists for Claude Code, hooks, the channel and access before you start. Then work [your first ticket](first-loop.md).

To upgrade, pull the approved commit and repeat the preview, apply and check. To remove the harness, run the installer with `--scope project --uninstall`.

## From the second loop: the team plugin

The plugin carries the same skills, subagents, hooks and servers. Its Windows hooks are unproven, so try one Windows machine first. The maintainer creates an empty private repository, such as `team-plugins`, clones it, and builds into it after step 5.

```sh
python3 scripts/build_plugin.py harnesses/work-default --out ~/src/team-plugins --url <its git URL> --commit
git -C ~/src/team-plugins push
```

A plugin can't carry permission rules. Copy the deny rules from `team-plugins/settings.json` into each work repository's `.claude/settings.json`, in an ordinary PR.

Each person first removes the project install, then installs the plugin once per machine:

```sh
gh auth login && gh auth setup-git
claude plugin install work-harness --marketplace <the team-plugins git URL>          # macOS
claude plugin install work-harness-windows --marketplace <the team-plugins git URL>  # Windows
```

In Claude Code, open `/plugin`, then Marketplaces, then `team-harness`, and choose Enable auto-update. To update by hand, run `claude plugin marketplace update team-harness`, then `claude plugin update work-harness@team-harness`.

## ai-dlc and Work Copilot stay out

The harness works without them. A maintainer can add either to their own machine later, as [the setup plan](work-setup.md) says.
