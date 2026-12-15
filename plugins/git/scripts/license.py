#!/usr/bin/env python3
"""Write LICENSE and the licence footer of every README, from the instance and the profile.

Subcommands, both with [--repo DIR] [--licence SPDX] [--language en|es] [--confirm-owner]:
    plan        show the state of every file and what still needs the user; writes nothing
    apply [--approve-licence] [--approve-footer FILE ...]
                write them, or write nothing when an approval is missing

States of LICENSE: missing, same, differs (the same licence with other text, year or holder) and
other (another licence). States of each README: missing (no footer), same, differs (its marked
footer is another one) and unmarked (credit lines without markers, listed in `lines`).

`needs` lists what only the user can decide: 'owner' (origin is not in the instance's
namespaces: --confirm-owner), 'choice' (--licence), 'licence' (replacing LICENSE:
--approve-licence) and 'footer:<file>' (moving its unmarked lines into the marked block:
--approve-footer <file>). Nothing outside the markers and those lines is ever changed.

Prints one JSON object on standard output and 'ERROR [field] reason' on standard error.

Exit codes: 0 = ok, 1 = no profile, 2 = invalid argument, profile or file, 4 = apply: an approval
is missing and nothing was written, 10 = unsupported Python.
"""

import profile  # this plugin's own; it checks the interpreter and the installed version

import argparse
import contextlib
import datetime
import difflib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

import forge
import instance

EXIT_OK, EXIT_INVALID, EXIT_APPROVAL = 0, 2, 4

TEXTS = Path(__file__).resolve().parent.parent / "references" / "licences"
OTHER_NAMES = ("LICENSE.txt", "LICENSE.md", "LICENCE", "LICENCE.txt", "LICENCE.md", "COPYING")
README_RE = re.compile(r"^README(?:\.[A-Za-z]{2,3}(?:-[A-Za-z0-9]+)*)?\.md$")
START, END = "<!-- licence:start -->", "<!-- licence:end -->"
CREDIT_RE = re.compile(
    r"^(?:copyright\b.*\d{4}|©\s*\d{4}"
    # Only sentences about the project: «the icons are under MIT» credits somebody else.
    r"|this (?:project|repository|software|plugin)\b.*\b(?:created by|licen[cs]ed?)\b"
    r"|est[ea] (?:proyecto|repositorio|software|plugin)\b.*\b(?:elaborado por|licencia)\b)",
    re.I,
)
SHORT = {"GPL-3.0-or-later": "GPLv3", "MIT": "MIT"}
FOOTERS = {
    "en": {
        "credit": "This project was created by {author} and is distributed under the {licence} licence. "
        "See the LICENSE file for details.",
        "company": "{name}, {title}, for {org}",
        "copyright": "Copyright © {year}, {holder}.",
        "GPL-3.0-or-later": " This is free software under the terms of the GNU General Public License v3 or later.",
    },
    "es": {
        "credit": "Este proyecto fue elaborado por {author} y se distribuye bajo la licencia {licence}. "
        "Para más detalles, consulta el archivo LICENSE.",
        "company": "{name}, {title}, para {org}",
        "copyright": "Copyright © {year}, {holder}.",
        "GPL-3.0-or-later": " Este es software libre bajo los términos de la GNU General Public License v3 "
        "o posterior.",
    },
}


def fail(field, reason):
    raise forge.ForgeError(field, reason)


def read(path):
    """Text of a file with its own line endings."""
    with open(path, encoding="utf-8", newline="") as handle:
        return handle.read()


def write(path, text):
    """Replace a file at once, keeping its permissions."""
    path = Path(os.path.realpath(path))
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".licence-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise


def words(text):
    return " ".join(text.split())


# ---------------------------------------------------------------- LICENSE


def licence_text(spdx, data):
    template = TEXTS / f"{spdx}.txt"
    if spdx not in SHORT or not template.is_file():
        fail("licence", f"the plugin has no text for {spdx}")
    year = str(datetime.date.today().year)
    # Git for Windows may check the template out with CRLF: the licence is always written with LF.
    return read(template).replace("\r\n", "\n").replace("{YEAR}", year).replace("{HOLDER}", data["licence_holder"])


