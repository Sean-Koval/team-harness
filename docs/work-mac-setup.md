# Set up the harness on your work Mac

This is the whole setup, in order, from a clean work Mac to your first ticket. Each step ends with a check that tells you it worked. Steps 1 to 6 are required. ai-dlc, in step 7, is optional.

At the end, Claude Code in your work repository runs the `work-default` harness with your team's own flow. It uses the Jira, Confluence and GitHub connections you already have.

## 1. Install the tools

Install Git, Python 3 with PyYAML, Claude Code and the GitHub CLI from your company's approved sources. Set `HTTPS_PROXY` and `SSL_CERT_FILE` if your network needs them.

```sh
git --version && python3 -c "import yaml" && claude --version && gh auth status
```

## 2. Check your existing connections

Your Jira, Confluence and GitHub servers, already signed in with OAuth, are what the harness uses. They are not a new access request.

```sh
claude mcp list
```

The harness expects servers named `atlassian` and `github`. Their endpoints are in `bindings/work-default.yaml`. If yours have other names or endpoints, the merge skill in step 4 sorts that out with you.

## 3. Get the private copy

Clone team-harness with its full history. Company content never goes to the public repository, so turn off pushing there. KAN-605 decides where the team's shared private copy lives. Until then, this laptop-only copy is enough.

```sh
git clone https://github.com/Sean-Koval/team-harness.git ~/src/team-harness
cd ~/src/team-harness
git remote set-url --push origin DISABLED
python3 scripts/flow_merge.py preflight
```

Preflight prints `ok` when no push remote is public and the history is complete.

## 4. Merge your team's flow

Open Claude Code in the private copy, then ask for the merge. Name your org and where the flow your team wrote lives.

```sh
cd ~/src/team-harness && claude
```

```text
/merge-team-flow Our org is acme. Our flow is in ~/Documents/team-flow.md.
```

The skill reads the flow doc, your existing work skills and one recent example of each approval ticket. It reads through your existing connections and changes nothing in them.

It writes your org's tickets, gates, reviewers and review request into `orgs/<org>/`. It also writes a flow map with one row per step. It asks you wherever the sources are silent. It never files a ticket or sends a message.

```sh
python3 scripts/flow_merge.py status orgs/acme
```

Status prints `ok` when every step has a home and nothing is left from the public example.

## 5. Prove it on one ticket

The skill walks a recent ticket you know through the gates. It then drafts each approval ticket, such as the infosec review, from your team's own requirements. Check that the gates match what really happened on that ticket. File the drafts yourself if you want them.

```sh
python3 scripts/flow_merge.py dry-run orgs/acme --work-key KEY-123 --label <label> --path <changed/path>
```

## 6. Build and install into the work repository

Build the harness with your overlay. Then install it into your work repository at project scope. Use the repository's own test command in place of `make test`.

```sh
h=~/src/team-harness
python3 $h/scripts/build_generated.py
cd ~/src/<work-repository>
python3 $h/scripts/install_local.py $h/harnesses/work-default --scope project --channel candidate --apply
python3 $h/scripts/install_local.py $h/harnesses/work-default --scope project --channel candidate --check
python3 $h/scripts/doctor.py $h/harnesses/work-default --scope project --skip capture --skip mcp:ai-dlc --test-cmd "make test"
```

Doctor prints one line per check. The `org`, `mcp:atlassian` and `mcp:github` lines should read `ok`. Any `fix` line names its fix. Keep the build uncommitted in a laptop-only copy. In a copy with CI, main builds it after each merge.

## 7. Optional: add ai-dlc

The harness works without ai-dlc: its skills use your Jira and GitHub connections directly. ai-dlc adds work records, its tracker and knowledge tools, and `ai-dlc work finish`. That last check confirms CI after a merge.

It was left out of the team rollout for two reasons. It needs mise, uv, Python 3.12 and Node. It has no native Windows install, so Windows teammates can't follow yet. On your Mac it works.

```sh
git clone https://github.com/Sean-Koval/ai-dlc.git ~/src/ai-dlc
cd ~/src/ai-dlc && sh scripts/bootstrap.sh --source
export PATH="$HOME/.local/share/ai-dlc/bootstrap/bin:$PATH"
ai-dlc doctor
```

Add its server with the `claude mcp add ai-dlc` line the installer printed. Then run doctor again without `--skip mcp:ai-dlc`. It names anything still missing.

## 8. Work your first ticket

Follow [Work the ticket](first-loop.md#work-the-ticket) and [Review the PR](first-loop.md#review-the-pr). The [laptop runbook](work-laptop-runbook.md) covers Windows, cleanup and local capture.
