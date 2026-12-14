#!/usr/bin/env python3
"""Read, edit and check CHANGELOG.md for /git:changelog and /git:changelogger.

The skill writes the bullets and the title; this script picks the mode, computes the date,
edits the file and proves that the edit only inserted lines in today's block.

Subcommands (--variant utc for /git:changelog, local for /git:changelogger):
    state --variant V            mode, reason, today's date and block, language, deviations
    insert --variant V --bullets FILE [--title T] [--retitle T] [--language es|en]
           [--normalise] [--confirm-variant]
                                 add the bullets of FILE (one '- type: text' per entry, the top
                                 one first; indented lines continue a bullet) and check the result
    check --variant V [--retitled]
                                 check the pending diff of CHANGELOG.md against HEAD
    gate                         is there a pending change of CHANGELOG.md to commit?

Modes: create (no file), normalise (untracked and not canonical: rewrite it), insert
(canonical), stop (tracked and not canonical, or the other variant's file).

Prints one JSON object on standard output and 'ERROR [field] reason' on standard error.

Exit codes: 0 = ok, 1 = gate: no pending change, 2 = invalid argument or bullet, 3 = stopped,
nothing was written (the reason says why), 10 = unsupported Python.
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
import time  # noqa: E402
from datetime import datetime, timedelta, timezone  # noqa: E402
from difflib import SequenceMatcher  # noqa: E402
from pathlib import Path  # noqa: E402

import instance  # noqa: E402

EXIT_OK, EXIT_UNCHANGED, EXIT_INVALID, EXIT_STOP = 0, 1, 2, 3

NAME = "CHANGELOG.md"
TYPES = "feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert"
LINT = "<!-- markdownlint-disable MD013 MD024 MD022 MD032 -->"
HEADING_RE = re.compile(r"^## \[(\d{4}-\d{2}-\d{2})\] - (\S.*)$")
BULLET_RE = re.compile(rf"^- (?:{TYPES})(?:\([^)\s]+\))?!?: \S")
TITLES = {"es": "# Historial de cambios", "en": "# Changelog"}
SKILLS = {"utc": "/git:changelog", "local": "/git:changelogger"}


class Stop(Exception):
    def __init__(self, field, reason, code=EXIT_STOP):
        super().__init__(f"ERROR [{field}] {reason}")
        self.code = code


def git(*args, cwd=None, check=False):
    result = subprocess.run(
        ["git", "--no-pager", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if check and result.returncode != 0:
        raise Stop("git", result.stderr.strip() or f"git {args[0]} failed")
    return result


# ---------------------------------------------------------------- dates


def local_date(posix_tz, now=None):
    """Calendar day in a POSIX time zone, without any time-zone database."""
    instant = time.time() if now is None else now
    match = instance.POSIX_TZ_RE.match(posix_tz)
    if not match["dst"]:
        sign = -1 if match["offset"].startswith("-") else 1
        parts = [int(p) for p in match["offset"].lstrip("+-").split(":")] + [0, 0]
        # POSIX offsets count west of Greenwich: CST6 is UTC-6.
        west = sign * timedelta(hours=parts[0], minutes=parts[1], seconds=parts[2])
        return (datetime.fromtimestamp(instant, timezone.utc) - west).strftime("%Y-%m-%d")
    if hasattr(time, "tzset"):
        previous = os.environ.get("TZ")
        os.environ["TZ"] = posix_tz
        time.tzset()
        try:
            return time.strftime("%Y-%m-%d", time.localtime(instant))
        finally:
            if previous is None:
                del os.environ["TZ"]
            else:
                os.environ["TZ"] = previous
            time.tzset()
    # Python on Windows cannot change its zone; the `date` of Git Bash reads the same string.
    result = subprocess.run(
        ["date", "-d", f"@{int(instant)}", "+%Y-%m-%d"],
        env={**os.environ, "TZ": posix_tz},
        capture_output=True,
        text=True,
    )
    if result.returncode != 0 or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", result.stdout.strip()):
        raise Stop("local_tz", "cannot compute a date with daylight saving on this system")
    return result.stdout.strip()


def today(variant, data, now=None):
    if variant == "utc":
        return datetime.fromtimestamp(time.time() if now is None else now, timezone.utc).strftime("%Y-%m-%d")
    if not data.get("local_tz"):
        raise Stop("local_tz", "the instance declares no local time zone; use /git:changelog")
    return local_date(data["local_tz"], now)


# ---------------------------------------------------------------- reading


def note(variant, language, data):
    if variant == "utc":
        return "**Note:** All dates are in UTC."
    label = (data.get("local_tz_label") or {}).get(language) or data["local_tz"]
    if language == "es":
        return f"**Nota:** Todas las fechas están en zona horaria {label}."
    return f"**Note:** All dates are in {label}."


def header(variant, language, data):
    return [TITLES[language], "", note(variant, language, data), "", LINT]


def blocks(lines):
    """Positions of the level-2 headings outside code fences, as (index, line)."""
    found, fenced = [], False
    for index, line in enumerate(lines):
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced and line.startswith("## "):
            found.append((index, line))
    return found


def note_line(lines, first):
    return next((line for line in lines[1:first] if re.match(r"^\*\*Not[ae]:\*\*", line)), "")


def declared_variant(text):
    """utc, local or None, from the header note. 'UTC-6' names a local zone, not UTC."""
    if not text:
        return None
    return "utc" if re.search(r"\bUTC\b(?!\s*[-+−]\s*\d)", text) else "local"


def inspect(text):
    """Structure, declared variant, language and deviations of a changelog."""
    lines = text.splitlines()
    headings = blocks(lines)
    first = headings[0][0] if headings else len(lines)
    deviations, warnings = [], []
    if not lines or lines[0] not in TITLES.values():
        deviations.append(f"line 1 must be '{TITLES['en']}' or '{TITLES['es']}'")
    zone = note_line(lines, first)
    if not zone:
        deviations.append("no note names the time zone of the dates")
    above = [line for line in lines[:first] if line.strip()]
    if not above or above[-1] != LINT:
        deviations.append("the markdownlint comment must sit right above the first entry")
    dates = []
    for index, line in headings:
        match = HEADING_RE.match(line)
        if match:
            dates.append(match[1])
        else:
            deviations.append(f"line {index + 1}: not a '## [YYYY-MM-DD] - Title' heading")
    if any(line.startswith("### ") for line in lines):
        deviations.append("has ### headings")
    if len(set(dates)) != len(dates):
        deviations.append("has two blocks with the same date")
    if dates != sorted(dates, reverse=True):
        deviations.append("dates are not newest first")
    untyped = sum(1 for line in lines[first:] if line.startswith("- ") and not BULLET_RE.match(line))
    if untyped:
        warnings.append(f"{untyped} bullets have no valid type")
    return {
        "lines": lines,
        "headings": headings,
        "variant": declared_variant(zone),
        "language": "es" if lines and lines[0] == TITLES["es"] else "en",
        "deviations": deviations,
        "warnings": warnings,
    }


def block_range(found, date):
    """(heading index, end index) of a date's block, or None."""
    for position, (index, line) in enumerate(found["headings"]):
        match = HEADING_RE.match(line)
        if match and match[1] == date:
            following = found["headings"][position + 1 :]
            return index, following[0][0] if following else len(found["lines"])
    return None