def identify(text):
    """SPDX identifier of a licence text among the ones this plugin knows, or None."""
    flat = words(text)
    title = flat[:60].upper()
    if title.startswith("GNU GENERAL PUBLIC LICENSE VERSION 3"):
        return "GPL-3.0-or-later"
    grant = "Permission is hereby granted, free of charge, to any person obtaining a copy of this software"
    # MIT-0 drops this condition, and other relatives add their own.
    return "MIT" if grant in flat and "The above copyright notice and this permission notice shall be" in flat else None


def licence_plan(root, data, wanted):
    path = root / "LICENSE"
    others = [name for name in OTHER_NAMES if (root / name).exists()]
    # On a case-insensitive disk the same file can answer to several names.
    if others and not path.exists():
        fail("licence", f"the licence is in {others[0]}: rename it to LICENSE first")
    current = read(path) if path.exists() else None
    found = identify(current) if current is not None else None
    allowed = data["licences"]
    if wanted and wanted not in allowed:
        fail("licence", f"'{wanted}' is not one of {', '.join(allowed)}")
    chosen = wanted or (allowed[0] if len(allowed) == 1 else found if found in allowed else None)
    result = {"file": "LICENSE", "current": found, "options": allowed, "chosen": chosen, "diff": None}
    if current is None:
        result["state"] = "missing"
    elif not chosen or found != chosen:
        result["state"] = "other"
    else:
        target = licence_text(chosen, data)
        result["state"] = "same" if words(target) == words(current) else "differs"
        if result["state"] == "differs":
            lines = difflib.unified_diff(current.splitlines(), target.splitlines(), "LICENSE", "new", lineterm="", n=0)
            result["diff"] = "\n".join(list(lines)[:80])
    return result


# ---------------------------------------------------------------- README


def footer(spdx, language, person, data, host):
    texts = FOOTERS[language]
    author = person["name"]
    account = ((person.get("forges") or {}).get(host) or {}).get("user")
    if account and data["project_mode"] == "personal":
        author = f"{author} (@{account})"
    if data["project_mode"] == "corporate":
        author = texts["company"].format(name=author, title=person["job_title"], org=data["org"])
    credit = texts["credit"].format(author=author, licence=SHORT[spdx])
    rights = texts["copyright"].format(year=datetime.date.today().year, holder=data["licence_holder"])
    return [START, "", "---", "", f"*{credit}*", "", f"*{rights}{texts.get(spdx, '')}*", "", END]


def unmarked_lines(lines):
    """Indexes of the credit lines outside code blocks, with the rule right above them."""
    found, fenced = [], False
    for index, line in enumerate(lines):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced and CREDIT_RE.match(line.strip().lstrip("*_> ")):
            found.append(index)
    if found:
        above = found[0] - 1
        while above >= 0 and not lines[above].strip():
            above -= 1
        # With a blank line above, '---' is a rule; without it, it underlines a heading.
        if above > 0 and lines[above].strip() == "---" and not lines[above - 1].strip():
            found.insert(0, above)
    return found


def readme_plan(path, block):
    """The state of one README and the text it would have; `block` is None without a licence."""
    text = read(path)
    ending = "\r\n" if "\r\n" in text else "\n"
    lines = text.replace("\r\n", "\n").split("\n")
    starts = [n for n, line in enumerate(lines) if line.strip() == START]
    ends = [n for n, line in enumerate(lines) if line.strip() == END]
    result = {"file": path.name, "lines": []}
    if starts or ends:
        if len(starts) != 1 or len(ends) != 1 or ends[0] < starts[0]:
            fail("footer", f"{path.name} needs exactly one '{START}' followed by one '{END}'")
        if block is None or lines[starts[0] : ends[0] + 1] == block:
            return {**result, "state": "same" if block else "marked"}, text
        lines[starts[0] : ends[0] + 1] = block
        return {**result, "state": "differs"}, ending.join(lines)
    old = unmarked_lines(lines)
    result["lines"] = [{"line": n + 1, "text": lines[n]} for n in old]
    result["state"] = "unmarked" if old else "missing"
    kept = []
    for index, line in enumerate(lines):
        # A removed line leaves one of its two blank neighbours behind.
        if index in old or (not line.strip() and index - 1 in old and kept and not kept[-1].strip()):
            continue
        kept.append(line)
    while kept and not kept[-1].strip():
        kept.pop()
    return result, ending.join(kept + ([""] if kept else []) + (block or []) + [""])


