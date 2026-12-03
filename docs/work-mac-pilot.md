# One real ticket on the work Mac

Use this for the maintainer's first end-to-end trial of Team Harness, AI-DLC and Work Copilot. Allow one setup change and one small product ticket. The product ticket should have a reviewer, an observable rule and one legitimate exception. A good first example is Cancel returning keyboard focus to the opener, with a documented fallback when the opener disappears.

```text
Company Confluence + past ticket → reviewed company flow in private Team Harness
                                  ↓
Jira ticket → fresh Claude session in the product repo → owning code + ordinary check
     ↑          ↑                         ↓
     |     approved Source and spec       draft PR → hosted check → human review
     |     (Work Copilot + AI-DLC)                                  ↓
     └───────────────── evidence, decision and next owner ──────────┘
```

## 1. Put each piece on the right machine

| Piece | What you actually need on the work Mac |
| --- | --- |
| Product | Clone **one company product repo**. Run Claude and the product's normal verification command here. Pick a repo where the same command already runs on PRs. |
| Team Harness | Use one approved **private, full-history** checkout. As maintainer you turn the company flow into a candidate here. Install that candidate into the product at **project scope** for this trial. Save the Git commit. |
| AI-DLC | Install the CLI from one reviewed source checkout, using `sh scripts/bootstrap.sh --source`. Keep the checkout used by that installation. Use the exact executable it prints. The `--knowledge` bootstrap is a separate user-scope harness install. |
| Work Copilot | Set `WC_SHA` to the team's reviewed commit, then install the CLI using `uv tool install "git+https://github.com/Sean-Koval/work-copilot.git@$WC_SHA"` (or the approved internal source). It needs its own work-only data directory and Markdown vault. A source checkout is optional. |
| Knowledge records | Clone the approved **private knowledge repo**, separately from the product. Use a pilot branch for new records. For loop one, use approved team material. A disposable knowledge clone with a fictional Source can rehearse the connection while approval is pending. |
| Services | Use existing company Jira, Confluence, GitHub and the approved Claude Code model route. The Confluence flow page stays where its owner maintains it. Work Copilot can ingest an approved note or export. A working Jira connection in Claude does not give Work Copilot a company connector. |

Hangar, Flightdeck, pstack, a cloud runner and a private plugin marketplace are unnecessary for this project-scoped trial. The [team plugin](team-install.md) is a separate delivery path for later teammates. Choose one delivery path in this test project so you know which hooks and skills fired.

Get the manager or infosec decision covering work credentials, data, readers and retention before capturing real work in Work Copilot or retaining a transcript. Keep all company identifiers, evidence and raw text in approved company locations. A local-only working copy on the company Mac can serve a first trial where approved. Use company-owned private distribution before the second engineer installs.

## 2. Convert the existing flow once

1. In the private harness checkout, run `python3 scripts/flow_merge.py preflight`. Open Claude there. Give `/merge-team-flow` the **work Confluence page URL** (or approved local file), the specific existing skills, a representative past approval ticket for each relevant gate, and a PR that passed those gates.
2. Review `orgs/<org>/flow-map.md` with the process owner. For each rule record its source, trigger, stage, who files and who approves. Resolve open questions. Put actual ticket types and gates in `org.yaml`, instructions for human handoffs in `org-process`, and reusable UI or protocol behavior in the owning product component or library. [Worked skill migration](adopt-work-skills.md)
3. Set the `work-default` org binding. Once the real values are reviewed, set `placeholder: false`. Run `python3 scripts/flow_merge.py status orgs/<org>`. Use `flow_merge.py dry-run` with the old ticket's actual labels, issue type, repo and changed paths. Compare the planned gates to what happened. Also dry-run a ticket where the gate should be absent. These are simulations. The designated people still perform real approvals.
4. Build and check the overlay with `python3 scripts/build_generated.py` and `python3 scripts/sync_shared.py --check`. For a source PR, restore generated output before committing, then use the clean company revision **after its candidate build**. In the product repo, check that the ordinary PR job runs and is required where applicable. If using `work-system-pr` for approvals, its `org-file` must already exist in the product PR's **base commit** and its CI identity must be able to verify the gate. [Overlay build](../orgs/README.md) · [Flow rehearsal commands](team-install.md#4-prove-it-on-one-ticket)

You can leave the existing Confluence process untouched. For onboarding, one company **Start here** page can link to the owner, approved install revision, this runbook, and the finished example PR. Keep executable checks with the code and the pilot's changing status on its Jira ticket.

## 3. Install into one product and prove the connections

Start in a terminal using the company accounts. Replace the paths, host and example command below. Use unsynced directories approved for work material. Keep these settings in the shell you use to start Claude.

