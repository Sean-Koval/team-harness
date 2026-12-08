# Measure the first loop with flightdeck and trace-compiler

After the first loop at work, where did each step's tokens and time go, and which steps could be a script? Run
trace-compiler over the loop's Claude Code sessions, then score its executor labels with flightdeck. Both run on
your Mac, and neither sends anything anywhere.

## Before you run it

- Wait until loop 1 is done: a few tickets through parts 1 and 2 of [the setup plan](work-setup.md). Before that
  there is nothing to measure.
- Reading work sessions waits on your decision, KAN-678. A compile keeps whole commands and tool results, so it can
  hold file contents and secrets. Keep it on the work Mac beside the transcript, and never commit it.
- Install [trace-compiler](https://github.com/Sean-Koval/trace-compiler/blob/main/docs/try-the-compiler.md#install)
  and [flightdeck](https://sean-koval.github.io/flightdeck/getting-started/). You need trace-compiler's `steps`
  export (trace-compiler PR 13) and flightdeck's executor scoring (flightdeck PR 136).

## 1. Export tokens and time per step

Claude Code keeps each session's transcript under `~/.claude/projects/`. From the trace-compiler checkout, compile
one session, then write its steps:

```sh
trace-compiler compile --input session.jsonl --profile claude-code-jsonl/v1 --tenant work \
  --rules fixtures/rules/hangar-activity-v3.json --output compiled.jsonl
trace-compiler steps --batch compiled.jsonl --rules fixtures/rules/executor-v1.json --output steps.jsonl
```

Each line of `steps.jsonl` is one tool call. It has the call's step label (`activity`), its executor, four token
counts and `duration_ms`. `seq` is the call's order in the session, from 1.

A message's tokens go to its first call, so in a parallel batch the first tool carries the whole batch. Answers and
thinking belong to no step. So the line `steps` prints to stderr, tokens on calls against the session's, never
matches exactly.

## 2. Score the executor

The executor says what a call needs: `script` runs the same command each time, `template` fills one from the
ticket, and `agent` needs judgment. A call no rule matches is `agent`.

Label 30 to 50 calls by hand in a gold file, keyed by session id and `seq` as `steps` writes them. The format is in
flightdeck's [gold set guide](https://github.com/Sean-Koval/flightdeck/blob/main/docs/label-gold-sets.md#executor).
Keep it with the transcripts, not in a suite repository. Then score it from the flightdeck checkout:

```sh
uv run flightdeck metrics labels --gold gold.jsonl --steps steps.jsonl
```

It prints the accuracy and every call it got wrong.

## 3. Read it

- The steps with the most tokens or time are where the loop is slow or costly.
- A `script` or `template` step the agent repeats on every ticket can become a hook, a command in a skill, or a CI
  job.
- A call scored wrong is a rule to fix in trace-compiler's `executor-v1`, not in the harness.
