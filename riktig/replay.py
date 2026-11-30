"""Verify recorded refactorings by replaying them.

usage: replay.py REPO BASE_REF [FILE RECORDINGS]   (only commits that change the refactored file are checked)
  1. Per commit: replay each commit's recording on its parent's file; the result must equal the commit's file.
  2. Whole chain: replay every recording, in order, on BASE_REF's file; the result must equal HEAD's file.
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

import kata
from kata import apply_recording, sha

repo, base = Path(sys.argv[1]), sys.argv[2]
if len(sys.argv) > 3:
    kata.use(sys.argv[3], sys.argv[4])
FILE, RECORDINGS = kata.FILE, kata.RECORDINGS


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True).stdout


def file_at(ref: str, path: str) -> str:
    return git("show", f"{ref}:python/{path}")


def replay(start_text: str, recordings: list[str]) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / FILE).write_text(start_text)
        for name, content in recordings:
            apply_recording(Path(tmp), content, name)
        return (Path(tmp) / FILE).read_text()


failures = 0
chain = []
for commit in git("rev-list", "--reverse", f"{base}..HEAD", "--", f"python/{FILE}").split():
    message = git("log", "-1", "--format=%B", commit)
    match = re.search(rf"{RECORDINGS}/(\S+\.(?:jsonl|sh))", message)
    if not match:
        print(f"{commit[:7]}  no recording: not verifiable")
        failures += 1
        continue
    jsonl = file_at(commit, f"{RECORDINGS}/{match.group(1)}")
    before = file_at(f"{commit}^", FILE)
    claimed = re.search(r"Riktig-Input-Sha256: (\w+)", message)
    if claimed and claimed.group(1) != sha(before):
        print(f"{commit[:7]}  input hash differs from the recorded one")
    ok = replay(before, [(match.group(1), jsonl)]) == file_at(commit, FILE)
    failures += not ok
    print(f"{commit[:7]}  {'reproduced' if ok else 'DIFFERS'}  {match.group(1)}")
    chain.append((match.group(1), jsonl))

ok = replay(file_at(base, FILE), chain) == file_at("HEAD", FILE)
failures += not ok
print(f"whole chain from {base}: {'reproduces HEAD exactly' if ok else 'DIFFERS from HEAD'}")
sys.exit(1 if failures else 0)