def entries(lines):
    """Split lines into bullets, each with its continuation lines."""
    result = []
    for line in lines:
        if line.startswith("- "):
            result.append([line])
        elif line.strip() and line.startswith("  ") and result:
            result[-1].append(line)
        elif line.strip():
            raise Stop("bullets", f"not a bullet or its continuation: {line!r}", EXIT_INVALID)
    return result


def repository():
    root = git("rev-parse", "--show-toplevel").stdout.strip()
    if not root:
        raise Stop("repo", "not a Git repository", EXIT_INVALID)
    return Path(root)


def tracked(root):
    return git("ls-files", "--error-unmatch", "--", NAME, cwd=root).returncode == 0


def detect_language(root, data):
    """Main language of the documents for a new changelog: es, en, or the region's when none."""
    words = {
        "es": r"\b(?:el|los|las|una|para|con|por|que|del|esta|este|como|más|según)\b",
        "en": r"\b(?:the|and|for|with|that|this|from|are|when|which|your|into)\b",
    }
    listed = git("ls-files", "-co", "--exclude-standard", "--", "*.md", "docs/*.md", cwd=root).stdout.splitlines()
    documents = [p for p in listed if p != NAME and ("/" not in p or p.startswith("docs/"))]
    totals = {"es": 0, "en": 0}
    votes = {}
    for document in documents:
        try:
            text = (root / document).read_text(encoding="utf-8", errors="replace").lower()
        except OSError:
            continue
        text = re.sub(r"```.*?```", "", text, flags=re.S)
        count = {code: len(re.findall(pattern, text)) for code, pattern in words.items()}
        if sum(count.values()) < 5:
            continue
        totals = {code: totals[code] + count[code] for code in totals}
        votes[document] = max(count, key=count.get)
    if not votes:
        return (data.get("region_language") or "en").split("-")[0], "no documents: the instance's default"
    readme = votes.get("README.md")
    major = max(totals, key=totals.get)
    if totals[major] >= 0.65 * sum(totals.values()) and readme in (None, major):
        return major, "main language of the documents"
    return "en", "several languages with no clear main one"


