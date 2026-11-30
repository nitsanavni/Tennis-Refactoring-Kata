"""riktig rebase: rebase by replaying recorded riktig refactorings, never by applying diffs.

usage (through the `rr` wrapper, which picks the riktig checkout and its Python):
  rr record -m MESSAGE STEP.jsonl|-   locate, refactor with riktig, test, and commit one step with its recording
  rr rebase ONTO                     replay the branch's recorded steps since the merge base onto ONTO
  rr rebase --continue --decision KIND --reason TEXT   finish a stopped step (pending.jsonl may be edited)
  rr rebase --skip --reason TEXT     drop the stopped step (an empty commit records the decision)
  rr rebase --abort                  go back to the branch as it was
  rr test                            run the tests
  rr push                            push HEAD to origin/main, fast-forward only
  rr loop                            fetch, rebase onto origin/main, test, push; again when the push is rejected
  rr skill                           print riktig's own guide to its refactorings (command-line syntax)
  rr verify-main [REF] [--json]      replay every commit from its parent, exactly, and run the tests at REF

A recording is riktig batch JSONL whose every location carries both the resolved position and its locator,
`selectionPattern`: a regex (re.S) with one group that must match exactly once. A cursor (start == end) sits at the
start of the group, a range covers the group. Replaying re-locates by the locator, so positions may move.
"""

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tarfile
import io
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import riktigrefactor
from riktigrefactor import Workspace
from riktigrefactor.batch import parse_actions, run_batch

DECISIONS = ("relocated", "substituted", "override-reapproved", "dropped")
ACN = r"^(?:[.^!@] )?[a-zA-Z] (?=[A-Z])"  # an Arlo's Commit Notation prefix, such as "r " or ". r "
CO_AUTHOR = "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"


class Stop(Exception):
    """A step that cannot be replayed mechanically: it needs an agent's judgment."""


# --- git and configuration ---------------------------------------------------------------------------------------

def git(*args: str, cwd: Path | None = None, check: bool = True, env: dict | None = None, input: str | None = None
        ) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd or TOP, capture_output=True, text=True, check=check,
                          env={**os.environ, **(env or {})}, input=input)


def out(*args: str) -> str:
    return git(*args).stdout.strip()


def config_value(key: str, default: str = "") -> str:
    result = git("config", "--get", key, check=False)
    return result.stdout.strip() or default


TOP = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True).stdout.strip()
           or ".")


def settings() -> dict:
    """The kata's settings, from .riktig-rebase.json at the top of the repository."""
    defaults = {"root": "python", "recordings": "refactorings",
                "test": "python -m pytest -q -p no:cacheprovider tests/tennis_test.py"}
    path = TOP / ".riktig-rebase.json"
    return {**defaults, **(json.loads(path.read_text()) if path.exists() else {})}


SETTINGS = settings()
ROOT = SETTINGS["root"]  # the riktig workspace, relative to the top of the repository


def agent_of(email: str, name: str = "") -> str:
    """agent-N for the swarm's identities (agent-N@swarm.local), otherwise the name."""
    return email.split("@")[0] if email.endswith("@swarm.local") else (name or email)


def me() -> str:
    return agent_of(config_value("user.email"), config_value("user.name"))


def event(name: str, **fields) -> None:
    """Append one event to the shared log (git config riktig.events), atomically: one write with O_APPEND."""
    path = config_value("riktig.events") or os.environ.get("RR_EVENTS", "")
    if not path:
        return
    ts = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    record = {"ts": ts, "agent": me(), "event": name, **{k: v for k, v in fields.items() if v is not None}}
    line = (json.dumps(record) + "\n").encode()
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)


def riktig_version() -> str:
    pinned = config_value("riktig.version")
    if pinned:
        return pinned
    checkout = Path(riktigrefactor.__file__).resolve().parents[2]
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=checkout, capture_output=True, text=True)
    dirty = subprocess.run(["git", "status", "--porcelain", "--", "src"], cwd=checkout, capture_output=True,
                           text=True).stdout.strip()
    return (head.stdout.strip() or "unknown") + ("-dirty" if dirty else "")


# --- locating ----------------------------------------------------------------------------------------------------

