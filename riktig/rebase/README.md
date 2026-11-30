# riktig rebase

Rebasing by replaying recorded riktig refactorings instead of applying git diffs.

Many agents refactor in parallel, using only safe refactorings, and keep one linear history.
A textual `git rebase` of a refactoring commit is not safe: the refactoring was proven on a different text.
`rr rebase` replays it with riktig on the new base instead, which proves it again or refuses, and a refusal is a real semantic conflict.

## Files

- `rr`: wrapper, runs `rr.py` with the riktig library (git config `riktig.src`/`riktig.python`, or the default checkout).
- `rr.py`: `record`, `rebase`, `test`, `push`, `loop`, `verify-main` (see `rr --help`).
- `demo.sh [DIR]`: git rebase vs riktig rebase on Tennis 1, with judgment stops.
- `setup_swarm.sh`: a bare `origin` plus one configured clone per agent, for several agents on one kata file.
- `AGENT-PROTOCOL.md`: the protocol, written for the agents.

## Design

**Recording format.** A step's recording is riktig batch JSON Lines, unchanged, in which every location carries both
- the *locator*, `selectionPattern`: a regex (`re.S`) with one group that must match exactly once; a cursor (`start == end`) sits at the start of the group, a range covers it; and
- the *resolved position*, `start`/`end`, as it was when recorded.

riktig itself checks that the pattern describes the code at the position, so the recording is self-checking.
The commit names its recording (`Recorded riktig-py <kinds>: <path>`) and carries `Riktig-Version`, `Riktig-Input-Sha256`, `Riktig-Agent`.

**Rebase.** `rr rebase ONTO` takes the branch's commits since the merge base, detaches at `ONTO`, and for each commit:
re-locates every locator in the current text, runs the actions with riktig as one all-or-nothing batch, writes the result and a new recording (with the new positions), runs the tests, and commits, keeping the original author and adding `Riktig-Replayed-From: <sha>`.
It never reads the commit's diff.
At the end it moves the branch to the new head.

**Judgment stops.** A step that cannot be replayed mechanically stops the rebase, like a `git rebase` conflict:
a locator that matches 0 or several times, a riktig refusal, an override (`allowOpenClass`, `allow*Access`), or a commit with no recording.
`rr` writes the step's actions to `.git/riktig-rebase/pending.jsonl` and the reason to `conflict.txt`.
An agent decides: re-locate (edit the locator), substitute (other refactorings for the same intent), re-approve the override with a justification, or drop the step, then `rr rebase --continue --decision ... --reason ...` or `--skip --reason ...`.
Whatever it decides, what lands is a riktig refactoring verified on the current text: judgment picks *what* to apply, riktig proves it.
The decision is recorded as `Riktig-Replay: relocated|substituted|override-reapproved|dropped`, `Riktig-Replay-Reason`, `Riktig-Replay-By`; a dropped step lands as an empty commit so it stays auditable.

**Verification.** `rr verify-main [REF] [--json]` replays every commit's recording on its parent with the *recorded positions*, requires the exact same files, checks that the locator still resolves to the recorded position, prints author, committer and decision per commit, and runs the tests at `REF`.

## Demo

`demo.sh` starts from Tennis 1 at `3fbea16` (module-level `tie_score` reading the `TIE_SCORES` table).

- Agent A renames `TIE_SCORES` to `TIE_SCORE_NAMES` (its diff: the table and the body of `tie_score`).
- Agent B inlines the call `tie_score(self)` in `score()` (its diff: one line in `score()`), which copies `TIE_SCORES.get(...)` into `score()`.
- `git rebase` B onto A applies cleanly and breaks: `NameError: name 'TIE_SCORES' is not defined`, 5 tests fail.
- `rr rebase` B onto A re-locates the call, riktig inlines `TIE_SCORE_NAMES.get(...)`, the tests pass, and `verify-main` reproduces both commits.
- Agent C renames `tie_score` to `tied_score`: B's locator matches nothing, so `rr rebase` stops; resolved by hand (as agent B) by re-locating to `tied_score`, decision `relocated`.
- Agent D renamed `tie_score` to `score_when_tied`: replayed onto C it stops, and is dropped by hand (as agent D).
- A wrong relocation (onto the `def` instead of the call) is refused by riktig: `not-a-function-call`.

