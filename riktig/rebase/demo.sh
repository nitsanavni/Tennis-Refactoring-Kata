#!/usr/bin/env bash
# Demo: git rebase vs riktig rebase, on Tennis 1 as it is after the first ten steps of the recorded chain
# (commit 3fbea16: module-level tie_score, advantage_or_win_score, regular_score, and the TIE_SCORES table).
#
# usage: demo.sh [DIR]   (DIR is created; default: a new temporary directory)
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
kata=$(cd "$here/../.." && pwd)
rr="$here/rr"
dir=${1:-$(mktemp -d)}
mkdir -p "$dir"
cd "$dir"

say() { printf '\n=== %s\n' "$*"; }
run() { printf '$ %s\n' "$*"; "$@"; }
as() { git config user.name "$1"; git config user.email "$2"; }
tests() { "$rr" test || true; }
score() { sed -n '/def score(self):/,$p' python/tennis1.py; }

say "Base: Tennis 1 at 3fbea16, in a fresh repository at $dir"
git init -q -b main
(cd "$kata" && git archive main python) | tar -x
(cd "$kata" && git show 3fbea16:python/tennis1.py) > python/tennis1.py
rm -rf python/refactorings
echo '{"test": "python -m pytest -q -p no:cacheprovider tests/tennis_test.py -k TennisGame1"}' > .riktig-rebase.json
printf "__pycache__/\nsteps/\n" > .gitignore; mkdir -p steps
git add -A
git -c user.name=base -c user.email=base@swarm.local commit -qm "base: Tennis 1 at 3fbea16"
sed -n '8,17p;56,62p' python/tennis1.py

say "Agent A renames the TIE_SCORES table (recorded with riktig)"
git switch -q -c agent-a main
as "agent-a (naming)" agent-a@swarm.local
cat > steps/a.jsonl <<'EOF'
{"refactoring": "rename", "location": {"file": "tennis1.py", "selectionPattern": "\\n(TIE_SCORES) = \\{"}, "options": {"newName": "TIE_SCORE_NAMES"}}
EOF
run "$rr" record -m "Name the tie score table for what it holds" steps/a.jsonl
git show --format= HEAD -- python/tennis1.py

say "Agent B inlines the call to tie_score in score() (recorded with riktig), on the same base"
git switch -q -c agent-b main
as "agent-b (inlining)" agent-b@swarm.local
cat > steps/b.jsonl <<'EOF'
{"refactoring": "inline-function", "location": {"file": "tennis1.py", "selectionPattern": "return (tie_score)\\(self\\)"}, "options": {}}
EOF
run "$rr" record -m "Inline the tie score into score" steps/b.jsonl
git show --format= HEAD -- python/tennis1.py

say "git rebase B onto A: the diffs touch different hunks, so it applies cleanly..."
git switch -q -c b-by-git agent-b
run git rebase agent-a
say "...but the result is broken: score() now names a table that A renamed away"
score
tests

say "riktig rebase B onto A: B's step is re-located by its locator and re-proved by riktig on A's text"
git switch -q -c b-by-riktig agent-b
run "$rr" rebase agent-a
score
git log -1 --format='%n%an (author) / %cn (committer)%n%b' | sed 's/^/  /'
run "$rr" verify-main

say "A real conflict: agent C renamed tie_score itself, so B's locator matches nothing"
git switch -q -c agent-c main
as "agent-c (naming)" agent-c@swarm.local
cat > steps/c.jsonl <<'EOF'
{"refactoring": "rename", "location": {"file": "tennis1.py", "selectionPattern": "\\ndef (tie_score)\\(self\\)"}, "options": {"newName": "tied_score"}}
EOF
run "$rr" record -m "Name tie_score tied_score" steps/c.jsonl
say "git rebase B onto C: a textual conflict on the call line (git cannot say which is right)"
git switch -q -c b-by-git-onto-c agent-b
run git rebase agent-c || true
git diff --name-only --diff-filter=U
git rebase --abort
say "riktig rebase B onto C stops for judgment"
git switch -q -c b-by-riktig-onto-c agent-b
as "agent-b (inlining)" agent-b@swarm.local
run "$rr" rebase agent-c || echo "(exit $?: stopped)"
say "RESOLVED BY HAND, as agent B would: the intent (inline the tie-score call) still applies; re-locate it"
pending=$(git rev-parse --absolute-git-dir)/riktig-rebase/pending.jsonl
sed -i '' 's/(tie_score)/(tied_score)/' "$pending"
cat "$pending"
run "$rr" rebase --continue --decision relocated --reason "C renamed tie_score to tied_score; the call to inline is the same one"
score
git log -1 --format='%b' | sed 's/^/  /'

say "A conflict to drop: agent D renamed tie_score differently (score_when_tied); replay it onto C"
git switch -q -c agent-d main
as "agent-d (naming)" agent-d@swarm.local
cat > steps/d.jsonl <<'EOF'
{"refactoring": "rename", "location": {"file": "tennis1.py", "selectionPattern": "\\ndef (tie_score)\\(self\\)"}, "options": {"newName": "score_when_tied"}}
EOF
run "$rr" record -m "Name tie_score score_when_tied" steps/d.jsonl
run "$rr" rebase agent-c || echo "(exit $?: stopped)"
say "RESOLVED BY HAND, as agent D would: C already named it; renaming it again would be a naming fight, so drop"
run "$rr" rebase --skip --reason "C already renamed tie_score (to tied_score); a second rename is not this step's intent"
git log --format='%h %an | %s' main..HEAD
git log -1 --format='%b' | sed 's/^/  /'

say "A riktig refusal on replay: B's inline re-located by hand to a target riktig will not inline"
git switch -q -c b-refused agent-b
run "$rr" rebase agent-c || true
sed -i '' 's/return (tie_score)/def (tied_score)/' "$pending"
cat "$pending"
run "$rr" rebase --continue --decision relocated --reason "try the def instead of the call" || echo "(exit $?: still stopped)"
run "$rr" rebase --abort
rm -f /tmp/riktig-demo-[abcd].jsonl