def _position(text: str, offset: int) -> dict:
    return {"line": text.count("\n", 0, offset) + 1, "column": offset - (text.rfind("\n", 0, offset) + 1) + 1}


def _locations(value):
    """Every location in an action: a dict with a file and a selectionPattern (or a position)."""
    if isinstance(value, dict):
        if "file" in value and ("selectionPattern" in value or "start" in value):
            yield value
        else:
            for child in value.values():
                yield from _locations(child)
    elif isinstance(value, list):
        for child in value:
            yield from _locations(child)


def files_of(actions: list[dict]) -> list[str]:
    return sorted({location["file"] for action in actions for location in _locations(action)})


def locate(actions: list[dict], workspace: Path, notes: list[str] | None = None) -> list[dict]:
    """Resolve every locator in the current text: exactly one match, or Stop.

    A location without a selectionPattern keeps its position (allowed only after an agent's decision).
    """
    actions = json.loads(json.dumps(actions))
    for number, action in enumerate(actions, 1):
        for location in _locations(action):
            pattern = location.get("selectionPattern")
            if pattern is None:
                if notes is not None:
                    notes.append(f"action {number}: no locator, the recorded position is used as is")
                    continue
                raise Stop(f"action {number} ({action['refactoring']}): the location has no locator "
                           f"(selectionPattern), so it cannot be re-located")
            is_range = location.pop("span", False) or (
                "start" in location and location["start"] != location.get("end", location["start"]))
            text = (workspace / location["file"]).read_text()
            try:
                compiled = re.compile(pattern, re.S)
            except re.error as error:
                raise Stop(f"action {number}: the locator {pattern!r} is not a regex: {error}")
            if compiled.groups != 1:
                raise Stop(f"action {number}: the locator {pattern!r} must have exactly one group")
            matches = list(compiled.finditer(text))
            if len(matches) != 1:
                where = ", ".join(str(_position(text, m.start(1))["line"]) for m in matches[:5])
                raise Stop(f"action {number} ({action['refactoring']}): the locator {pattern!r} matches "
                           f"{len(matches)} times in {location['file']}" + (f" (lines {where})" if where else ""))
            match = matches[0]
            start = _position(text, match.start(1))
            end = _position(text, match.end(1)) if is_range else start
            if notes is not None and "start" in location and (location["start"], location["end"]) != (start, end):
                notes.append(f"action {number}: re-located {location['start']['line']}:{location['start']['column']}"
                             f" -> {start['line']}:{start['column']}")
            location["start"], location["end"] = start, end
    return actions


def overrides(actions: list[dict]) -> list[str]:
    """The options that let riktig change behavior on the agent's word, which must be re-justified on replay."""
    found = []
    for number, action in enumerate(actions, 1):
        for key, value in action.get("options", {}).items():
            if key.startswith("allow") and value:
                found.append(f"action {number} ({action['refactoring']}): {key}={json.dumps(value)}")
    return found


# --- running a step ----------------------------------------------------------------------------------------------

def run_actions(actions: list[dict], workspace: Path) -> dict[str, str]:
    """Run the actions as one all-or-nothing riktig batch on the files under workspace; return the new texts."""
    loaded = Workspace.load(str(workspace))
    jsonl = "".join(json.dumps(action) + "\n" for action in actions)
    result = run_batch(parse_actions(jsonl, loaded), loaded, best_effort=False)
    if result.status != "success":
        reasons = []
        for action in result.to_json()["results"]:
            for reason in action.get("reasons", []):
                reasons.append(f"action {action['line']} {action['refactoring']}: {action['status']}: "
                               f"{reason['code']}: {reason['message']}")
        raise Stop("riktig refused:\n  " + "\n  ".join(reasons or [result.status]))
    return loaded.apply_edits(result.edits)


def input_sha(workspace: Path, files: list[str]) -> str:
    digest = hashlib.sha256()
    for name in files:
        digest.update(name.encode() + b"\0" + (workspace / name).read_bytes() + b"\0")
    return digest.hexdigest()[:16]