The breaking pair is a rename and an *inline*, not an extract.
An extract moves the extracted text, so a rename that touches that text changes the same lines and `git rebase` reports a textual conflict; a clean-but-wrong merge needs B to *copy* code that names the renamed thing into a hunk A never touched, which inline-function does.
I did not find an honest silent-wrong-behavior case (wrong output, no error) with the current refactorings and Tennis 1.

## Safety argument

Each landed step is a riktig refactoring that riktig verified on the exact text it was applied to, followed by passing tests.
So the history is a chain of behavior-preserving steps from the base, as far as riktig's proofs go, whatever order the agents land in.
A diff never carries a proof from one text to another.
`verify-main` lets anyone re-check that chain later, commit by commit, without trusting the agents.

## Limits

- **Overrides** (`allowOpenClass`, `allow*Access`) are the agent's claim, not riktig's proof. A claim made about one text may be false on another (someone may have added a subclass), so replay always stops for re-approval, and the justification is recorded.
- **Non-riktig commits** are outside the argument: they cannot be replayed, only dropped or re-done as recorded steps. Pinned commands (such as a formatter, `.sh` recordings in `../kata.py`) are not supported by `rr` yet.
- **Intent drift**: a locator that matches exactly once may match a *different* valid place on the new text (code was moved or duplicated, and the pattern is loose). riktig will prove that refactoring safe, but it may not be what the author meant. Tight locators reduce this; a judgment stop is triggered only by 0 or several matches, not by a wrong single match. The recorded position and `Riktig-Replayed-From` let a reviewer compare.
- **Pin the riktig version.** A replay proves with the riktig that runs it. Different versions may produce different text (or accept different things), so `verify-main`'s exact reproduction holds only for the version in `Riktig-Version`. `setup_swarm.sh` pins one copy of the riktig source for all agents.
- **Tests are a backstop, not the proof.** If tests fail after a step riktig accepted, `rr` stops; that means the proof's assumptions (such as no dynamic access) did not hold.
- **Behavior, not intent, is preserved.** Two refactorings can each be safe and still undo each other's design (a rename and a rename back). Agents must judge that.
- **Scope.** One workspace (`python/`), Python only, and a test command from `.riktig-rebase.json`.

## Swarm

```shell
riktig/rebase/setup_swarm.sh            # /Users/nitsanavni/code/riktig/swarm: origin.git, agent-1..5, events.jsonl
```

Each agent works in its clone, following `AGENT-PROTOCOL.md` (copied into the clone at `riktig/rebase/`).
Every `rr` command appends events (`step-recorded`, `rebase-start`, `replay-ok`, `judgment-stop`, `judgment-resolved`, `tests-pass`/`tests-fail`, `push-ok`/`push-rejected`) to `events.jsonl`, one JSON object per line.
`rr verify-main origin/main [--json]` gives the per-commit table: sha, author agent, committer agent, replay decision, reproduced.

**Kata: Tennis 6** (73 lines). Tennis 3 (27 lines) is too small for five agents; Tennis 6 has three branches, two duplicated `match` tables, typed locals, and literals everywhere, and riktig's extract-iife, extract-constant, extract-variable, rename and return-from-each-branch all apply to it (checked).
Goals that overlap the way real work does:

1. **naming**: names for `score1`/`score2`, `result`, the branch locals, and the players' points (an attribute rename needs `allowOpenClass`).
2. **extracting**: the tie, end-game and regular scores as functions (extract-iife, move-to-module-level, convert-to-instance-method).
3. **constants**: the score names (`"Love"`, ..., `"Deuce"`) as named constants (extract-constant, with additional occurrences).
4. **simplifying**: the flow of `score()` (return-from-each-branch, inline-variable, remove-dead-assignment).
5. **end-game**: the advantage-or-win branch (extract-variable for the point difference, naming it, simplifying the conditions).
