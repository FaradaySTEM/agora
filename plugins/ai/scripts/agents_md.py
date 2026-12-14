#!/usr/bin/env python3
"""Leave AGENTS.md as a repository's instructions, imported by a plain-text CLAUDE.md.

Subcommands, both with [--repo DIR]:
    plan        show the state of both files and what `apply` would do; writes nothing
    apply [--choice notes|move] [--create]
                do it. --choice is the user's answer when CLAUDE.md has text of its own:
                `notes` puts the import above it, `move` appends it to AGENTS.md and leaves
                only the import. --create writes a minimal AGENTS.md when there is none

States:
    configured      CLAUDE.md already imports AGENTS.md: nothing to do
    import          CLAUDE.md is missing, is empty, repeats AGENTS.md or is a link to it (or a
                    broken one): the import file is written
    own-content     both files have text of their own: needs --choice
    migrate         only CLAUDE.md has content: it is renamed to AGENTS.md
    nothing         there are no instructions to import: needs --create
    link-elsewhere  CLAUDE.md is a link to another existing file: the user decides by hand

A link is recognised by the file system, by its index mode 120000 or by a content that is only a
path, which is how Windows checks a link out without link support. The index is touched only
where Git needs it: a tracked link is replaced in it, and a tracked CLAUDE.md is renamed in it.
It never commits.

Prints one JSON object on standard output and 'ERROR [field] reason' on standard error.

Exit codes: 0 = ok, 2 = invalid argument, repository or file, 3 = nothing done: there is nothing
to import, or the link needs a decision by hand, 4 = nothing done: --choice is missing,
10 = unsupported Python.
"""

import python_check

python_check.require()

import plugin_version  # noqa: E402

plugin_version.warn()

import argparse  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

EXIT_OK, EXIT_INVALID, EXIT_NOTHING, EXIT_CHOICE = 0, 2, 3, 4

AGENTS, CLAUDE = "AGENTS.md", "CLAUDE.md"
IMPORT = f"@{AGENTS}"
MINIMAL = "# AGENTS.md\n\nInstructions for AI coding agents working in this repository.\n"
IMPORT_RE = re.compile(r"(?:^|\s)@(?:\./)?AGENTS\.md(?![\w/-]|\.\w)")
BARE_PATH_RE = re.compile(r"[\w./\\-]+\.md")
# Text that only Claude Code understands: its files, imports, tools and features.
CLAUDE_ONLY_RE = re.compile(
    r"\bclaude\b|CLAUDE_|(?:^|\s)@[\w.~/-]+\.\w+|\b(?:subagents?|slash commands?|plan mode)\b", re.I
)


class Stop(ValueError):
    """An error whose text is 'ERROR [field] reason'."""

    def __init__(self, field, reason):
        super().__init__(f"ERROR [{field}] {reason}")