def run_tests(log: bool = True) -> bool:
    command = [sys.executable if part == "python" else part for part in shlex.split(SETTINGS["test"])]
    tests = subprocess.run(command, cwd=TOP / ROOT, capture_output=True, text=True)
    last = (tests.stdout.strip().splitlines() or ["(no output)"])[-1]
    print(f"  tests: {last}")
    if tests.returncode:
        print("\n".join("    " + line for line in tests.stdout.splitlines()[-15:]))
    if log:
        event("tests-pass" if tests.returncode == 0 else "tests-fail", sha=out("rev-parse", "--short", "HEAD"),
              detail=last)
    return tests.returncode == 0


def next_recording(message: str) -> Path:
    directory = TOP / ROOT / SETTINGS["recordings"]
    directory.mkdir(parents=True, exist_ok=True)
    number = len(list(directory.glob("[0-9]*.*"))) + 1
    slug = re.sub(r"[^a-z0-9]+", "-", re.sub(ACN, "", message).lower()).strip("-")[:50]
    return directory / f"{number:02d}-{slug}.jsonl"


def apply_step(actions: list[dict], message: str, notes: list[str] | None = None,
               allow_overrides: bool = False) -> tuple[Path, str, list[str]]:
    """Locate, check overrides, run riktig, write the files and the recording, and test. Stop if any fails."""
    workspace = TOP / ROOT
    resolved = locate(actions, workspace, notes)
    found = overrides(resolved)
    if found and not allow_overrides:
        raise Stop("the step uses overrides, which were justified for the text they were recorded on and must be "
                   "re-approved:\n  " + "\n  ".join(found))
    files = files_of(resolved)
    sha = input_sha(workspace, files)
    for path, text in run_actions(resolved, workspace).items():
        (workspace / path).write_text(text)
    recording = next_recording(message)
    recording.write_text("".join(json.dumps(action) + "\n" for action in resolved))
    if not run_tests():
        git("checkout", "--", ROOT)
        recording.unlink()
        raise Stop("the tests fail after the refactoring (riktig accepted it, so the tests or a non-riktig change "
                   "disagree)")
    return recording, sha, files


def commit(subject: str, recording: Path | None, kinds: str, trailers: dict[str, str], files: list[str],
           author: tuple[str, str, str] | None = None, allow_empty: bool = False) -> str:
    body = f"{subject}\n\n"
    if recording is not None:
        body += f"Recorded riktig-py {kinds}: {recording.relative_to(TOP)}\n\n"
    body += "".join(f"{key}: {value}\n" for key, value in trailers.items() if value) + CO_AUTHOR + "\n"
    paths = [str(Path(ROOT) / name) for name in files] + ([str(recording.relative_to(TOP))] if recording else [])
    if paths:
        git("add", "--", *paths)
    env = {}
    if author:
        env = {"GIT_AUTHOR_NAME": author[0], "GIT_AUTHOR_EMAIL": author[1], "GIT_AUTHOR_DATE": author[2]}
    git("commit", "-q", "--no-verify", *(["--allow-empty"] if allow_empty else []), "-F", "-", env=env, input=body)
    return out("rev-parse", "--short", "HEAD")


def kinds_of(actions: list[dict]) -> str:
    return ", ".join(sorted({action["refactoring"] for action in actions}))


# --- record ------------------------------------------------------------------------------------------------------

def cmd_record(args) -> int:
    if (state_dir() / "state.json").exists():
        sys.exit("a riktig rebase is in progress: resolve it first (--continue, --skip or --abort)")
    if out("status", "--porcelain", "--", ROOT):
        sys.exit(f"{ROOT} has uncommitted changes: record steps on a clean tree")
    source = sys.stdin.read() if args.step == "-" else Path(args.step).read_text()
    actions = [json.loads(line) for line in source.splitlines() if line.strip()]
    notes: list[str] = []
    try:
        recording, sha, files = apply_step(actions, args.message, notes, allow_overrides=bool(args.justify))
    except Stop as stop:
        sys.exit(f"not recorded: {stop}")
    subject = args.message if re.match(ACN, args.message) else f"r {args.message}"
    trailers = {"Riktig-Version": f"RiktigRefactor.Python@{riktig_version()}", "Riktig-Input-Sha256": sha,
                "Riktig-Agent": me(), "Riktig-Override-Justification": args.justify}
    sha_ = commit(subject, recording, kinds_of(actions), trailers, files)
    print(f"recorded {sha_} {subject}  ({recording.relative_to(TOP)})")
    event("step-recorded", sha=sha_, step=subject)
    return 0


