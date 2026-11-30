#!/usr/bin/env bash
# Set up a local swarm: a bare "origin" seeded with one kata file, its tests and the rr tooling, and one clone per agent.
#
# usage: setup_swarm.sh [-d DIR] [-k KATA_FILE] [-n AGENTS] [GOAL...]
#   DIR        default /Users/nitsanavni/code/riktig/swarm (must not exist)
#   KATA_FILE  default tennis6.py (the tests run only its game: TennisGameN)
#   AGENTS     default 5; GOALs name each agent's goal, for its git identity (agent-N (GOAL))
#
# Each clone gets: user.name "agent-N (GOAL)", user.email agent-N@swarm.local, and the riktig settings
# (riktig.src: a pinned copy of the riktig source, riktig.python, riktig.version, riktig.events: DIR/events.jsonl).
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
kata_repo=$(cd "$here/../.." && pwd)
riktig_checkout=${RIKTIG_CHECKOUT:-/Users/nitsanavni/code/riktig/RiktigRefactor.Python}
dir=/Users/nitsanavni/code/riktig/swarm
kata=tennis6.py
agents=5
while getopts d:k:n: option; do
  case $option in
    d) dir=$OPTARG ;;
    k) kata=$OPTARG ;;
    n) agents=$OPTARG ;;
    *) exit 2 ;;
  esac
done
shift $((OPTIND - 1))
goals=("$@")
if [ ${#goals[@]} -eq 0 ] && [ "$kata" = tennis6.py ]; then
  goals=(naming extracting constants simplifying end-game)
fi
if [ ${#goals[@]} -eq 0 ]; then
  goals=(general)
fi

if [ -e "$dir" ]; then
  echo "$dir already exists; remove it or choose another with -d" >&2
  exit 1
fi
mkdir -p "$dir"
dir=$(cd "$dir" && pwd)

# Pin riktig: a copy of the checkout's committed source, so every agent proves with the same version.
version=$(git -C "$riktig_checkout" rev-parse --short HEAD)
mkdir -p "$dir/riktig-$version"
git -C "$riktig_checkout" archive HEAD src | tar -x -C "$dir/riktig-$version"
python=$riktig_checkout/.venv/bin/python

# Seed: the kata (all tennis files, since the tests import them all), its tests, and the tooling.
seed=$(mktemp -d)
git -C "$seed" init -q -b main
(cd "$kata_repo" && git archive main python) | tar -x -C "$seed"
rm -rf "$seed/python/refactorings"
game=TennisGame$(echo "$kata" | tr -dc 0-9)
printf '{"root": "python", "test": "python -m pytest -q -p no:cacheprovider tests/tennis_test.py -k %s"}\n' \
  "$game" > "$seed/.riktig-rebase.json"
mkdir -p "$seed/riktig/rebase"
cp "$here/rr" "$here/rr.py" "$here/AGENT-PROTOCOL.md" "$here/README.md" "$seed/riktig/rebase/"
printf '__pycache__/\n' > "$seed/.gitignore"
printf '%s\n' "$kata" > "$seed/KATA"
git -C "$seed" add -A
git -C "$seed" -c user.name=setup -c user.email=setup@swarm.local commit -qm \
  "base: $kata with its tests and the rr tooling (riktig $version)"

git clone -q --bare "$seed" "$dir/origin.git"
git -C "$dir/origin.git" config receive.denyNonFastForwards true
git -C "$dir/origin.git" config receive.denyDeletes true
rm -rf "$seed"
: > "$dir/events.jsonl"

for n in $(seq 1 "$agents"); do
  goal=${goals[$((n - 1))]:-general}
  clone=$dir/agent-$n
  git clone -q "$dir/origin.git" "$clone"
  git -C "$clone" config user.name "agent-$n ($goal)"
  git -C "$clone" config user.email "agent-$n@swarm.local"
  git -C "$clone" config riktig.src "$dir/riktig-$version/src"
  git -C "$clone" config riktig.python "$python"
  git -C "$clone" config riktig.version "$version"
  git -C "$clone" config riktig.events "$dir/events.jsonl"
  echo "agent-$n ($goal): $clone"
done
echo "origin: $dir/origin.git   events: $dir/events.jsonl   riktig: $version   kata: python/$kata"