```sh
PRODUCT=/absolute/path/to/company-product
HARNESS=/absolute/path/to/private-team-harness
AI_DLC=/absolute/path/printed/by/bootstrap/ai-dlc
export KNOWLEDGE_REPO=/absolute/path/to/private-knowledge
export WORK_COPILOT_DATA_DIR=/absolute/path/to/work-copilot-data
VAULT=/absolute/path/to/work-only-markdown
CHECK='make test'
export PATH="$(dirname "$AI_DLC"):$PATH"
cd "$PRODUCT"
command -v ai-dlc
gh auth status --hostname YOUR_COMPANY_GITHUB_HOST
python3 -c 'import sys, yaml; assert sys.version_info >= (3, 10)'
```

Use the [AI-DLC consumer setup](https://github.com/Sean-Koval/ai-dlc/blob/main/docs/workflows/work-computer-setup.md) from the reviewed revision. Check `"$AI_DLC" doctor` outside a repo. In an adopted product, `"$AI_DLC" project onboard --root "$PRODUCT"` shows its existing plan. For a fresh product add `--preset generic --agent-client claude-code`, review the proposed adoption, then apply the needed product setup in its own PR. The planner only reports actions. Preserve the product's existing checks and leave the AI-DLC Jira tracker disabled for this trial.

```sh
cd "$PRODUCT"
install_work() {
  python3 "$HARNESS/scripts/install_local.py" "$HARNESS/harnesses/work-default" \
    --scope project --channel candidate --test-cmd "$CHECK" --gitignore "$@"
}
install_work
install_work --apply
install_work --check
```

Expect `clean: work-default@candidate`. Record `git -C "$HARNESS" rev-parse HEAD` and the installed `revision` and `harness_digest` from `.claude/team-harness.json`. Inspect the installed company `org-process`. An unexpected org or digest means the install should be fixed before taking a work ticket.

Run `work-copilot smoke`. For a fresh pilot vault and store, run `work-copilot --data-dir "$WORK_COPILOT_DATA_DIR" init --wizard --vault "$VAULT" --project-id work-pilot --project-name "Work pilot"`. Follow the harness installer’s printed **overlay render and apply** steps for the private org. Start `work-copilot --data-dir "$WORK_COPILOT_DATA_DIR" serve --vault "$VAULT"` and leave it running. Open the local dashboard at `http://127.0.0.1:8765`. Vault capture can regenerate a project wiki, so choose a dedicated pilot vault.

From another terminal with the same environment, in the product repo, inspect `claude mcp list` and register only missing entries following the [three-tool connection runbook](../evals/three-tool-pilot/connect.md). Run `claude mcp get ai-dlc`. The project binding launches `ai-dlc mcp serve` on PATH. Start Claude from the shell where `command -v ai-dlc` matches the bootstrap executable. Work Copilot's local registration saves the data directory at registration time. If it points elsewhere, replace that pilot-owned entry using the correct directory. Sign into the approved Atlassian connection through `/mcp`. A CI service identity is separate.

| Probe from the product repo | Evidence to collect before building |
| --- | --- |
| Company access | Read the intended Jira issue by key, open the governing Confluence page, and read the intended GitHub repo. Check project, page and repo identities. |
| Work Copilot | Capture a pilot Markdown note in the dashboard. Mark its approved line, e.g. `>> KEY-123 Cancel restores focus to the opener.` Add a second, unmarked fictional control line. In a fresh session ask Claude to use Work Copilot's `search_context` and `get_source`, and cite the passage and revision. Run `work-copilot --data-dir "$WORK_COPILOT_DATA_DIR" doctor --vault "$VAULT"`. |
| AI-DLC | Run `"$AI_DLC" knowledge check "$KNOWLEDGE_REPO"`. Set `KNOWN_ID` to an existing approved record. Compare `"$AI_DLC" knowledge records get "$KNOWN_ID" --root .` with the same command using `--root "$KNOWLEDGE_REPO"`. Then ask Claude's AI-DLC `knowledge_get` for that ID and source. An explicit Git provider location takes precedence over `KNOWLEDGE_REPO`. Investigate missing or mismatched records in the product's provider configuration. |
| Harness | Run the command below. Check the org, hooks, channel, tool bindings and ordinary test command. Keep each unresolved finding with an owner. `--skip capture` skips the doctor's capture-tool checks. Claude Code's transcript settings and installed session-end hooks operate separately. |

```sh
python3 "$HARNESS/scripts/doctor.py" "$HARNESS/harnesses/work-default" \
  --scope project --skip capture --test-cmd "$CHECK"
```

**To prove the handoff between the two tools**, set `EXPORT_CHECKOUT` to a separate private knowledge worktree for intake. Keep `KNOWLEDGE_REPO` pointed at the clean, reviewed clone used by the product. Use a dedicated pilot data directory containing just the approved input. Set `OWNER` and `SINCE` to the record owner and an ISO timestamp with timezone before the capture. The destination's `knowledge.toml` determines which projects it can receive.

```sh
work-copilot --data-dir "$WORK_COPILOT_DATA_DIR" export \
  --to "$EXPORT_CHECKOUT" --owner "$OWNER" --scope team --since "$SINCE"
git -C "$EXPORT_CHECKOUT" status --short
```

1. Inspect the export's written and skipped entries and raw evidence. Expect the approved marked line and no unmarked control text. Record the new Source ID and verify its citation to the original Work Copilot note.
2. Give [extract-records](knowledge/quickstart.md#4-extract-the-records) the exported inbox file. Review the proposed processed Source under `team/sources/` for this team-scoped example. Verify its cited evidence is available under the approved retention policy. In the **review checkout containing the proposed files**, run `"$AI_DLC" knowledge check . --json` from the repository root so its configured check roots resolve correctly.
3. Keep the intake Markdown in the intake worktree. The reviewed branch should expose one processed Markdown record with that ID. If both raw and processed Markdown reach the read clone, lookup can return an ambiguous ID. Inspect the two paths and reconcile with the knowledge owner. Preserve the raw evidence file according to policy.
4. After a person reviews and merges the records PR, update the product's clean knowledge clone. From the product, fetch **that processed Source's ID** through AI-DLC CLI and MCP. Confirm the processed path, original citation and marked passage. Reading an uncommitted inbox entry demonstrates access only. If the pilot lacks an approved knowledge repo, mark the handoff pending.

## 4. Run the ticket and challenge the result

1. **Specify.** In Jira and its linked product spec, record the observable promise, legitimate exception, ordinary test command and decision owner. Cite the governing company page and reviewed Source. Use the ticket's AI-DLC work record. To start one locally, run `"$AI_DLC" work new "$WORK_ID" --root "$PRODUCT" --title "$TITLE" --scope "$SCOPE" --acceptance "$ACCEPTANCE" --requires-spec` with the ticket's agreed values. Link the local spec path under `[artifacts]` in that record and run `"$AI_DLC" work validate "$WORK_ID" --root "$PRODUCT"`. Resolve an undecided promise with its owner.
2. **Build.** Pick the intake you want to test and record it. For a known shared rule, label it `standards-change`. In a fresh product session say **“Pick up KEY-123, implement the agreed behavior, run our checks and prepare a draft PR.”** Observe the agent's first affected edit. On the marked path, check that the bound single-issue read delivered the full installed `implement-standard` skill before that edit. For natural discovery, use an independently relevant unmarked ticket and omit the skill name. Record any manual prompt separately.
3. **Review the implementation.** Ask the reviewer, “Which criterion could appear to pass while the behavior is wrong? Show me the ordinary check.” For Cancel, inspect the shared dialog and a real caller. Break focus restoration on an approved scratch PR that runs the normal hosted workflow. Save the failing revision, job URL and failure reason. Restore the fix, exercise the missing-opener exception, and save the passing revision and hosted job. Use a scoped lint check if a caller can bypass a working component.
4. **Close.** Check that the CI run covers the tested head and the actual gate summary matches the private process. A person handles human-owned tickets, posts the review request, approves and merges. Link the merged product PR and verification on Jira. If using a protected gate with unverifiable Jira evidence, record the blocker and resolve it through the designated owner.

## 5. Keep one receipt and tune one thing

Copy this into the **company pilot ticket**. Keep links inside the approved company boundary. Record an unobserved item as **unknown**.

| Record | Fill in after the session |
| --- | --- |
| Setup | Company harness commit, installed revision and digest, AI-DLC and Work Copilot refs, product repo, redacted doctor findings |
| Governing evidence | Confluence page/version, spec or decision, Work Copilot source and matching AI-DLC record |
| Agent behavior | Marked or unmarked, skill body delivered or opened, time/order relative to first affected edit, correct owning file, any human nudge |
| Enforcement | Normal check command, deliberate failing SHA/job, allowed exception and passing SHA/job, human approvals and merged PR |
| Cost of the loop | Elapsed time, interventions, rework, optional approved usage totals, one follow-up with owner and a repeatable test |

**No trace upload is required.** A reviewer can observe ordering in the live session and record it. On macOS the harness's session-end hook can write token counts, estimated cost and ticket/session identifiers to `~/Library/Application Support/work-system/usage.jsonl`. To direct those summaries to an approved work location, set `SESSION_USAGE_LOG` to its absolute path before starting Claude. A missing estimate is unknown.

For an approved transcript, identify the single matching Claude Code JSONL under `~/.claude/projects/`, keep it in the approved local location, and record a local reference and retention owner. For optional local normalization and timing, follow the [trace import and query commands](work-laptop-runbook.md#review-and-measure-a-session). The usage summary cannot establish which skill arrived before an edit. Use the actual event order or mark that observation unknown.

Tune where the evidence first failed. A wrong default belongs in the component or library. A locally green violation belongs in the validator. A local failure missed by the PR belongs in CI. Working checks that the agent repeatedly overlooks point to the template, skill description or intake hook. Rerun the same violation and allowed case after the repair. A second engineer taking a new caller without hints is the next test of repeatability. One successful ticket proves that case.

After the trial, use the [project cleanup instructions](../evals/three-tool-pilot/connect.md#retire-the-trial) to remove pilot-only registrations or the project install. Retain evidence under the company's agreed policy.