# --- rebase ------------------------------------------------------------------------------------------------------

def state_dir() -> Path:
    return Path(out("rev-parse", "--absolute-git-dir")) / "riktig-rebase"


def load_state() -> dict:
    path = state_dir() / "state.json"
    if not path.exists():
        sys.exit("no riktig rebase in progress")
    return json.loads(path.read_text())


def save_state(state: dict) -> None:
    state_dir().mkdir(exist_ok=True)
    (state_dir() / "state.json").write_text(json.dumps(state, indent=1))


def trailers_of(message: str) -> dict[str, str]:
    return dict(re.findall(r"^(Riktig-[\w-]+): (.*)$", message, re.M))


def recording_of(commit_sha: str, message: str) -> str | None:
    match = re.search(r"^Recorded [^:]*: (\S+\.(?:jsonl|sh))$", message, re.M)
    if match:
        path = match.group(1)
        if git("cat-file", "-e", f"{commit_sha}:{path}", check=False).returncode == 0:
            return path
    added = out("diff-tree", "--no-commit-id", "-r", "--name-only", "--diff-filter=A", commit_sha).splitlines()
    candidates = [p for p in added if f"/{SETTINGS['recordings']}/" in f"/{p}" and p.endswith(".jsonl")]
    return candidates[0] if len(candidates) == 1 else None


def subject_of(message: str) -> str:
    return message.splitlines()[0]


def author_of(commit_sha: str) -> tuple[str, str, str]:
    return tuple(out("log", "-1", "--format=%an%x00%ae%x00%aI", commit_sha).split("\0"))  # type: ignore


def replay_commit(source: str, actions: list[dict] | None = None, decision: str | None = None,
                  reason: str | None = None) -> str:
    """Replay one recorded commit on HEAD as a new commit. Stop when it needs judgment."""
    message = out("log", "-1", "--format=%B", source)
    old = trailers_of(message)
    author = author_of(source)
    if old.get("Riktig-Replay") == "dropped" and actions is None:
        return commit(subject_of(message), None, "", {**old, "Riktig-Replayed-From": old.get(
            "Riktig-Replayed-From", source[:12])}, [], author, allow_empty=True)
    if actions is None:
        path = recording_of(source, message)
        if path is None:
            raise Stop("the commit has no riktig recording: it is not a riktig refactoring and cannot be re-proved "
                       "(drop it with --skip, or re-do its intent as recorded steps)")
        actions = [json.loads(line) for line in out("show", f"{source}:{path}").splitlines() if line.strip()]
    notes: list[str] = []
    allow = bool(decision and "override-reapproved" in decision)
    recording, sha, files = apply_step(actions, subject_of(message), notes, allow)
    for note in notes:
        print(f"    {note}")
    trailers = {"Riktig-Version": f"RiktigRefactor.Python@{riktig_version()}", "Riktig-Input-Sha256": sha,
                "Riktig-Agent": old.get("Riktig-Agent") or agent_of(author[1], author[0]),
                "Riktig-Override-Justification": old.get("Riktig-Override-Justification"),
                "Riktig-Replayed-From": old.get("Riktig-Replayed-From", source[:12])}
    if decision:
        trailers.update({"Riktig-Replay": decision, "Riktig-Replay-Reason": reason, "Riktig-Replay-By": me()})
    else:  # carry an earlier decision forward: the judgment was made once and still applies to this recording
        trailers.update({k: old.get(k) for k in ("Riktig-Replay", "Riktig-Replay-Reason", "Riktig-Replay-By")})
    if decision and "override-reapproved" in decision:
        trailers["Riktig-Override-Justification"] = reason
    return commit(subject_of(message), recording, kinds_of(actions), trailers, files, author)