# ---------------------------------------------------------------- plan and apply


def owner(root, data):
    """Is origin in one of the instance's namespaces, on its own forge?"""
    url = forge.git(str(root), "remote", "get-url", "origin")
    if not url:
        return {"origin": None, "host": None, "recognised": False}
    facts = forge.normalise(url)
    namespace = facts["namespace"].lower()
    own = [name.lower() for name in data.get("org_namespaces") or []]
    inside = any(namespace == name or namespace.startswith(name + "/") for name in own)
    recognised = inside and facts["host"] == data["forge_host"]
    return {"origin": f"{facts['host']}/{facts['project']}", "host": facts["host"], "recognised": recognised}


def make_plan(args, data):
    top = forge.git(args.repo, "rev-parse", "--show-toplevel")
    if not top:
        fail("repo", f"{args.repo} is not a Git repository")
    root, person = Path(top), profile.require_profile(data)
    language = args.language or (data.get("licence_footer_language") or "en").split("-")[0]
    if language not in FOOTERS:
        fail("language", f"no footer in '{language}': choose one of {', '.join(sorted(FOOTERS))}")
    belongs = owner(root, data)
    licence = licence_plan(root, data, args.licence)
    host = belongs["host"] or data["forge_host"]
    block = footer(licence["chosen"], language, person, data, host) if licence["chosen"] else None
    readmes, texts = [], {}
    for path in sorted(root.iterdir()):
        if README_RE.match(path.name) and path.is_file():
            entry, texts[path.name] = readme_plan(path, block)
            readmes.append(entry)
    needs = [] if belongs["recognised"] or args.confirm_owner else ["owner"]
    needs += [] if licence["chosen"] else ["choice"]
    needs += ["licence"] if licence["state"] in ("differs", "other") else []
    needs += [f"footer:{entry['file']}" for entry in readmes if entry["state"] == "unmarked"]
    plan = {
        "repo": top,
        "owner": belongs,
        "holder": data["licence_holder"],
        "language": language,
        "licence": licence,
        "footer": block[4:7:2] if block else None,
        "readmes": readmes,
        "needs": needs,
    }
    return plan, root, texts


def cmd_plan(args, data):
    print(json.dumps(make_plan(args, data)[0], ensure_ascii=False))
    return EXIT_OK


def cmd_apply(args, data):
    plan, root, texts = make_plan(args, data)
    approved = {f"footer:{name}" for name in args.approve_footer} | ({"licence"} if args.approve_licence else set())
    missing = [need for need in plan["needs"] if need not in approved]
    written = []
    if not missing:
        if plan["licence"]["state"] != "same":
            write(root / "LICENSE", licence_text(plan["licence"]["chosen"], data))
            written.append("LICENSE")
        for entry in plan["readmes"]:
            if entry["state"] != "same":
                write(root / entry["file"], texts[entry["file"]])
                written.append(entry["file"])
    result = {"repo": plan["repo"], "licence": plan["licence"]["chosen"], "written": written, "missing": missing}
    print(json.dumps(result, ensure_ascii=False))
    if missing:
        print(f"ERROR [approval] nothing was written; the user must decide: {', '.join(missing)}", file=sys.stderr)
        return EXIT_APPROVAL
    return EXIT_OK


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, handler in (("plan", cmd_plan), ("apply", cmd_apply)):
        command = commands.add_parser(name)
        command.set_defaults(handler=handler)
        command.add_argument("--repo", default=".")
        command.add_argument("--licence", metavar="SPDX")
        command.add_argument("--language")
        command.add_argument("--confirm-owner", action="store_true")
        if name == "apply":
            command.add_argument("--approve-licence", action="store_true")
            command.add_argument("--approve-footer", action="append", default=[], metavar="FILE")
    args = parser.parse_args()
    try:
        return args.handler(args, instance.load())
    except ValueError as error:  # ForgeError, FieldError and InstanceError
        text = str(error)
        print(text if text.startswith("ERROR [") else f"ERROR [file] {text}", file=sys.stderr)
        return getattr(error, "code", None) or EXIT_INVALID


if __name__ == "__main__":
    sys.exit(main())
