# Bring an existing work skill into Team Harness

For the person who maintains the company's private harness. Start with one skill your engineers already use and one product repository where its advice matters. Engineers receive the cleaned-up workflow with the ordinary [work harness install](first-loop.md).

## 1. Take the old skill apart

Read its instructions, scripts and references on the work machine. Pick a recent ticket where they helped or were missed. Write down the outcome the team needs, a legitimate exception and who decides between them. Split the skill into individual rules. Confirm each one against current code or the process owner's source. Retire obsolete steps and merge duplicates into their existing owner.

For example, an old “ship a service tool” skill might say “always include a URL, use our helper, run CI, request architecture approval, update the project.” Here is what a maintainer could learn from the owners. The contract and approval stage below are fictional.

| What the team actually needs | Where to change it | How the reviewer proves it |
| --- | --- | --- |
| Published results carry a URL. Draft results may omit it. | Model the two states in the response schema and shared serializer. Migrate a real caller. | A contract test through the public entry point rejects a published result missing its URL and accepts a draft without one. |
| The serializer already works. One feature still imports a legacy writer. | Restrict that import in the product's existing lint config. Allow it inside the compatibility adapter. | A feature import fails with the replacement named. The adapter passes. |
| New service repos keep starting with the old writer. | Fix the owning GitHub template's example caller and run its scaffold test. Update existing affected repos separately. | Generate one service and run its ordinary check. Inspect one existing caller too. |
| Local tests catch the bad published result, but the PR stays green. | Add the same command to the product's existing PR job. Check paths, revision and required-check settings. | Break the contract on a scratch PR. See the expected failure on its commit, then the passing job after repair. |
| Architecture reviews a particular change before production. | The process owner confirms the trigger and stage. Put the existing gate in private `org.yaml` and the human handoff in `org-process`. | Try an applicable change, a routine change and missing approval evidence. Verify the required human acts at the agreed stage. |
| The engineer needs to find the right contract and record the change. | Keep the few discovery and handoff steps in an org skill. Confluence holds the governing decision and rationale. Jira or the repo spec holds scope, result and next owner. | A fresh engineer finds the current source, changes the owning repo and links the PR evidence on the ticket. |

For UI work, apply the same order. If Cancel needs to restore keyboard focus, put the default in the shared dialog and test it through the keyboard path. Test the allowed alternative when the opener has been removed. An import rule helps only if callers can still bypass the working component. [Decision diagram and more examples](working-with-standards.md)

Keep a short inventory in the **private** migration ticket. Use one row per rule.

| Old instruction | Promise and exception | Owner and governing source | Destination | Proof or next decision |
| --- | --- | --- | --- | --- |
| Always include URL | Published requires URL, draft may omit | Protocol owner, published contract | Response schema + contract test | Link failing violation and passing draft |

## 2. Package the pieces the agent needs