def stop_here(state: dict, source: str, stop: Stop, actions: list[dict] | None) -> int:
    directory = state_dir()
    state["current"] = source
    state["stops"] = state.get("stops", 0) + 1
    save_state(state)
    message = out("log", "-1", "--format=%B", source)
    if actions is None:
        path = recording_of(source, message)
        actions = ([json.loads(line) for line in out("show", f"{source}:{path}").splitlines() if line.strip()]
                   if path else [])
    (directory / "pending.jsonl").write_text("".join(json.dumps(a) + "\n" for a in actions))
    report = (f"riktig rebase stopped at {source[:12]} {subject_of(message)}\n"
              f"  authored by {agent_of(*reversed(author_of(source)[:2]))}\n"
              f"  reason: {stop}\n\n"
              f"The step needs judgment. Its actions are in {directory / 'pending.jsonl'}.\n"
              f"  - re-locate: edit the selectionPattern (or position) there, then\n"
              f"      rr rebase --continue --decision relocated --reason '...'\n"
              f"  - substitute: replace the actions with other riktig refactorings of the same intent, then\n"
              f"      rr rebase --continue --decision substituted --reason '...'\n"
              f"  - re-approve an override with a justification for the current code:\n"
              f"      rr rebase --continue --decision override-reapproved --reason '...'\n"
              f"  - drop the step:  rr rebase --skip --reason '...'\n"
              f"  - give up:        rr rebase --abort\n")
    (directory / "conflict.txt").write_text(report)
    print(report)
    event("judgment-stop", sha=source[:12], step=subject_of(message), detail=str(stop))
    return 2


def proceed(state: dict) -> int:
    while state["todo"]:
        source = state["todo"][0]
        message = out("log", "-1", "--format=%B", source)
        try:
            new = replay_commit(source)
        except Stop as stop:
            return stop_here(state, source, stop, None)
        print(f"  replayed {source[:12]} -> {new}  {subject_of(message)}")
        event("replay-ok", sha=new, step=subject_of(message), detail=f"from {source[:12]}")
        state["todo"].pop(0)
        save_state(state)
    return finish(state)


def finish(state: dict) -> int:
    git("checkout", "-q", "-B", state["branch"], "HEAD")
    (state_dir() / "state.json").unlink()
    for name in ("pending.jsonl", "conflict.txt"):
        (state_dir() / name).unlink(missing_ok=True)
    print(f"riktig rebase done: {state['branch']} is at {out('rev-parse', '--short', 'HEAD')}"
          f" on {state['onto'][:12]} ({state.get('stops', 0)} judgment stops)")
    return 0


def cmd_rebase(args) -> int:
    if args.abort:
        state = load_state()
        git("reset", "-q", "--hard")
        git("checkout", "-q", state["branch"])
        (state_dir() / "state.json").unlink()
        print(f"aborted: {state['branch']} is unchanged")
        return 0
    if args.cont or args.skip:
        state = load_state()
        source = state["current"]
        message = out("log", "-1", "--format=%B", source)
        if not args.reason:
            sys.exit("give the reason for your decision: --reason '...'")
        if args.skip:
            old = trailers_of(message)
            new = commit(subject_of(message), None, "", {
                "Riktig-Agent": old.get("Riktig-Agent") or agent_of(*reversed(author_of(source)[:2])),
                "Riktig-Replayed-From": old.get("Riktig-Replayed-From", source[:12]),
                "Riktig-Replay": "dropped", "Riktig-Replay-Reason": args.reason, "Riktig-Replay-By": me()},
                [], author_of(source), allow_empty=True)
            print(f"  dropped {source[:12]} (empty commit {new} records the decision)")
            event("judgment-resolved", sha=new, step=subject_of(message), detail=f"dropped: {args.reason}")
        else:
            decision = args.decision
            if not decision or any(d not in DECISIONS[:3] for d in decision.split(",")):
                sys.exit(f"--decision must be one or more of {', '.join(DECISIONS[:3])} (comma-separated)")
            pending = (state_dir() / "pending.jsonl").read_text()
            actions = [json.loads(line) for line in pending.splitlines() if line.strip()]
            try:
                new = replay_commit(source, actions, decision, args.reason)
            except Stop as stop:
                print(f"still not replayable: {stop}")
                return 2
            print(f"  replayed {source[:12]} -> {new}  {subject_of(message)}  [{decision}]")
            event("judgment-resolved", sha=new, step=subject_of(message), detail=f"{decision}: {args.reason}")
        state["todo"].pop(0)
        state["current"] = None
        save_state(state)
        return proceed(state)
    if (state_dir() / "state.json").exists():
        sys.exit("a riktig rebase is in progress: --continue, --skip or --abort it")
    if out("status", "--porcelain", "--untracked-files=no"):
        sys.exit("the working tree has changes: commit or discard them first")
    onto = out("rev-parse", args.onto)
    branch = out("rev-parse", "--abbrev-ref", "HEAD")
    if branch == "HEAD":
        sys.exit("check out a branch first")
    base = out("merge-base", "HEAD", onto)
    todo = out("rev-list", "--reverse", "--no-merges", f"{base}..HEAD").split()
    if base == onto:
        print(f"{branch} is already on {args.onto} ({onto[:12]}): nothing to replay")
        return 0
    print(f"riktig rebase of {branch} onto {args.onto} ({onto[:12]}): {len(todo)} step(s) since {base[:12]}")
    event("rebase-start", sha=onto[:12], detail=f"{len(todo)} steps onto {args.onto}")
    git("checkout", "-q", "--detach", onto)
    state = {"branch": branch, "orig_head": out("rev-parse", branch), "onto": onto, "todo": todo, "current": None}
    save_state(state)
    return proceed(state)