def read_state(variant, data):
    root = repository()
    path = root / NAME
    mode_default = {"multinational": "utc", "regional": "local"}.get(data.get("format_mode"))
    state = {
        "path": str(path),
        "variant": variant,
        "format_mode": data.get("format_mode"),
        "date": today(variant, data),
        "exists": path.is_file(),
        "tracked": False,
        "deviations": [],
        "warnings": [],
        "reason": None,
        "suggest": None,
    }
    if not path.is_file():
        state["mode"] = "create"
        if tracked(root):
            state.update(mode="stop", tracked=True, reason="deleted")
        elif mode_default is None:
            state.update(mode="stop", reason="no_format_mode")
        elif mode_default != variant:
            state.update(mode="stop", reason="other_default", suggest=SKILLS[mode_default])
        state["language"], state["language_reason"] = (
            ("en", "the UTC variant is always in English") if variant == "utc" else detect_language(root, data)
        )
        return state, None
    found = inspect(path.read_text(encoding="utf-8"))
    state.update(
        tracked=tracked(root), language=found["language"], deviations=found["deviations"], warnings=found["warnings"]
    )
    state["language_reason"] = "existing entries"
    if found["variant"] and found["variant"] != variant:
        state.update(mode="stop", reason="other_variant", suggest=SKILLS[found["variant"]])
    elif not found["deviations"]:
        state["mode"] = "insert"
    elif state["tracked"]:
        state.update(mode="stop", reason="not_canonical")
    else:
        state["mode"] = "normalise"
    span = block_range(found, state["date"])
    if span and state["mode"] == "insert":
        lines = found["lines"][span[0] : span[1]]
        state["today"] = {
            "title": HEADING_RE.match(lines[0])[2],
            "bullets": ["\n".join(entry) for entry in entries(lines[1:])],
        }
    return state, found


# ---------------------------------------------------------------- checking


def compare(before, after, date, retitled):
    """Reasons why after is not before plus lines in today's block (and its new title)."""
    old, new = before.splitlines(), after.splitlines()
    found = inspect(after)
    span = block_range(found, date)
    if span is None:
        return [f"there is no block for {date}"]
    first, last = span
    problems = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        removed = old[i1:i2]
        if removed:
            match = HEADING_RE.match(removed[0])
            titled = retitled and len(removed) == 1 and match and match[1] == date and j1 == first
            if not titled:
                problems.append(f"line {i1 + 1} of the previous version was removed or changed")
        if j1 < j2 and not (first <= j1 and j2 <= last):
            # difflib may start a new block's insertion one shared blank line or heading late.
            if any(new[j].strip() for j in range(j1, j2) if not first <= j < last):
                problems.append(f"lines {j1 + 1}-{j2} are outside the block for {date}")
    body = new[first + 1 : last]
    while body and not body[-1].strip():
        body.pop()
    if not body or body[0].strip() or any(not line.strip() for line in body[1:]):
        problems.append("the block needs one blank line after its heading and none between its bullets")
    if last < len(new) and (new[last - 1].strip() or not new[last - 2].strip()):
        problems.append("one blank line must separate the block from the next one")
    return problems + found["deviations"]


def committed(root):
    result = git("show", f"HEAD:{NAME}", cwd=root)
    return result.stdout if result.returncode == 0 else None


# ---------------------------------------------------------------- subcommands


def cmd_state(args, data):
    return read_state(args.variant, data)[0]


