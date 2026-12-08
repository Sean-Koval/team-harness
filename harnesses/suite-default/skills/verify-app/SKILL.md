---
name: verify-app
description: Use when a work repository has a web app or service that agents change, and they need a repeatable way to check their own work and attach proof to the PR. Creates a verify-<app> skill in that repository (launch, doctor, drive, evidence, cleanup, features), proves it once end to end, and adds a CI job with a recorded walkthrough and a Bombadil property run.
---

# Create a verify-<app> skill

One app or service, one skill. An agent that can launch the app, see it and record what it saw stops guessing whether
its change works, and the reviewer gets a video instead of a claim.

## When to use it

- An app in the repository has a UI or an HTTP API, and agents change it.
- PRs on it say "tested locally" with nothing to look at.

Not for a library or a CLI: their tests are the proof.

## Create it

1. Copy `template/` into the work repository as `.claude/skills/verify-<app>/`. Rename `SKILL.md.tmpl` to
   `SKILL.md` and replace `<app>` everywhere, the frontmatter `name:` included.
2. Fill `verify.json`: `launch` (one command as a list, no shell), `base_url`, `health_path`, `seed` and `cleanup`
   (lists of commands), `test_user` (a seeded account, never a real one) and `cwd` (where the commands run).
3. **Launch**, **Doctor** and **Cleanup** come free with `verifyctl.py`. Make `launch` bring up seeded data and the
   test user in one go; give `health_path` an endpoint that fails when the app can't serve, not just a static page.
4. **Drive**: agents use Playwright CLI, `npx playwright cli`, which ships with the pinned `@playwright/test`. It saves
   page snapshots as YAML on disk, which costs far fewer tokens than screenshots. Build an app-specific CLI only when
   agents keep writing throwaway scripts for the same task.
5. **Evidence**: `npm install`, `npx playwright install chromium`, then write one test in `tests/` per flow.
   `npm run evidence` records video, trace and screenshots for every test into `evidence/`.
6. **Features**: one file in `features/` per user flow, with the four headings in `features/README.md`.
7. **Bombadil**: Antithesis's property-based UI tester (https://github.com/antithesishq/bombadil). Write three or
   four properties in `bombadil/properties.ts` with `always`, `eventually` and `next`: promises that hold whatever a
   user clicks. It is a bug-hunting gate, not a walkthrough.
8. **CI**: copy `ci/verify.yml` into the repository's workflows and fix its paths. It runs launch, doctor, the
   walkthrough and `bombadil browser test --exit-on-violation --time-limit 10m <url> <spec>` (the version pinned in
   `package.json`), uploads `evidence/` and cleans up whatever happened.

## Prove it once

A skill never executed is a draft. Before you call it done, run it end to end on the real app: `launch`, `doctor`,
`npm run evidence`, `cleanup`. Then check three things: a `.webm` video is in `evidence/`, `doctor` fails with a useful
`fix` while the app is stopped, and nothing is left running after `cleanup`. Say in the PR that adds the skill which of
these you saw.

## Link the evidence in the PR

Under "How it was verified", link the CI run's `verify-evidence` artifact and name the video of the flow the PR
changes. If the Bombadil step found a violation, link its trace and say what the property caught.

## Windows

`verifyctl.py` and Playwright run on Windows. Bombadil does not: it has Linux and Apple-silicon macOS builds only,
and no CI action yet. Windows teammates get Bombadil through the Linux CI job only. On Windows, write `python` for
`python3` in `verify.json`.

## Worked example

`template/verify.json` points at the dialog example in `implement-standard/examples/dialog`, and
`tests/walkthrough.spec.ts` walks its Delete draft flow. Run `python template/verifyctl.py launch --dry-run` to see it.