# --- test, push, loop --------------------------------------------------------------------------------------------

def cmd_test(args) -> int:
    return 0 if run_tests() else 1


def push() -> bool:
    head = out("rev-parse", "--short", "HEAD")
    result = git("push", "--porcelain", "origin", "HEAD:refs/heads/main", check=False)
    if result.returncode == 0:
        print(f"  pushed {head} to origin/main")
        event("push-ok", sha=head)
        return True
    lines = (result.stdout + result.stderr).strip().splitlines()
    reason = next((line.strip() for line in lines if "rejected" in line), lines[-1] if lines else "rejected")
    print(f"  push rejected: {reason}")
    event("push-rejected", sha=head, detail=reason)
    return False


def cmd_push(args) -> int:
    return 0 if push() else 1


def cmd_loop(args) -> int:
    for attempt in range(1, args.attempts + 1):
        print(f"attempt {attempt}: fetch")
        git("fetch", "-q", "origin")
        if (state_dir() / "state.json").exists():
            sys.exit("a riktig rebase is in progress: resolve it first (--continue, --skip or --abort)")
        status = cmd_rebase(argparse.Namespace(onto="origin/main", abort=False, cont=False, skip=False))
        if status:
            print("resolve the stop, then run `rr loop` again")
            return status
        if not run_tests():
            return 1
        if out("rev-parse", "HEAD") == out("rev-parse", "origin/main"):
            print("nothing to push: origin/main already has everything")
            return 0
        if push():
            return 0
    print(f"gave up after {args.attempts} rejected pushes")
    return 1


# --- verify-main -------------------------------------------------------------------------------------------------

