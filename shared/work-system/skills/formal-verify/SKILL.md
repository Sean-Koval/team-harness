---
name: formal-verify
description: Use when one invariant in a change is costly to get wrong and example tests rarely reach it, such as ordering, retries, concurrency or a rule over every input. Picks a property test, a small model or a proof, shows the check fails on broken code and keeps it in CI. Optional; for the single costliest invariant, not everywhere.
---

# Verify one invariant formally

This is optional. Use it on the single costliest invariant in a change, not on every function. Ordinary tests and
review cover the rest, as `implement-standard` describes.

## 1. Name the property

Write the one property whose failure costs most and that example tests rarely reach. Say it as one observable
sentence, such as "a ticket never closes without a green CI receipt on the head commit". If you cannot name one,
stop here: this change needs no formal check.

## 2. Let the question pick the tool

| Question | Tool |
| --- | --- |
| Does it hold for any input? | A property test: Hypothesis in Python, fast-check in TypeScript. |
| Does it hold under any ordering, retry or interleaving? | A small TLA+ model, checked with TLC. |
| Does it hold for every size, with no bound at all? | A Lean proof. Rarely needed. |

Start with the cheapest tool that answers the question. Most invariants need only a property test.

## 3. Break the code on purpose

Make the plausible mistake in a scratch copy and show the check fails. A check that never failed proves nothing.
Keep the failing input it reports in the PR or ticket as evidence. Then restore the code and show the check passes.

## 4. Commit the check and run it in CI

Commit the check beside the code it covers. A property test runs under the repo's pytest or test runner, so it needs
no new job; pin the library in the test dependencies. A TLA+ model needs the TLC jar and one extra CI step in that
repo. Keep the model small enough to finish in a minute or two.

## 5. Record what the model matches

A model or proof describes code at one commit. Record that commit and the files in the model's header. A later change
to those files then makes it stale, which `git log --oneline <commit>..HEAD -- <files>` shows. Update the model or
note why it still holds. A property test runs against the code itself, so it needs no record.

## Worked example

[examples/close-gate/](examples/close-gate/) holds a close-ticket gate (`gate.py`), a broken variant that counts a
green run on an older commit (`gate_broken.py`) and the property test (`test_gate.py`). From that directory, with
Hypothesis installed:

```sh
python -m pytest -q test_gate.py                        # passes on the real gate
GATE_IMPL=gate_broken python -m pytest -q test_gate.py  # fails, and prints the falsifying input
```

The same property as a TLA+ model, for when retries and parallel runs matter. This is a sketch, not run here:

```tla
VARIABLES head, result, closed   \* result[c]: the latest conclusion of check c on head
Push(c2) == ~closed /\ head' = c2 /\ result' = [c \in Checks |-> "pending"] /\ UNCHANGED closed
Finish(c, r) == result' = [result EXCEPT ![c] = r] /\ UNCHANGED <<head, closed>>
Close == \A c \in Checks : result[c] = "success" /\ closed' = TRUE /\ UNCHANGED <<head, result>>
NeverClosesRed == closed => \A c \in Checks : result[c] = "success"
```