The maintainer takes this step once for the team. For a public GitHub upstream, use a full-history mirror in a new private repo in the company organization. Confirm teammates can read it. Follow [org overlay setup](../orgs/README.md#add-your-companys-org) for company settings and workflow sharing. The public example deliberately files zero approval tickets.

```text
orgs/<company>/
  org.yaml                              ticket types, reviewers, gates and stages
  skills/org-process/SKILL.md           company flow and human handoffs
  skills/review-service-contract/
    SKILL.md                            when to look up a contract and what to do
    references/review.md                stable lookup instructions or worked example
shared/work-system/targets.yaml         work-default points to orgs/<company>
```

Use the existing `org-process` for a step every company change already follows. Add a named skill only for a distinct task. Each immediate directory under the org's `skills/` ships to the work target. Put reference files inside the skill they belong to. Choose a name that matches its directory and is free in the built work harness. The compiler copies org files verbatim, including braces. The shared `release-approvals` skill already interprets the gates. If the product PR must enforce a gate, configure its [work-system PR action](../actions/work-system-pr/action.yml) to read the approved `org-file` and verify the required job on that repo.

The action reads that path in the **product repo at the PR's base commit**. Deliver the reviewed gate file there and link its private source revision. A proposed change to a gate takes effect for subsequent PRs after it lands.

A small retained skill could start like this. Give the maintainer's private copy the actual source location and normal check command.

```markdown
---
name: review-service-contract
description: Use when adding a service tool, changing a published response, or reviewing a caller that emits one.
---
Read the owning contract using references/review.md. Compare one real caller
and the supported draft exception. For implementation, change the owning
schema or serializer and run the product's contract check. For a review,
report the mismatch and its evidence. Link any undecided contract question
to its owner on the work ticket.
```

Remove old transcripts, credentials, personal paths and superseded policy from copied files. Use the installed tracker and wiki roles for lookups. Move personal-only workflows to your personal setup. If the remaining workflow is genuinely reusable outside the company, the [shared-skill intake](knowledge/README.md) accepts a sanitized copy. That command writes to shared sources even with `--harness work-default`.

## 3. Prove what ships

Start a clean branch in the private harness checkout, then make the source edits above. Use Python 3.10 or later with PyYAML and pytest. These commands use a POSIX shell and a fresh disposable Git project. Replace the company ID and skill name with the ones you added.

```sh
(
set -eu
company=your-company
skill=review-service-contract
trial=$(mktemp -d)
echo "Scratch project: $trial"
git -C "$trial" init -q
python3 scripts/build_generated.py
python3 scripts/sync_shared.py --check
python3 -m pytest -q tests/test_org_overlay.py tests/test_skill_tool_names.py
install_trial() {
  python3 scripts/install_local.py harnesses/work-default --scope project \
    --target "$trial" --channel checkout --allow-dirty "$@"
}
install_trial
install_trial --apply
install_trial --check
diff -r "orgs/$company/skills/$skill" "$trial/.claude/skills/$skill"
test ! -e "harnesses/suite-default/skills/$skill/SKILL.md"
install_trial --uninstall
python3 scripts/build_generated.py --restore
git status --short
)
```

The preview should name the work harness. The install check should say `clean`, the directory comparison should produce no diff, and the personal harness should lack the company skill. After restore, review only the intended sources and changelog fragment in the PR. A normal work install uses a **clean company candidate**. Use the dirty checkout option only for this local source rehearsal.

If a command stops, inspect the reported file in the printed scratch project. After diagnosis, use the same project installer with `--uninstall` if it was applied, then run `python3 scripts/build_generated.py --restore` from the harness checkout.

## 4. Prove that people use it

1. **Builder.** Give the agent an ordinary new-caller ticket in a fresh session. Leave the skill name out of the request. Record if it found the guidance before its first affected edit, the file it changed and the ordinary test it ran.
2. **Reviewer.** Introduce a plausible violation on a scratch branch. Require the ordinary PR job to fail for the intended reason. Restore it and demonstrate the legitimate exception passes. Use a review-only prompt as a control and check that the agent leaves the tree unchanged.
3. **Fresh engineer.** Hand someone else a second caller without coaching. Include an unlabelled relevant case, a case whose relevance appears during investigation and an unrelated routine ticket. Record misses, unnecessary activations and manual recoveries separately. An installed skill alone proves delivery of files.
4. **Maintainer.** If the default is wrong, fix its owner. If the violation passes locally, fix the validator. If local catches it and the PR stays green, fix CI. If all three work and people keep missing the path, tune the template, agent entry point or skill description. Rerun the missed case and an ordinary control.

Test the marked path separately. Read a `standards-change` ticket through the bound single-issue tool. Check that the installed **implement-standard** body arrives before the next affected edit. For the new **org skill**, inspect whether the agent actually opened and used it. The standard hook delivers a specific skill. Adding another skill directory makes it available for discovery.

Once the reviewed sources land and the company candidate is built, give engineers one private checkout URL, its Git commit, the pilot repo and its normal check command. Each engineer follows the [first-ticket page](first-loop.md). Record the installed `revision` and `harness_digest` from `.claude/team-harness.json` with the commit. To upgrade, fetch the approved private revision and repeat preview, apply and check. Resolve reported local edits individually. Retire the old skill location after the replacement passes the cold handoff. For a rollback, use the [project uninstall and cleanup instructions](work-laptop-runbook.md), then reinstall from a clean checkout pinned to the previous approved commit. Compare the installed digest to the earlier record.

## What to share in company Confluence

Copy this table into a **Start here** page and fill the right column with company links. Keep commands versioned with the harness. Have a teammate open the links from their work account when the candidate changes.

| Engineer's question | Maintainer fills in |
| --- | --- |
| What do I install? | Private Team Harness URL, approved Git commit and candidate digest |
| Where do I start? | First-ticket page, pilot repo, Jira ticket and ordinary check command |
| What does a good change look like? | One completed private PR showing the owning code, failing violation, passing exception and hosted check |
| Who decides an exception? | Governing Confluence decision, process owner and where to record an open decision |
| How do we improve the harness? | This migration guide, private skills owner and where engineers record misses or unnecessary activations |