def export(ref: str, into: Path) -> Path:
    archive = subprocess.run(["git", "archive", ref, ROOT], cwd=TOP, capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(into, filter="data")
    return into / ROOT


def tree_texts(workspace: Path) -> dict[str, bytes]:
    return {str(p.relative_to(workspace)): p.read_bytes() for p in sorted(workspace.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts}


def verify_commit(commit_sha: str) -> str:
    message = out("log", "-1", "--format=%B", commit_sha)
    trailers = trailers_of(message)
    changed = out("diff-tree", "--no-commit-id", "-r", "--name-only", f"{commit_sha}^", commit_sha, "--", ROOT)
    if trailers.get("Riktig-Replay") == "dropped":
        return "dropped (empty)" if not changed else "NOT VERIFIABLE (a dropped step that changes code)"
    if not changed:
        return "no code change"
    path = recording_of(commit_sha, message)
    if path is None:
        return "NOT VERIFIABLE (no recording)"
    actions = [json.loads(line) for line in out("show", f"{commit_sha}:{path}").splitlines() if line.strip()]
    with tempfile.TemporaryDirectory() as before, tempfile.TemporaryDirectory() as after:
        workspace = export(f"{commit_sha}^", Path(before))
        expected = tree_texts(export(commit_sha, Path(after)))
        problems = []
        try:  # the locator must still point at the recorded position on the parent
            if locate(actions, workspace) != actions:
                problems.append("locator resolves elsewhere")
        except Stop as stop:
            problems.append(f"locator: {stop}")
        try:
            for name, text in run_actions(actions, workspace).items():
                (workspace / name).write_text(text)
        except Stop as stop:
            return f"DIFFERS ({stop})"
        (workspace / path.removeprefix(ROOT + "/")).parent.mkdir(parents=True, exist_ok=True)
        (workspace / path.removeprefix(ROOT + "/")).write_bytes(expected.get(path.removeprefix(ROOT + "/"), b""))
        actual = tree_texts(workspace)
        if actual != expected:
            differing = sorted(k for k in set(actual) | set(expected) if actual.get(k) != expected.get(k))
            return f"DIFFERS ({', '.join(differing)})"
        return "reproduced" + (f" ({'; '.join(problems)})" if problems else "")


def cmd_verify(args) -> int:
    ref = args.ref
    rows = []
    for commit_sha in out("rev-list", "--reverse", "--no-merges", ref).split()[1:]:
        an, ae, cn, ce, subject = out("log", "-1", "--format=%an%x00%ae%x00%cn%x00%ce%x00%s", commit_sha).split("\0")
        trailers = trailers_of(out("log", "-1", "--format=%B", commit_sha))
        rows.append({"sha": commit_sha[:9], "author": agent_of(ae, an), "committer": agent_of(ce, cn),
                     "decision": trailers.get("Riktig-Replay", ""), "replayed_from": trailers.get(
                         "Riktig-Replayed-From", ""), "result": verify_commit(commit_sha), "subject": subject})
    with tempfile.TemporaryDirectory() as tmp:
        workspace = export(ref, Path(tmp))
        command = [sys.executable if part == "python" else part for part in shlex.split(SETTINGS["test"])]
        tests = subprocess.run(command, cwd=workspace, capture_output=True, text=True)
    tests_line = (tests.stdout.strip().splitlines() or ["(no output)"])[-1]
    failures = sum(not (r["result"].startswith(("reproduced", "dropped", "no code"))) for r in rows)
    failures += tests.returncode != 0
    if args.json:
        print(json.dumps({"ref": ref, "commits": rows, "tests": {"passed": tests.returncode == 0,
                                                                  "summary": tests_line}}, indent=1))
    else:
        print(f"{'sha':9}  {'author':10} {'committer':10} {'decision':20} {'result':12} subject")
        for r in rows:
            print(f"{r['sha']:9}  {r['author']:10} {r['committer']:10} {r['decision']:20} {r['result']:12} "
                  f"{r['subject']}")
        print(f"tests at {ref}: {tests_line}")
        print("verify-main: OK" if not failures else f"verify-main: {failures} problem(s)")
    return 1 if failures else 0


def cmd_skill(args) -> int:
    print((Path(riktigrefactor.__file__).parent / "SKILL.md").read_text())
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="rr", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    record = sub.add_parser("record")
    record.add_argument("-m", "--message", required=True)
    record.add_argument("--justify", help="the justification for an override such as allowOpenClass")
    record.add_argument("step")
    record.set_defaults(run=cmd_record)
    rebase = sub.add_parser("rebase")
    rebase.add_argument("onto", nargs="?")
    rebase.add_argument("--continue", dest="cont", action="store_true")
    rebase.add_argument("--skip", action="store_true")
    rebase.add_argument("--abort", action="store_true")
    rebase.add_argument("--decision")
    rebase.add_argument("--reason")
    rebase.set_defaults(run=cmd_rebase)
    sub.add_parser("test").set_defaults(run=cmd_test)
    sub.add_parser("skill").set_defaults(run=cmd_skill)
    sub.add_parser("push").set_defaults(run=cmd_push)
    loop = sub.add_parser("loop")
    loop.add_argument("--attempts", type=int, default=10)
    loop.set_defaults(run=cmd_loop)
    verify = sub.add_parser("verify-main")
    verify.add_argument("ref", nargs="?", default="HEAD")
    verify.add_argument("--json", action="store_true")
    verify.set_defaults(run=cmd_verify)
    args = parser.parse_args()
    if args.command == "rebase" and not (args.onto or args.cont or args.skip or args.abort):
        parser.error("rebase needs ONTO, --continue, --skip or --abort")
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
