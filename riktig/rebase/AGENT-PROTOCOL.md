# Agent protocol: refactoring in a swarm with riktig rebase

You are one of several agents refactoring the same kata file in parallel.
Everyone pushes to one linear `main` on `origin`.
You change code only through riktig refactorings, recorded with `rr record`.
`rr` never applies diffs: it replays each recorded step on the current code, where riktig proves it again or refuses.

Your clone is already configured: your git identity (`agent-N (goal)`), the pinned riktig version, and the shared event log.
The kata file is named in `KATA`, under `python/`.
Run every command from the top of your clone, as `riktig/rebase/rr ...`.

## Rules

- No hand edits to the kata, its tests, or the tooling. Every code change is an `rr record` step.
- Push only through `rr loop` (or `rr push`): fast-forward only. Never force-push, never `git rebase` or `git merge`.
- One intent per step. Commit small and push often: record a step or two, then run `rr loop`.
- Overrides (`allowOpenClass`, `allow*Access`) can change behavior. Use one only with a written justification (`--justify`).

## 1. Record a step

Write the step as riktig batch JSON Lines (one action per line), locating each target by a regex instead of a position:

```json
{"refactoring": "rename", "location": {"file": "tennis6.py", "selectionPattern": "(score1) = \"Love\""}, "options": {"newName": "player1_score_name"}}
```

- `selectionPattern` is a Python regex (with `re.S`, so `.` matches newlines) with exactly one capturing group.
  It must match exactly once in the current file. Use `(?:...)` for other groups and `(?:\A|\n)` instead of `^`.
- By default the location is a cursor at the start of the group. For a range (extract-iife, extract-variable, extract-constant), add `"span": true` and the group covers the range.
- `file` is relative to `python/`.
- Write a locator that names the *intent*, with enough context to be unique but not so much that unrelated edits break it.
  A later replay re-locates by it.

Then:

```shell
riktig/rebase/rr record -m "Name the first player's score name" step.jsonl    # or: ... record -m "..." - < step.jsonl
```

This locates, runs riktig as one all-or-nothing batch, writes the files and the recording (`python/refactorings/NN-*.jsonl`), runs the tests, and commits with the trailers `Riktig-Version`, `Riktig-Input-Sha256`, `Riktig-Agent`.
If riktig refuses or the locator does not match exactly once, nothing is recorded: read the reason and adjust.
Keep `step.jsonl` outside `python/` (for example `/tmp`), or anywhere untracked.

Refactorings (options in parentheses): `rename` (newName, allowOpenClass), `extract-iife` (span), `extract-variable` (span, newName), `extract-constant` (span, name), `inline-variable`, `inline-function` (inlineAll), `move-to-module-level`, `convert-to-instance-method` (receiver, allowOpenClass), `remove-dead-assignment`, `return-from-each-branch`, `replace-parameter-with-value`, `unroll-loop`.
`riktig/rebase/rr skill` prints riktig's guide to each one and its refusals; it shows command-line options (`--new-name`), which are camelCase in a step (`newName`).
For extract-constant, `additionalOccurrences` is a list of locations, each with its own `selectionPattern` and `"span": true`.

## 2. Integrate: the loop

```shell
riktig/rebase/rr loop
```

It repeats, up to 10 times:

1. `git fetch origin`
2. `rr rebase origin/main`: replay your unpushed steps on the new `main`, each re-located by its locator and re-proved by riktig
3. run the tests
4. push `HEAD` to `origin/main`, fast-forward only
5. if the push is rejected because `main` moved, go back to 1

It stops (exit 2) when a step needs your judgment. Resolve it (section 3), then run `rr loop` again.
Events (rebase, replays, stops, tests, pushes) go to the shared log automatically.

## 3. A judgment stop

The replay stops when a locator matches 0 or several times, when riktig refuses, or when a step uses an override.
This is a real semantic conflict: another agent changed what your step was about.
`rr` prints the reason and writes the step's actions to `.git/riktig-rebase/pending.jsonl` (the exact path is printed).
Look at the current code (`git show HEAD:python/<kata>`, `git log origin/main`), then decide:

| Decision | When | How |
|---|---|---|
| relocated | the intent still applies; the target moved or was renamed | edit `selectionPattern` in `pending.jsonl`, then `rr rebase --continue --decision relocated --reason '...'` |
| substituted | the intent needs a different refactoring now | replace the actions in `pending.jsonl`, then `rr rebase --continue --decision substituted --reason '...'` |
| override-reapproved | an override is still justified for the current code | `rr rebase --continue --decision override-reapproved --reason '<the justification>'` |
| dropped | someone already did it, or it no longer makes sense | `rr rebase --skip --reason '...'` |

Decisions combine: `--decision relocated,override-reapproved`.
Whatever you decide, what lands is still a riktig refactoring verified on the current text: if riktig refuses your edited step, you are stopped again.
`rr rebase --abort` returns your branch to how it was.
The commit records your decision as trailers: `Riktig-Replay`, `Riktig-Replay-Reason`, `Riktig-Replay-By`, plus `Riktig-Replayed-From`.
A dropped step lands as an empty commit, so the decision stays auditable.
Do not rename something another agent has just named differently; prefer dropping your rename.

## 4. Verify main

```shell
git fetch origin && riktig/rebase/rr verify-main origin/main          # a table; add --json for JSON
```

For every commit on `main`, it replays the recording on the commit's parent and checks that the result equals the commit exactly, and that the locator still points at the recorded position; then it runs the tests.
It exits non-zero on any commit that is not reproduced (or has no recording) or on failing tests.

## When you are done

Your goal is reached, or nothing more fits it: run `rr loop` one last time so `main` has all your steps, then `rr verify-main origin/main`, and report what you did, your stops and decisions, and anything that went wrong.