def git(root, *args, check=True):
    result = subprocess.run(
        ["git", "--no-pager", "-C", str(root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and result.returncode != 0:
        raise Stop("git", result.stderr.strip() or f"git {args[0]} failed")
    return result.stdout


class Entry:
    """One of the two files: what it holds, and the target when it is a link."""

    def __init__(self, root, name):
        self.path = root / name
        self.name = name
        mode = git(root, "ls-files", "-s", "--", name).split(" ", 1)[0]
        self.tracked = bool(mode)
        self.exists = os.path.lexists(self.path)
        self.target, self.text = None, ""
        if not self.exists:
            return
        if self.path.is_symlink():
            self.target = os.readlink(self.path)
            return
        if not self.path.is_file():
            raise Stop("file", f"{name} is not a file")
        try:
            # 'utf-8-sig' drops the mark that some Windows editors put before the first character.
            with open(self.path, encoding="utf-8-sig", newline="") as handle:
                self.text = handle.read()
        except UnicodeDecodeError:
            raise Stop("file", f"{name} is not UTF-8 text") from None
        bare = self.text.strip()
        if bare and (mode == "120000" or BARE_PATH_RE.fullmatch(bare)):
            self.target = bare.replace("\\", "/")

    def points_to(self, other):
        return self.target is not None and os.path.normpath(self.target) == other

    @property
    def content(self):
        """Its own text, with LF line endings; a link has none."""
        return "" if self.target is not None else self.text.replace("\r\n", "\n")


def imports_agents(text):
    """Is there an import of AGENTS.md that Claude Code follows, outside code?"""
    fenced = False
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced and IMPORT_RE.search(re.sub(r"`[^`]*`", "", line)):
            return True
    return False


def decide(root, agents, claude):
    """(state, why) from the decision table of the header."""
    # AGENTS.md linked to CLAUDE.md is the same single file the other way round.
    has_agents = agents.exists and bool(agents.content.strip())
    if agents.target is not None and not agents.points_to(CLAUDE):
        raise Stop("file", f"{AGENTS} is a link to {agents.target}: replace it with a regular file first")
    if claude.target is not None:
        if claude.points_to(AGENTS):
            return ("import", "link") if has_agents else ("nothing", "broken link")
        if (root / claude.target).exists():
            return "link-elsewhere", f"link to {claude.target}"
        return ("import", "broken link") if has_agents else ("nothing", "broken link")
    text = claude.content.strip()
    if imports_agents(claude.content):
        return ("configured", "") if has_agents else ("nothing", f"{CLAUDE} imports an {AGENTS} without text")
    if has_agents:
        if not text:
            return "import", "empty" if claude.exists else "missing"
        return ("import", f"same text as {AGENTS}") if text == agents.content.strip() else ("own-content", "")
    return ("migrate", "") if text else ("nothing", "no instructions")


def claude_only(text):
    found = [{"line": n, "text": line.strip()} for n, line in enumerate(text.splitlines(), 1)]
    return [item for item in found if CLAUDE_ONLY_RE.search(item["text"])]


def load(repo):
    result = subprocess.run(["git", "-C", repo, "rev-parse", "--show-toplevel"], capture_output=True, encoding="utf-8")
    if result.returncode != 0:
        raise Stop("repo", f"{repo} is not a Git repository")
    root = Path(result.stdout.rstrip("\r\n"))
    for name in os.listdir(root):
        # On macOS and Windows, writing CLAUDE.md would overwrite a claude.md.
        if name.upper() in (AGENTS.upper(), CLAUDE.upper()) and name not in (AGENTS, CLAUDE):
            raise Stop("file", f"rename {name} to {AGENTS if name.upper() == AGENTS.upper() else CLAUDE} first")
    return root, Entry(root, AGENTS), Entry(root, CLAUDE)


def language():
    """Conversation language of the `git` plugin's profile, or None."""
    path = os.environ.get("AGORA_GIT_PROFILE") or Path.home() / ".config" / "agora" / "git-profile.json"
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle).get("language")
    except (OSError, ValueError, AttributeError):
        return None


def describe(root, agents, claude):
    state, why = decide(root, agents, claude)
    own = claude.content if state in ("own-content", "migrate") else ""
    return {
        "repo": str(root),
        "language": language(),
        "state": state,
        "why": why,
        "own_content": own or None,
        "claude_only": claude_only(own),
        "others": [name for name in (".claude/CLAUDE.md", "CLAUDE.local.md") if os.path.lexists(root / name)],
    }


# ---------------------------------------------------------------- writing


def write(path, text):
    """Replace a file at once with exactly this text."""
    mode = path.stat().st_mode & 0o777 if path.is_file() and not path.is_symlink() else 0o644
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".agents-md-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


def write_import(root, claude, notes=""):
    """Write CLAUDE.md; a tracked link also changes its type in the index."""
    link = claude.target is not None and claude.tracked
    write(claude.path, f"{IMPORT}\n" + (f"\n{notes.strip()}\n" if notes.strip() else ""))
    if link:
        # Without links, Git on Windows would keep mode 120000 for a changed file.
        git(root, "rm", "--quiet", "--cached", "--", CLAUDE)
        git(root, "add", "--force", "--", CLAUDE)


def append_to_agents(agents, text):
    ending = "\r\n" if "\r\n" in agents.text else "\n"
    joined = f"{agents.content.rstrip()}\n\n{text.strip()}\n"
    write(agents.path, joined.replace("\n", ending))


def migrate(root, agents, claude):
    if agents.exists:  # empty, or a link to CLAUDE.md
        if agents.tracked:
            git(root, "rm", "--quiet", "--cached", "--force", "--", AGENTS)
        agents.path.unlink()
    if claude.tracked:
        git(root, "mv", "--", CLAUDE, AGENTS)
    else:
        os.rename(claude.path, agents.path)
    # Left out of the index: added to it, Git would no longer show the rename.
    write(claude.path, f"{IMPORT}\n")


def cmd_plan(args):
    print(json.dumps(describe(*load(args.repo)), ensure_ascii=False))
    return EXIT_OK


def cmd_apply(args):
    root, agents, claude = load(args.repo)
    plan = describe(root, agents, claude)
    state, changed, code = plan["state"], [], EXIT_OK
    if state == "import":
        write_import(root, claude)
        changed = [CLAUDE]
    elif state == "own-content" and args.choice == "notes":
        write_import(root, claude, claude.content)
        changed = [CLAUDE]
    elif state == "own-content" and args.choice == "move":
        append_to_agents(agents, claude.content)
        write_import(root, claude)
        changed = [AGENTS, CLAUDE]
    elif state == "own-content":
        code = EXIT_CHOICE
    elif state == "migrate":
        migrate(root, agents, claude)
        changed = [AGENTS, CLAUDE]
    elif state == "nothing" and args.create:
        write(agents.path, MINIMAL)
        changed = [AGENTS]
        if not imports_agents(claude.content):
            write_import(root, claude)
            changed.append(CLAUDE)
    elif state in ("nothing", "link-elsewhere"):
        code = EXIT_NOTHING
    print(json.dumps({**plan, "changed": changed}, ensure_ascii=False))
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, handler in (("plan", cmd_plan), ("apply", cmd_apply)):
        command = commands.add_parser(name)
        command.set_defaults(handler=handler)
        command.add_argument("--repo", default=".")
        if name == "apply":
            command.add_argument("--choice", choices=("notes", "move"))
            command.add_argument("--create", action="store_true")
    args = parser.parse_args()
    try:
        return args.handler(args)
    except Stop as error:
        print(error, file=sys.stderr)
    except OSError as error:
        print(f"ERROR [file] {error}", file=sys.stderr)
    return EXIT_INVALID


if __name__ == "__main__":
    sys.exit(main())
