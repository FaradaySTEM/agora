#!/usr/bin/env python3
"""Keep other people's lines out of this session's commits.

Two or more agent sessions, or a session and its user, can edit one working tree at once.
The plugin's hooks call `hook` before and after every file tool and shell command, and it
records in a private ledger who wrote each line of every file the session touches. `check`
then compares the index with that ledger before a commit.

Subcommands:
    hook                         read a hook event on standard input and update the ledger;
                                 prints nothing and always exits 0
    check [--repo DIR] [--accept PATH ...]
                                 is every staged hunk this session's own? --accept takes a
                                 file as staged, only at the user's explicit request
    gate [--repo DIR] [--accept PATH ...]
                                 does the repository declare a commit gate? If so, print its
                                 orchestrators and the request to send them

How a file is recorded: its lines, the deleted ones included, each with its author: 'base'
(committed when the session first touched the file), 'own' or 'foreign' (uncommitted at that
moment, or changed later by someone else). A line the session wrote over a foreign,
uncommitted one counts as foreign until that one is committed.

The ledger lives in {CACHE_DIR}/ledgers/<session-id>/ (mode 700, files 600) and holds the text
of the touched files, never of files Git ignores. Ledgers untouched for seven days are deleted.

A commit gate is a section of AGENTS.md (or CLAUDE.md) whose heading is 'Commit gate', with one
list item per orchestrator, in order of preference:

    ## Commit gate

    - `<session name or id>` on `<machine>`

A shell command is watched in its own folder's repository, in those of the paths it names, in
those the session already changed, and in every worktree of them all. A worktree that the
command itself creates starts clean, so all its pending changes are the session's.

`check` reports a file as 'unseen', not 'foreign', when neither this session nor any other
recorded it: nothing points to another writer, but nothing proves that it is the session's.

Limits: a change someone else makes while one of the session's own shell commands runs is
recorded as the session's; a change made by a command left in the background after its tool
call ended is recorded as foreign, or not at all.

Exit codes: 0 = ok (hook: always), 1 = check: foreign hunks staged, 2 = invalid argument or
repository, 3 = check: no ledger for this session, review the diff by hand, 4 = check: nothing
foreign, but unseen files staged, 10 = unsupported Python.
"""

import sys

import python_check

try:
    python_check.require()
except SystemExit:
    if sys.argv[1:2] == ["hook"]:
        sys.exit(0)  # a hook never breaks a tool; check and gate explain the interpreter
    raise

import argparse  # noqa: E402
import contextlib  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import shlex  # noqa: E402
import shutil  # noqa: E402
import socket  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
from difflib import SequenceMatcher  # noqa: E402
from pathlib import Path  # noqa: E402

import instance  # noqa: E402
import plugin_version  # noqa: E402

EXIT_OK, EXIT_FOREIGN, EXIT_INVALID, EXIT_NO_LEDGER, EXIT_UNSEEN = 0, 1, 2, 3, 4

MAX_TEXT = 1_000_000  # larger files, and binary ones, are compared as a whole
MAX_SNAPSHOT = 64_000_000  # total text copied before one shell command
MAX_WATCHED = 20  # repositories and worktrees compared around one shell command
MAX_AGE = 7 * 24 * 3600
MAX_PENDING = 6 * 3600  # a tool that was refused or interrupted never reports its end
FILE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}
SHELL_TOOLS = {"Bash", "PowerShell"}
ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


# ---------------------------------------------------------------- Git


