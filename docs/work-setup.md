# The plan for setting up at work

This is the one ordered plan for bringing the suite into a work team. Do the parts in order. Parts 1 and 2 are the
team's; parts 3 and 4 are the maintainer's own tools; part 5 is later work on the harness itself. It replaces the
earlier readiness and toolkit-review notes.

For a first integrated trial on the maintainer’s Mac, follow [One real ticket on the work Mac](work-mac-pilot.md). It runs the company flow, one product change and the evidence checks before a team-wide install.

| Part | Who it's for | State |
| --- | --- | --- |
| 1. Team harness | everyone | built; Windows hooks unproven |
| 2. The team's flow | the team, run by the maintainer | built; needs the team's written flow |
| 3. Work Copilot | the maintainer only | proof of concept |
| 4. Second brain | the maintainer first | built for one person; team adoption open |
| 5. Practices from pstack | the harness | ticketed, not built |

## 1. Install the team harness

Each person installs one Claude Code plugin with one command, and Claude Code keeps it updated. It carries the
skills, subagents, hooks and the Jira, Confluence and GitHub servers. A server someone already signed in to at the
same address is used as it is.

Follow [Install the harness for your team](team-install.md). Prove it on one Windows machine before the rest: the
work-system hook should block `git push --force` there too.

## 2. Merge the team's flow

The team's flow lives on the work machine: the written steps, the work skills already in use and past tickets. The
`merge-team-flow` skill reads them there and writes the org overlay in a private copy. It asks wherever the sources
are silent. It drafts the infosec and other approval tickets for you to file, and files nothing itself.

This is step 3 of [Install the harness for your team](team-install.md#3-merge-your-teams-flow). Publish the plugin
after it, so the team installs the merged flow.

## 3. Try Work Copilot on your own Mac

Work Copilot is a personal triage view: what needs you, what you're waiting on, and drafts you send yourself. It
isn't part of the team install. It never sends a message or changes a work system.

Start with fictional data, then point it at a work-only folder:

```sh
uv tool install git+https://github.com/Sean-Koval/work-copilot
work-copilot smoke
work-copilot --timezone America/New_York serve --vault ~/work-vault
```

Its company connections are not built. Jira, GitHub and Confluence come in only as JSON exports. The Symphony
connection was tested only against a fake server. Use it alone for two weeks before deciding whether it earns more.

## 4. Start the second brain

Decisions, conventions and lessons live as records in a git knowledge repository, reviewed by pull request. ai-dlc
defines the record format and reads it; Confluence is a view rendered from the records, never edited by hand.

| Built | Not built or not proven |
| --- | --- |
| The record format, the git provider and record search | A team knowledge repository and its sign-off (KAN-445) |
| Capture from sessions, and `extract-records` proposing records | Removing the old note format (KAN-453) |
| Rendering records to Confluence | Any of it on Windows: it needs ai-dlc |
| The `knowledge-context`, `query-knowledge` and `whats-next` skills | |

The knowledge skills read through ai-dlc, which stays out of the team install. So start it on your own Mac with the
[knowledge quickstart](knowledge/quickstart.md). Bring the team in once a Windows path exists. KAN-416, KAN-434 and
KAN-454 track the work.

## 5. Port practices from pstack

pstack is Lauren Tan's skill set. Don't install it for the team: it merges PRs and opens them ready, which the work
harness forbids. Port its ideas into `shared/work-system/` instead, one ticket at a time:

| Ticket | What it adds |
| --- | --- |
| KAN-572 | A `Codify:` tag on review findings, collected weekly into lessons |
| KAN-573 | A required `Verified:` block in the PR, checked against CI |
| KAN-574 | Ruff and pyright in the harness's own checks |
| KAN-571 | The work-system PR check, shared with the other repositories |
| KAN-570 | A `land` workflow that merges only when checks pass and no owned path changed |

A repository check for each repeated mistake, and a verify skill per service, come after these.

## Later

flightdeck measures sessions, and the trace compiler turns traces into evaluations. Add them once a few tickets have
run through parts 1 and 2. There is nothing to measure before that.

## Out of scope

The FDE scaffold in ai-dlc stays out. Its publishing to Confluence was never built.
