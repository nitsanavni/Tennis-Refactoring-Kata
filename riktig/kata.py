"""Drive riktigrefactor as a library, recording every step.

Each step: locate by regex, run the requests as one batch, write the files, run the tests, then commit the change
together with its recording, refactorings/NN-slug.jsonl (batch format, workspace-relative), and push.
The commit trailers name the riktig version and the hash of the input file, so the step can be replayed exactly.
"""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import riktigrefactor
from riktigrefactor import Position, Workspace
from riktigrefactor.batch import parse_actions, run_batch

ROOT = Path.home() / "code/riktig/Tennis-Refactoring-Kata/python"
# The riktig checkout whose code is imported: run with PYTHONPATH=<checkout>/src to use another one.
RIKTIG = Path(riktigrefactor.__file__).resolve().parents[2]
FILE = "tennis1.py"
RECORDINGS = "refactorings"


def use(file: str, recordings: str) -> None:
    """Choose the kata file and where its recordings go (tennis1 predates this: refactorings/)."""
    global FILE, RECORDINGS
    FILE, RECORDINGS = file, recordings
PY = sys.executable


def _text() -> str:
    return (ROOT / FILE).read_text()


def _position(text: str, offset: int) -> Position:
    line_start = text.rfind("\n", 0, offset) + 1
    return Position(text.count("\n", 0, offset) + 1, offset - line_start + 1)


def _match(pattern: str) -> tuple[str, re.Match]:
    text = _text()
    matches = list(re.finditer(pattern, text, re.S))  # the same flags riktig uses for selectionPattern
    if len(matches) != 1:
        sys.exit(f"pattern {pattern!r} matched {len(matches)} times")
    return text, matches[0]


def at(pattern: str) -> dict:
    """Cursor at the start of the pattern's single group."""
    text, m = _match(pattern)
    return {"file": FILE, "position": _position(text, m.start(1)), "selection_pattern": pattern}


def span(pattern: str) -> dict:
    """Range covering the pattern's single group."""
    text, m = _match(pattern)
    return {"file": FILE, "start": _position(text, m.start(1)), "end": _position(text, m.end(1)),
            "selection_pattern": pattern}


def recording_of(requests) -> str:
    lines = []
    for request in requests:
        action = request.to_json("")
        del action["workspace"]
        lines.append(json.dumps(action))
    return "\n".join(lines) + "\n"


def apply_recording(root: Path, jsonl: str, name: str = ".jsonl") -> None:
    """Replay one recording on the files under root: all-or-nothing, the same way for one action or many.

    A `.sh` recording is a pinned command, such as a formatter, run in root.
    """
    if name.endswith(".sh"):
        subprocess.run(["bash", "-euo", "pipefail", "-c", jsonl], cwd=root, check=True, capture_output=True)
        return
    workspace = Workspace.load(str(root))
    result = run_batch(parse_actions(jsonl, workspace), workspace, best_effort=False)
    if result.status != "success":
        for action in result.to_json()["results"]:
            reasons = [(r["code"], r["message"]) for r in action.get("reasons", [])]
            print(f"  line {action['line']} {action['refactoring']}: {action['status']} {reasons}")
        sys.exit(1)
    for path, text in workspace.apply_edits(result.edits).items():
        (root / path).write_text(text)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def riktig_version() -> str:
    """The commit of the imported riktig code, marked `-dirty` when its source differs from that commit."""
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=RIKTIG, capture_output=True, text=True, check=True).stdout.strip()

    dirty = git("status", "--porcelain", "--", "src")
    return git("rev-parse", "--short", "HEAD") + ("-dirty" if dirty else "")


_steps_seen = 0


def command_step(message: str, command: str) -> None:
    """An automated, non-riktig step (such as a pinned formatter), recorded as a .sh file and replayed the same way."""
    _record(message, "a", command + "\n", ".sh", command.split()[1] if command.startswith("uvx") else command)


def step(message: str, *requests) -> None:
    if _skip():
        return
    requests = tuple(requests[0]()) if callable(requests[0]) else requests
    jsonl = recording_of(requests)
    kinds = ", ".join(sorted({json.loads(line)["refactoring"] for line in jsonl.splitlines()}))
    _record(message, "r", jsonl, ".jsonl", f"riktig-py {kinds}", f"Riktig-Version: RiktigRefactor.Python@{riktig_version()}\n")


def _skip() -> bool:
    """Steps that already have a recording are skipped, so a chain can be rerun after a failure."""
    global _steps_seen
    _steps_seen += 1
    return _steps_seen < len(list((ROOT / RECORDINGS).glob("[0-9]*.*"))) + 1


def _record(message: str, intention: str, content: str, suffix: str, tool: str, trailers: str = "") -> None:
    if suffix == ".sh" and _skip():
        return
    recordings = ROOT / RECORDINGS
    recordings.mkdir(parents=True, exist_ok=True)
    number = len(list(recordings.glob("[0-9]*.*"))) + 1
    slug = re.sub(r"[^a-z0-9]+", "-", message.lower()).strip("-")[:50]
    recording = recordings / f"{number:02d}-{slug}{suffix}"
    input_sha = sha(_text())

    apply_recording(ROOT, content, recording.name)
    recording.write_text(content)

    tests = subprocess.run([PY, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/tennis_test.py",
                            "-k", f"TennisGame{FILE.removeprefix('tennis').removesuffix('.py')}"],
                           cwd=ROOT, capture_output=True, text=True)
    print(f"{recording.name}: {tool}: {tests.stdout.strip().splitlines()[-1]}")
    if tests.returncode:
        sys.exit("TESTS FAILED")
    commit = (f"{intention} {message}\n\nRecorded {tool}: {RECORDINGS}/{recording.name}\n\n"
              f"{trailers}"
              f"Riktig-Input-Sha256: {input_sha}\n"
              f"Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\n")
    subprocess.run(["git", "add", FILE, str(recording.relative_to(ROOT))], cwd=ROOT, check=True)
    subprocess.run(["git", "commit", "-q", "-F", "-"], cwd=ROOT, input=commit, text=True, check=True)
    subprocess.run(["git", "push", "-q", "-u", "fork", "HEAD"], cwd=ROOT, check=True, capture_output=True)