def git(root, *args, text=True):
    """Output of a Git command, or None when it fails."""
    command = ["git", "--no-pager", "--no-optional-locks", "-C", str(root), *args]
    try:
        result = subprocess.run(command, capture_output=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.decode("utf-8", "surrogateescape") if text else result.stdout


def toplevel(folder):
    found = git(folder, "rev-parse", "--show-toplevel")
    return os.path.realpath(found.rstrip("\n")) if found else None


def worktrees(root):
    """Every existing worktree of a repository, the main one included."""
    output = git(root, "worktree", "list", "--porcelain") or ""
    paths = [line[len("worktree ") :] for line in output.splitlines() if line.startswith("worktree ")]
    return [os.path.realpath(path) for path in paths if os.path.exists(os.path.join(path, ".git"))]


def dirty_paths(root):
    """Paths with staged, unstaged or untracked changes, relative to the root."""
    output = git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames")
    return [entry[3:] for entry in (output or "").split("\0") if len(entry) > 3]


def blob(root, name):
    """Bytes of a Git object such as HEAD:path or :path, or None when it does not exist."""
    return git(root, "cat-file", "blob", name, text=False)


# ---------------------------------------------------------------- contents


def digest(data):
    return hashlib.sha256(data).hexdigest()


def to_lines(data):
    """Lines of a text content (line endings normalised), or None for binary or large ones."""
    if data is None:
        return []
    if len(data) > MAX_TEXT or b"\0" in data[:8000]:
        return None
    return data.decode("utf-8", "surrogateescape").replace("\r\n", "\n").split("\n")


def read_file(path):
    """Content of a working-tree file as Git would store it, or None when there is none."""
    try:
        if os.path.islink(path):
            return os.fsencode(os.readlink(path))
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return None


# ---------------------------------------------------------------- line authorship
#
# A record is {"root", "path", "opaque", "dirty", "left", "lines", "next"}. Each line is
# [id, text, added_by, deleted_by, over]: deleted lines stay in place as tombstones, and
# `over` lists the ids of the lines a change of the session replaced.

ID, TEXT, ADDED, DELETED, OVER = range(5)


def opcodes(old, new):
    """Opcodes of a line diff, with the common start and end taken out first for speed."""
    start = 0
    while start < len(old) and start < len(new) and old[start] == new[start]:
        start += 1
    end = 0
    while end < len(old) - start and end < len(new) - start and old[-1 - end] == new[-1 - end]:
        end += 1
    a, b = old[start : len(old) - end], new[start : len(new) - end]
    codes = [("equal", 0, start, 0, start)] if start else []
    if a or b:
        matcher = SequenceMatcher(None, a, b, autojunk=len(a) * len(b) > 25_000_000)
        codes += [(t, i1 + start, i2 + start, j1 + start, j2 + start) for t, i1, i2, j1, j2 in matcher.get_opcodes()]
    if end:
        codes.append(("equal", len(old) - end, len(old), len(new) - end, len(new)))
    return codes


def new_record(root, path, base):
    record = {"root": root, "path": path, "opaque": False, "dirty": False, "left": [], "lines": [], "next": 0}
    lines = to_lines(base)
    if lines is None:
        record["opaque"] = True
    else:
        record["lines"] = [[n, text, "base", None, []] for n, text in enumerate(lines)]
        record["next"] = len(lines)
    record["current"] = digest(base) if base is not None else None
    return record


def advance(record, content, author):
    """Move a record to a new content, crediting every difference to one author."""
    now = digest(content) if content is not None else None
    if now == record["current"]:
        return
    record["current"] = now
    if author == "own":
        record["left"].append(now)
    else:
        record["dirty"] = True
    lines = to_lines(content)
    if lines is None or record["opaque"]:
        record.update(opaque=True, lines=[])
        return
    live = [n for n, item in enumerate(record["lines"]) if item[DELETED] is None]
    items, position = [], 0
    for tag, i1, i2, j1, j2 in opcodes([record["lines"][n][TEXT] for n in live], lines):
        stop = live[i2 - 1] + 1 if i2 > i1 else position
        chunk = record["lines"][position:stop]
        position = stop
        if tag == "equal":
            items += chunk
            continue
        replaced = [record["lines"][n] for n in live[i1:i2]]
        for item in replaced:
            item[DELETED] = author
        items += chunk
        over = [item[ID] for item in replaced] if author == "own" else []
        for text in lines[j1:j2]:
            items.append([record["next"], text, author, None, over])
            record["next"] += 1
    record["lines"] = items + record["lines"][position:]


# ---------------------------------------------------------------- ledger


class Ledger:
    """Private per-session store: one record per touched file and one snapshot per running tool."""

    def __init__(self, session, data):
        self.base = instance.cache_dir(data) / "ledgers"
        self.folder = self.base / session

    def exists(self):
        return self.folder.is_dir()

    def create(self):
        if self.exists():
            os.utime(self.folder)
            return
        for name in ("files", "pending", "blobs"):
            (self.folder / name).mkdir(parents=True, exist_ok=True, mode=0o700)
        for folder in (self.base, self.folder):
            os.chmod(folder, 0o700)
        limit = time.time() - MAX_AGE
        for old in self.base.iterdir():
            with contextlib.suppress(OSError):
                if old != self.folder and old.stat().st_mtime < limit:
                    shutil.rmtree(old, ignore_errors=True)

    @contextlib.contextmanager
    def lock(self):
        """One writer at a time: the tools of one session can run in parallel."""
        path, deadline = self.folder / "lock", time.time() + 5
        while True:
            try:
                os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
                break
            except FileExistsError:
                with contextlib.suppress(OSError):
                    if time.time() - path.stat().st_mtime > 30:
                        path.unlink()
                        continue
                if time.time() > deadline:
                    raise TimeoutError("the ledger is locked") from None
                time.sleep(0.02)
        try:
            yield
        finally:
            with contextlib.suppress(OSError):
                path.unlink()

    def write(self, path, data):
        handle, temporary = tempfile.mkstemp(dir=self.folder)  # mkstemp creates it with mode 600
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        os.replace(temporary, path)

    def record_path(self, root, path):
        return self.folder / "files" / (digest(f"{root}\0{path}".encode("utf-8", "surrogateescape")) + ".json")

    def load(self, root, path):
        try:
            return json.loads(self.record_path(root, path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def save(self, record):
        record["at"] = time.time_ns()
        self.write(self.record_path(record["root"], record["path"]), json.dumps(record).encode("utf-8"))
        self.remember(record["root"])

    def remember(self, root):
        """Keep watching a repository that the session changed, whatever later commands name."""
        data = os.fsencode(root)
        path = self.folder / "roots" / digest(data)
        if not path.exists():
            path.parent.mkdir(mode=0o700, exist_ok=True)
            self.write(path, data)

    def roots(self):
        folder = self.folder / "roots"
        found = [os.fsdecode(path.read_bytes()) for path in folder.iterdir()] if folder.is_dir() else []
        return sorted(root for root in found if os.path.isdir(root))

    def held_by_others(self, root, path):
        """Did another session of this machine record the file?"""
        name = self.record_path(root, path).name
        return any(other != self.folder and (other / "files" / name).exists() for other in self.base.iterdir())

    def store(self, data):
        """Keep a content until its tool ends; return its reference."""
        if data is None:
            return None
        name = digest(data)
        path = self.folder / "blobs" / name
        if path.exists():
            os.utime(path)
        elif len(data) <= MAX_TEXT:
            self.write(path, data)
        return name

    def clean(self):
        """Forget the snapshots of tools that never ended, and the contents nobody needs."""
        limit = time.time() - MAX_PENDING
        for folder in ("pending", "blobs"):
            for path in (self.folder / folder).iterdir():
                if path.stat().st_mtime < limit:
                    path.unlink(missing_ok=True)
        if not any((self.folder / "pending").iterdir()):
            for path in (self.folder / "blobs").iterdir():
                path.unlink(missing_ok=True)

    def fetch(self, name):
        """Stored content, or None; large ones were never stored and stay opaque."""
        try:
            return (self.folder / "blobs" / name).read_bytes() if name else None
        except OSError:
            return b"\0" + name.encode()

    def touch(self, root, path, before, after, started):
        """Record one change of the session: the file went from `before` to `after`.

        When another tool of the session changed the file after this one started, `before` is
        older than the record: the difference between them is that tool's, not someone else's.
        """
        if before == after:
            return
        record = self.load(root, path)
        if record is None:
            record = new_record(root, path, blob(root, f"HEAD:{path}"))
        if (digest(after) if after is not None else None) == record["current"]:
            return
        if record.get("at", 0) <= started:
            advance(record, before, "foreign")
        advance(record, after, "own")
        self.save(record)


# ---------------------------------------------------------------- hook


def named_repositories(command, cwd):
    """Repositories a shell command works on: its folder and every path it names."""
    words = []
    with contextlib.suppress(ValueError):
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        words += list(lexer)
    # Paths inside heredocs and nested quotes, where shlex gives up or sees one long word.
    words += [match[1] for match in re.findall(r"(['\"])(.+?)\1", command)]
    words += re.findall(r"(?:~|\.{1,2})?/[^\s'\"`;|&<>()$]+", command)
    if os.name == "nt":
        # Drive paths, which the POSIX lexer strips of their backslashes, as PowerShell writes them.
        words += re.findall(r"[A-Za-z]:[\\/][^\s'\"`;|&<>()$]*", command)
    folders = [cwd]
    for word in dict.fromkeys(words):
        for part in {word, word.split("=", 1)[-1]}:
            if len(part) > 4096 or "\n" in part or not re.search(r"[/\\]|^\.\.$|^~", part):
                continue
            if os.name == "nt":
                part = re.sub(r"^/([A-Za-z])(?=/|$)", r"\1:", part)  # Git Bash's /c/Users is C:/Users
            part = os.path.expandvars(os.path.expanduser(part.replace("\\ ", " ")))
            path = os.path.join(cwd, part)
            while path and not os.path.isdir(path) and os.path.dirname(path) != path:
                path = os.path.dirname(path)
            folders.append(path)
    roots = []
    for folder in list(dict.fromkeys(os.path.realpath(f) for f in folders))[:40]:
        if any(folder == root or folder.startswith(root + os.sep) for root in roots) and not os.path.exists(
            os.path.join(folder, ".git")
        ):
            continue
        root = toplevel(folder)
        if root and root not in roots:
            roots.append(root)
    return roots


def snapshot(ledger, root, paths):
    """References to the working-tree content of some paths."""
    found, total = {}, 0
    for path in paths:
        content = read_file(os.path.join(root, path))
        total += len(content or b"")
        found[path] = ledger.store(content) if total <= MAX_SNAPSHOT else (digest(content) if content else None)
    return found


def before_tool(ledger, event):
    tool, values = event.get("tool_name"), event.get("tool_input") or {}
    cwd = event.get("cwd") or os.getcwd()
    pending = {"tool": tool, "at": time.time_ns(), "head": {}, "files": {}}
    if tool in SHELL_TOOLS:
        roots = named_repositories(str(values.get("command") or ""), cwd)
        roots = list(dict.fromkeys(roots + ledger.roots()))
        pending["known"] = list(dict.fromkeys(roots + [tree for root in roots for tree in worktrees(root)]))
        for root in pending["known"][:MAX_WATCHED]:
            pending["files"][root] = snapshot(ledger, root, dirty_paths(root))
            pending["head"][root] = (git(root, "rev-parse", "--verify", "--quiet", "HEAD") or "").strip()
    else:
        located = locate(values.get(FILE_TOOLS[tool]), cwd)
        if located:
            pending["files"][located[0]] = snapshot(ledger, located[0], [located[1]])
    ledger.write(pending_path(ledger, event), json.dumps(pending).encode("utf-8"))


def created_worktrees(pending):
    """Linked worktrees that appeared while the command ran."""
    known = pending.get("known", [])
    found = []
    for tree in dict.fromkeys(tree for root in known for tree in worktrees(root)):
        link = os.path.join(tree, ".git")  # a file, written when the worktree is created
        # One second of margin: some file systems keep coarser times than the clock.
        if tree not in known and os.path.isfile(link) and os.stat(link).st_mtime_ns >= pending["at"] - 10**9:
            found.append(tree)
    return found


def locate(path, cwd):
    """(root, relative path) of a file Git could commit, or None."""
    if not path:
        return None
    path = os.path.join(cwd, os.path.expanduser(str(path)))
    folder = os.path.dirname(path)
    while folder and not os.path.isdir(folder) and os.path.dirname(folder) != folder:
        folder = os.path.dirname(folder)
    root = toplevel(folder)
    if not root:
        return None
    real = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    relative = os.path.relpath(real, root).replace(os.sep, "/")
    if relative.startswith("../") or relative.startswith(".git/"):
        return None
    if git(root, "check-ignore", "--quiet", "--", relative) is not None:
        return None
    return root, relative


def pending_path(ledger, event):
    return ledger.folder / "pending" / (digest(str(event.get("tool_use_id")).encode()) + ".json")


def after_tool(ledger, event):
    path = pending_path(ledger, event)
    try:
        pending = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    for root, before in pending["files"].items():
        paths = list(before)
        if pending["tool"] in SHELL_TOOLS:
            paths = list(dict.fromkeys(paths + dirty_paths(root)))
        for name in paths:
            after = read_file(os.path.join(root, name))
            if name in before:
                previous = ledger.fetch(before[name])
                if (digest(after) if after is not None else None) == before[name]:
                    continue
            else:
                # Clean before the command, so it held what its commit of then holds.
                head = pending["head"].get(root)
                previous = blob(root, f"{head}:{name}") if head else None
            ledger.touch(root, name, previous, after, pending["at"])
    for root in created_worktrees(pending):
        ledger.remember(root)
        for name in dirty_paths(root):
            after = read_file(os.path.join(root, name))
            ledger.touch(root, name, blob(root, f"HEAD:{name}"), after, pending["at"])
    path.unlink(missing_ok=True)
    ledger.clean()


def cmd_hook(args, data):
    """Never raise, never print: a broken ledger must not break the user's tools."""
    with contextlib.suppress(Exception):
        event = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        session, tool = event.get("session_id"), event.get("tool_name")
        if not isinstance(session, str) or not ID_RE.match(session):
            return EXIT_OK
        if tool not in SHELL_TOOLS and tool not in FILE_TOOLS:
            return EXIT_OK
        ledger = Ledger(session, data)
        ledger.create()
        with ledger.lock():
            if event.get("hook_event_name") == "PreToolUse":
                before_tool(ledger, event)
            else:
                after_tool(ledger, event)
    return EXIT_OK


# ---------------------------------------------------------------- check


def staged_files(root):
    """(path, HEAD mode, index mode) of every staged change."""
    base = "HEAD" if git(root, "rev-parse", "--verify", "--quiet", "HEAD") else None
    if base is None:
        base = (git(root, "hash-object", "-t", "tree", os.devnull) or "").strip()
    output = git(root, "diff-index", "--cached", "--raw", "-z", "--no-renames", base)
    if output is None:
        raise ValueError("cannot read the index")
    fields = output.split("\0")
    return [(fields[n + 1], fields[n].split()[0].lstrip(":"), fields[n].split()[1]) for n in range(0, len(fields) - 1, 2)]


def align(texts, lines, wanted):
    """Map positions of `texts` to the recorded lines that hold them, in order."""
    pool = [item for item in lines if wanted(item)]
    found = {}
    for tag, i1, i2, j1, _ in opcodes(texts, [item[TEXT] for item in pool]):
        if tag == "equal":
            found.update({i1 + n: pool[j1 + n] for n in range(i2 - i1)})
    return found


def foreign_hunks(record, head, index):
    """Hunks of the staged diff that are not entirely the session's own."""
    lines = record["lines"]
    by_id = {item[ID]: item for item in lines}
    in_head = align(head, lines, lambda item: item[ADDED] == "base")
    # Lines committed after the first touch are no longer 'base'; find the rest of HEAD anywhere.
    rest = [n for n in range(len(head)) if n not in in_head]
    if rest:
        known = {item[ID] for item in in_head.values()}
        extra = align([head[n] for n in rest], lines, lambda item: item[ID] not in known)
        in_head.update({rest[n]: item for n, item in extra.items()})
    committed = {item[ID] for item in in_head.values()}
    in_index = align(index, lines, lambda item: item[DELETED] is None)

    def clean(item, seen=()):
        if item[ID] in committed or item[ADDED] == "base":
            return True
        if item[ADDED] != "own" or item[ID] in seen:
            return item[ADDED] == "own"
        return all(clean(by_id[n], (*seen, item[ID])) for n in item[OVER] if n in by_id)

    def added_by_session(position):
        item = in_index.get(position)
        if item is not None and item[ID] not in committed:
            return clean(item)
        # Not a line of the current file (staged earlier, then edited again): judge by its text.
        same = [i for i in lines if i[TEXT] == index[position] and i[ADDED] != "base" and i[ID] not in committed]
        return bool(same) and all(clean(i) for i in same)

    def deleted_by_session(position):
        item = in_head.get(position)
        if item is not None and item[DELETED]:
            return item[DELETED] == "own"
        same = [i for i in lines if i[TEXT] == head[position] and i[DELETED]]
        return bool(same) and all(i[DELETED] == "own" for i in same)

    found = []
    for tag, i1, i2, j1, j2 in opcodes(head, index):
        if tag == "equal":
            continue
        added = [n for n in range(j1, j2) if not added_by_session(n)]
        deleted = [n for n in range(i1, i2) if not deleted_by_session(n)]
        if added or deleted:
            found.append(
                {
                    "hunk": f"@@ -{i1 + 1 if i2 > i1 else i1},{i2 - i1} +{j1 + 1 if j2 > j1 else j1},{j2 - j1} @@",
                    "foreign_added": [n + 1 for n in added],
                    "foreign_deleted": [n + 1 for n in deleted],
                }
            )
    return found


def check_file(ledger, root, path, modes):
    record = ledger.load(root, path)
    if record is None:
        if ledger.held_by_others(root, path):
            return {"path": path, "status": "foreign", "reason": "another session changed the file, this one never did"}
        return {"path": path, "status": "unseen", "reason": "no session recorded a change to the file"}
    dirty = record["dirty"]
    # What someone else did since the session's last change is foreign too.
    advance(record, read_file(os.path.join(root, path)), "foreign")
    head, index = blob(root, f"HEAD:{path}"), blob(root, f":{path}")
    head_lines, index_lines = to_lines(head), to_lines(index)
    if "160000" in modes:
        return {"path": path, "status": "foreign", "reason": "submodule: review it by hand"}
    if record["opaque"] or head_lines is None or index_lines is None:
        if (digest(index) if index is not None else None) in record["left"] and not dirty:
            return {"path": path, "status": "own"}
        return {"path": path, "status": "foreign", "reason": "binary or large file with changes by someone else"}
    if index is None:
        index_lines = []  # a deletion
    hunks = foreign_hunks(record, head_lines, index_lines)
    if not hunks:
        return {"path": path, "status": "own"}
    return {"path": path, "status": "foreign", "reason": "hunks with lines this session did not write", "hunks": hunks}


def resolve(args):
    root = toplevel(args.repo)
    if not root:
        raise ValueError(f"{args.repo} is not a Git repository")
    accepted = set()
    for path in args.accept:
        full = os.path.join(root, path)
        full = os.path.join(os.path.realpath(os.path.dirname(full)), os.path.basename(full))
        accepted.add(os.path.relpath(full, root).replace(os.sep, "/"))
    return root, accepted


def run_check(args, data):
    root, accepted = resolve(args)
    files = staged_files(root)
    session = args.session or os.environ.get("CLAUDE_CODE_SESSION_ID") or ""
    ledger = Ledger(session, data) if ID_RE.match(session) else None
    result = {"repo": root, "ledger": bool(ledger and ledger.exists()), "files": [], "ok": True}
    if not result["ledger"]:
        result.update(ok=None, files=[{"path": path, "status": "unchecked"} for path, *_ in files])
        return result
    with ledger.lock():
        for path, *modes in files:
            if path in accepted:
                result["files"].append({"path": path, "status": "accepted"})
            else:
                result["files"].append(check_file(ledger, root, path, modes))
    result["ok"] = all(entry["status"] not in ("foreign", "unseen") for entry in result["files"])
    return result


def cmd_check(args, data):
    result = run_check(args, data)
    print(json.dumps(result, ensure_ascii=False))
    if result["ok"] is None:
        print("ERROR [ledger] no ledger for this session: review git diff --cached file by file", file=sys.stderr)
        return EXIT_NO_LEDGER
    foreign, unseen = (
        [entry["path"] for entry in result["files"] if entry["status"] == status] for status in ("foreign", "unseen")
    )
    if foreign:
        print(f"ERROR [foreign] staged lines this session did not write: {', '.join(foreign)}", file=sys.stderr)
    if unseen:
        print(f"ERROR [unseen] staged files that no session recorded: {', '.join(unseen)}", file=sys.stderr)
    return EXIT_FOREIGN if foreign else EXIT_UNSEEN if unseen else EXIT_OK


# ---------------------------------------------------------------- gate


def orchestrators(root):
    """(file, orchestrators) of the first instructions file that declares a commit gate."""
    for name in ("AGENTS.md", "CLAUDE.md"):
        try:
            lines = (Path(root) / name).read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        found, level, fenced = [], 0, False
        for line in lines:
            if line.lstrip().startswith("```"):
                fenced = not fenced
            heading = None if fenced else re.match(r"^(#+)\s+(.*?)\s*#*$", line)
            if heading:
                if heading[2].strip().lower() == "commit gate":
                    level = len(heading[1])
                elif level and len(heading[1]) <= level:
                    break
            elif level and not fenced and re.match(r"^\s*(?:[-*+]|\d+[.)])\s", line):
                names = re.findall(r"`([^`]+)`", line)
                if names:
                    found.append({"session": names[0], "machine": names[1] if len(names) > 1 else None})
        if level:
            return name, found
    return None, []


def cmd_gate(args, data):
    root, _ = resolve(args)
    source, listed = orchestrators(root)
    if source is None:
        print(json.dumps({"gated": False}))
        return EXIT_OK
    here = socket.gethostname().split(".")[0].lower()
    for entry in listed:
        entry["here"] = None if entry["machine"] is None else entry["machine"].split(".")[0].lower() == here
    checked = run_check(args, data)
    statuses = {entry["status"] for entry in checked["files"]}
    verdict = "foreign" if "foreign" in statuses else "unseen" if "unseen" in statuses else "ok"
    verdict = "no ledger" if checked["ok"] is None else verdict
    print(
        json.dumps(
            {
                "gated": True,
                "source": source,
                "machine": here,
                "orchestrators": listed,
                "request": {
                    "repo": root,
                    "branch": (git(root, "symbolic-ref", "--quiet", "--short", "HEAD") or "").strip(),
                    "staged": [entry["path"] for entry in checked["files"]],
                    "foreign_lines": verdict,
                    "accepted": [entry["path"] for entry in checked["files"] if entry["status"] == "accepted"],
                },
            },
            ensure_ascii=False,
        )
    )
    if not listed:
        print(f"ERROR [gate] {source} declares a commit gate without any orchestrator", file=sys.stderr)
        return EXIT_INVALID
    return EXIT_OK


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("hook").set_defaults(handler=cmd_hook)
    for name, handler in (("check", cmd_check), ("gate", cmd_gate)):
        command = commands.add_parser(name)
        command.set_defaults(handler=handler)
        command.add_argument("--repo", default=".")
        command.add_argument("--accept", action="append", default=[], metavar="PATH")
        command.add_argument("--session", help="session id (default: the active session)")
    args = parser.parse_args()
    if args.command != "hook":
        plugin_version.warn()
    try:
        return args.handler(args, instance.load())
    except (OSError, ValueError) as error:
        if args.command == "hook":
            return EXIT_OK
        text = str(error)
        print(text if text.startswith("ERROR [") else f"ERROR [repo] {text}", file=sys.stderr)
        return EXIT_INVALID


if __name__ == "__main__":
    sys.exit(main())