def cmd_insert(args, data):
    state, found = read_state(args.variant, data)
    confirmed = args.confirm_variant and state["reason"] in ("other_default", "no_format_mode")
    if state["mode"] == "stop" and not confirmed:
        hint = f"; use {state['suggest']}" if state["suggest"] else ""
        raise Stop("mode", f"{state['reason']}{hint} {'; '.join(state['deviations'])}".strip())
    if state["mode"] == "normalise" and not args.normalise:
        raise Stop("mode", "the file is untracked and not canonical: pass --normalise with every bullet it must keep")
    path = Path(state["path"])
    source = sys.stdin.read() if args.bullets == "-" else Path(args.bullets).read_text(encoding="utf-8")
    bullets = entries(source.splitlines())
    for bullet in bullets:
        if not BULLET_RE.match(bullet[0]):
            raise Stop("bullets", f"must start with '- type: ' and a valid type: {bullet[0]!r}", EXIT_INVALID)
    for title in (args.title, args.retitle):
        if title is not None and (not title.strip() or "\n" in title):
            raise Stop("title", "must be one line of text", EXIT_INVALID)
    language = args.language or state["language"]
    if args.variant == "utc":
        language = "en"
    date, fresh = state["date"], found is None or state["mode"] == "normalise"
    before = "" if found is None else path.read_text(encoding="utf-8")
    lines = header(args.variant, language, data) if fresh else list(found["lines"])
    span = None if fresh else block_range(found, date)
    existing = entries(lines[span[0] + 1 : span[1]]) if span else []
    added = [bullet for n, bullet in enumerate(bullets) if bullet not in existing and bullet not in bullets[:n]]
    flat = [line for bullet in added for line in bullet]
    if span:
        if args.retitle:
            lines[span[0]] = f"## [{date}] - {args.retitle.strip()}"
        lines[span[0] + 2 : span[0] + 2] = flat
    elif flat:
        title = args.title or args.retitle
        if not title:
            raise Stop("title", f"there is no block for {date} yet: give its title", EXIT_INVALID)
        top = found["headings"][0][0] if not fresh and found["headings"] else len(lines)
        if not fresh and found["headings"]:
            newest = HEADING_RE.match(found["headings"][0][1])[1]
            if newest > date:
                raise Stop("date", f"the newest block is dated {newest}, after today ({date})")
        block = [f"## [{date}] - {title.strip()}", "", *flat]
        lines[top:top] = block + ([""] if top < len(lines) else [])
    elif args.retitle:
        raise Stop("title", f"there is no block for {date} to retitle", EXIT_INVALID)
    after = "\n".join(lines).rstrip("\n") + "\n"
    changed = after != before and bool(flat or args.retitle)
    if changed:
        problems = inspect(after)["deviations"] if fresh else compare(before, after, date, bool(args.retitle))
        if problems:
            raise Stop("result", "nothing written: " + "; ".join(problems))
        # A checkout with CRLF line endings keeps them, so the diff shows only the new lines.
        newline = "\r\n" if path.exists() and b"\r\n" in path.read_bytes() else "\n"
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".changelog-")
        with os.fdopen(handle, "w", encoding="utf-8", newline=newline) as stream:
            stream.write(after)
        os.chmod(temporary, path.stat().st_mode & 0o777 if path.exists() else 0o644)
        os.replace(temporary, path)
    return {
        "path": str(path),
        "mode": state["mode"] if not confirmed else "create",
        "date": date,
        "changed": changed,
        "added": len(added),
        "skipped": len(bullets) - len(added),
        "warnings": state["warnings"],
    }


def cmd_check(args, data):
    state, found = read_state(args.variant, data)
    if found is None:
        raise Stop("file", f"{NAME} does not exist")
    before = committed(repository())
    text = Path(state["path"]).read_text(encoding="utf-8")
    if before is None:
        problems = found["deviations"]
    elif before.splitlines() == found["lines"]:
        problems = []
    else:
        problems = compare(before, text, state["date"], args.retitled)
    if problems:
        raise Stop("check", "; ".join(problems))
    return {"path": state["path"], "valid": True, "date": state["date"], "new_file": before is None}


def cmd_gate(args, data):
    root = repository()
    status = git("--no-optional-locks", "status", "--porcelain", "--", NAME, cwd=root, check=True).stdout
    pending = bool(status.strip())
    print(json.dumps({"pending": pending, "status": status[:2] if pending else None}))
    if not pending:
        default = SKILLS["local" if data.get("format_mode") == "regional" else "utc"]
        print(f"ERROR [changelog] {NAME} has no pending change; run {default} first", file=sys.stderr)
        raise SystemExit(EXIT_UNCHANGED)
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, handler in (("state", cmd_state), ("insert", cmd_insert), ("check", cmd_check), ("gate", cmd_gate)):
        command = commands.add_parser(name)
        command.set_defaults(handler=handler)
        if name != "gate":
            command.add_argument("--variant", choices=("utc", "local"), required=True)
        if name == "insert":
            command.add_argument("--bullets", required=True, help="file with the new bullets, or - for standard input")
            command.add_argument("--title", help="title of today's block when it does not exist yet")
            command.add_argument("--retitle", help="new title of today's block, only on the user's explicit order")
            command.add_argument("--language", choices=("es", "en"), help="language of a new file")
            command.add_argument("--normalise", action="store_true", help="rewrite an untracked, non-canonical file")
            command.add_argument("--confirm-variant", action="store_true", help="the user confirmed this variant")
        if name == "check":
            command.add_argument("--retitled", action="store_true", help="today's title was replaced on purpose")
    args = parser.parse_args()
    try:
        result = args.handler(args, instance.load())
    except Stop as error:
        print(error, file=sys.stderr)
        return error.code
    except instance.InstanceError as error:
        print(error, file=sys.stderr)
        return EXIT_INVALID
    except (OSError, UnicodeError) as error:
        print(f"ERROR [file] {error}", file=sys.stderr)
        return EXIT_INVALID
    if result is not None:
        print(json.dumps(result, ensure_ascii=False))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
