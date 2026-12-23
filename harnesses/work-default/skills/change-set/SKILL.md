---
name: change-set
description: Use when a ticket's change spans more than one of a service's repositories (infra, database, code, deploy), or when the workspace has several checkouts under /workspace/<role>. Not for a ticket that changes one repository. Plans which roles change, keeps each repo deployable on its own while the others land, and writes the cross-repo notes the PRs need.
---

# Changes across a service's repositories

A change set is one ticket and one pull request per changed repository, merged in an order (for example database, then
infra, then code). Your job is to make that order safe. If the ticket changes one repository, stop reading here.

| Role | What it holds | You may |
| --- | --- | --- |
| infra | Terraform for the service's cloud resources | edit; `terraform fmt`, `validate` without a backend |
| database | Migrations | edit; run migrations up, the tests and down against a database on this machine or the hangar job's own |
| code | The service | edit; run its checks |
| deploy | Overlays and image pins per environment | read only |

Where you are decides who opens and lands the PRs:

- **In a session on a person's computer:** you have the repository the person opened. Change that one. For each other
  repository, tell the person what it needs, so they can open a session there, under the same ticket key. Name the merge
  order and the sibling PRs under **Depends on** in each PR. People merge them in that order, and the company's own
  release process deploys.
- **In a hangar job:** hangar cloned each role to `/workspace/<role>`. It opens the PRs and lands them in the profile's
  `land_order`, each only after the one before it merged and after its own approvers approve. The deploy repo is bumped
  last, by a step that runs no agent.

## 1. Decide which roles change

List the roles and say for each one: changes, or no change and why. Change a role only if the ticket needs it. A role
with no diff gets no PR and doesn't hold up the others.

| The ticket needs | Usually changes |
| --- | --- |
| A new table, column or index | database (a migration), then code that uses it |
| A queue, bucket, topic, service account or permission | infra, then code that uses it |
| Only behaviour | code |
| A new environment variable the code reads | infra or deploy config; ask whether the deploy repo owns it, and never edit deploy yourself |

## 2. Make each step safe on its own

Every PR merges and deploys on its own, before the next one exists in production. So:

- **Expand, then contract.** A migration adds (a nullable column, a new table) and never drops or renames what the
  running code uses. Removing the old shape is a later ticket, after the code no longer reads it.
- **Infra before use.** Code must not depend on a resource whose infra PR hasn't landed; with infra
  merged first, that holds, but keep the code tolerant of the resource being empty or new.
- **Down migrations work.** The database verify runs up, the tests, then down. Write the down step.
- **No cross-repo imports of uncommitted work.** Each repository builds and passes its checks from its own checkout.

## 3. Verify per role

Run each changed repository's own checks in its own checkout. Typical:

- infra: `terraform fmt -check -recursive && terraform init -backend=false && terraform validate` (never a real
  backend, never `plan` against real state, never `apply`).
- database: the repository's migrate-up, test and migrate-down targets, against a database on this machine
  or the hangar job's own (localhost or the service's name), never a shared one.
- code: the repository's lint and tests.

In a hangar job, hangar runs each repository's policy `verify` again after you finish; a failure in any role fails the
set and comes back to you with the role named.

## 4. Say what depends on what

In your final summary, and in each PR's description (see `github-pr`), write one line per changed role: what changed
and what it needs from the others ("code reads the `retry_at` column from database's migration 0042"). In a
hangar job, hangar adds the table of sibling PRs and the `Hangar-Changeset:` trailer itself, so don't hand-write links.

## Don'ts

- Don't edit the deploy repository (`/workspace/deploy` in a hangar job), even to "fix" an image tag: it is bumped after
  everything merged.
- Don't reorder landing by splitting work differently than the ticket needs, and don't ask a person to merge out of
  order.
- Don't change a role's CI, CODEOWNERS or branch protection.
