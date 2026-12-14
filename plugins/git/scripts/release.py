#!/usr/bin/env python3
"""Check everything a release needs before /git:release publishes it. Publishes nothing.

    release.py check vX.Y.Z [--repo DIR] [--platform github|gitlab]

It fetches `origin` with its tags and prints one JSON object:

    problems    what stops the release: a dirty tree, another branch, a branch out of sync, badly
                formatted or duplicated version tags, releases without a tag, the version in use
    questions   what the user must confirm: a version that does not match the changes
    previous    the latest version tag, and whether it comes from the original repository of a fork
    bump        the part of the version that the changes require and the one that was asked
    commits, changelog
                the changes since the previous tag; the changelog's are the entries that its file
                did not have at that tag, so no date or time zone is involved

Exit codes: 0 = ready, 1 = ready, but the user must answer the questions, 2 = invalid argument
or repository, 3 = problems: publish nothing, 10 = unsupported Python. Errors go to standard
error as 'ERROR [field] reason'.
"""

import changelog  # checks the interpreter and the installed version of the plugin

import argparse
import json
import re
import sys

import forge
import instance

EXIT_READY, EXIT_ASK, EXIT_INVALID, EXIT_PROBLEMS = 0, 1, 2, 3

VERSION_RE = re.compile(r"^v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
BARE_RE = re.compile(r"^\d+(?:\.\d+)+")
LIKE_RE = re.compile(r"^v\d")
SUBJECT_RE = re.compile(r"^(?P<type>[a-z]+)(?:\([^)]+\))?(?P<breaking>!)?: ")
BREAKING_RE = re.compile(r"^BREAKING[ -]CHANGE: ", re.M)
LEVELS = ["patch", "minor", "major"]


def parts(version):
    return tuple(int(n) for n in VERSION_RE.match(version).groups())


def remote_tags(repo, remote):
    """Tag names of a remote, or None when it cannot be read."""
    output = forge.git(repo, "ls-remote", "--tags", "--refs", remote)
    return None if output is None else {line.split("refs/tags/", 1)[1] for line in output.splitlines()}


def releases(facts):
    """[(tag, name)] of the releases of the project itself, never of its original repository."""
    path = forge.project_path(facts["platform"], facts["project"]) + "/releases?per_page=100"
    code, data = forge.api(facts["platform"], facts["host"], path, paginate=True)
    if code != 0 or not isinstance(data, list):
        raise forge.ForgeError("releases", f"cannot list the releases of {facts['project']}")
    return [(item.get("tag_name"), item.get("name")) for item in data]


def commits(repo, previous, branch):
    span = f"{previous}..{branch}" if previous else branch
    output = forge.git(repo, "log", "--no-merges", "--format=%h%x1f%s%x1f%b%x1e", span)
    found = []
    for record in (output or "").split("\x1e"):
        if "\x1f" not in record:
            continue
        sha, subject, body = record.strip("\n").split("\x1f")
        match = SUBJECT_RE.match(subject)
        found.append(
            {
                "commit": sha,
                "subject": subject,
                "type": match["type"] if match else None,
                "breaking": bool((match and match["breaking"]) or BREAKING_RE.search(body)),
            }
        )
    return found


def bullets(text):
    """Entries of a changelog, each as one line of text."""
    found, current = [], None
    for line in (text or "").splitlines():
        if line.startswith("- "):
            current = [line[2:].strip()]
            found.append(current)
        elif current is not None and line.startswith("  ") and line.strip():
            current.append(line.strip())
        else:
            current = None
    return [" ".join(lines) for lines in found]


def new_entries(repo, previous, branch):
    before = bullets(forge.git(repo, "show", f"{previous}:{changelog.NAME}")) if previous else []
    found = []
    for text in bullets(forge.git(repo, "show", f"{branch}:{changelog.NAME}")):
        if text in before:
            before.remove(text)
            continue
        match = SUBJECT_RE.match(text)
        breaking = bool(match and match["breaking"])
        found.append({"text": text, "type": match["type"] if match else None, "breaking": breaking})
    return found


def required_level(changes, previous):
    if any(change["breaking"] for change in changes):
        return "minor" if previous and parts(previous)[0] == 0 else "major"
    return "minor" if any(change["type"] == "feat" for change in changes) else "patch"


def asked_level(previous, version):
    """(level, is it the next version of that level?)"""
    old, new = parts(previous), parts(version)
    level = next(name for name, n in (("major", 0), ("minor", 1), ("patch", 2)) if new[n] != old[n])
    following = {"major": (old[0] + 1, 0, 0), "minor": (old[0], old[1] + 1, 0), "patch": (*old[:2], old[2] + 1)}
    return level, new == following[level]


def in_original(facts, tag):
    """Does a fork's tag come from the repository it was forked from?"""
    if facts["upstream_remote"]:
        return tag in (remote_tags(facts["repo"], "upstream") or set())
    if not facts["parent"]:
        return False
    path = "git/ref/tags/" if facts["platform"] == "github" else "repository/tags/"
    path = f"{forge.project_path(facts['platform'], facts['parent'])}/{path}{tag}"
    return forge.api(facts["platform"], facts["host"], path)[0] == 0


def check(version, repo, platform, data):
    if not VERSION_RE.match(version):
        hint = f"; did you mean v{version}?" if VERSION_RE.match(f"v{version}") else ""
        raise forge.ForgeError("version", f"'{version}' is not vX.Y.Z{hint}")
    facts = forge.info(repo, platform)
    repo, problems, questions = facts["repo"], [], []
    if not facts["cli"]["logged_in"]:
        raise forge.ForgeError("cli", f"log in first: {facts['cli']['name']} auth login --hostname {facts['host']}")
    default = facts["default_branch"]
    if not default:
        raise forge.ForgeError("origin", "cannot tell its default branch")
    source = "dev" if facts["has_dev"] else default

    if forge.git(repo, "fetch", "--quiet", "--tags", "origin") is None:
        problems.append("git fetch failed: origin cannot be read, or one of its tags differs from the local one")
    if forge.git(repo, "status", "--porcelain"):
        problems.append("the working tree has uncommitted changes")
    if facts["current_branch"] != source:
        problems.append(f"the current branch is {facts['current_branch'] or 'detached'}, not {source}")
    both = f"refs/remotes/origin/{source}...refs/heads/{source}"
    counts = forge.git(repo, "rev-list", "--left-right", "--count", both)
    behind, ahead = (int(n) for n in counts.split()) if counts else (None, None)
    if counts is None:
        problems.append(f"{source} does not exist both here and on origin")
    elif behind or ahead:
        problems.append(f"{source} is {ahead} commits ahead of origin and {behind} behind")
    published_branch = f"refs/remotes/origin/{default}"
    if source != default and forge.git(repo, "merge-base", "--is-ancestor", published_branch, source) is None:
        problems.append(f"{default} cannot be fast-forwarded to {source}")

    published = remote_tags(repo, "origin")
    if published is None:
        raise forge.ForgeError("origin", "cannot list its tags")
    tags = published | set((forge.git(repo, "tag", "--list") or "").splitlines())
    bad = sorted(tag for tag in tags if (LIKE_RE.match(tag) and not VERSION_RE.match(tag)) or BARE_RE.match(tag))
    if bad:
        problems.append(f"version tags that are not vX.Y.Z: {', '.join(bad)}")
    listed = releases(facts)
    orphans = sorted(str(name or tag) for tag, name in listed if tag not in published)
    if orphans:
        problems.append(f"releases without a tag on origin: {', '.join(orphans)}")
    if version in tags:
        where = "on origin" if version in published else "here, not on origin"
        problems.append(f"the tag {version} already exists {where}")
    if version in [tag for tag, _ in listed]:
        problems.append(f"the release {version} already exists")

    versions = sorted((tag for tag in tags if VERSION_RE.match(tag) and tag != version), key=parts)
    previous = versions[-1] if versions else None
    if previous and forge.git(repo, "merge-base", "--is-ancestor", previous, source) is None:
        problems.append(f"the previous tag {previous} is not in the history of {source}")

    changes, entries = commits(repo, previous, source), new_entries(repo, previous, source)
    if not changes:
        problems.append("there is no commit to release")
    bump = {"required": required_level(changes + entries, previous), "asked": None}
    if previous and parts(version) <= parts(previous):
        if version not in tags:
            problems.append(f"{version} is not later than {previous}")
    elif previous:
        bump["asked"], following = asked_level(previous, version)
        required, asked = LEVELS.index(bump["required"]), LEVELS.index(bump["asked"])
        if asked < required:
            questions.append(f"the changes need a {bump['required']} version, and {version} is a {bump['asked']} one")
        elif asked > required:
            questions.append(f"{version} is a {bump['asked']} version, and a {bump['required']} one is enough")
        elif not following:
            questions.append(f"{version} skips versions after {previous}")
    if not entries:
        questions.append(f"{changelog.NAME} has no entry since {previous or 'the start'}")

    text = forge.git(repo, "show", f"{source}:{changelog.NAME}")
    language = changelog.inspect(text)["language"] if text else changelog.detect_language(changelog.Path(repo), data)[0]
    return {
        "version": version,
        "ready": not problems,
        "problems": problems,
        "questions": questions,
        "forge": {key: facts[key] for key in ("platform", "host", "project", "fork", "parent")},
        "default_branch": default,
        "source_branch": source,
        "previous": {"tag": previous, "from_original_repository": bool(previous) and in_original(facts, previous)},
        "bump": bump,
        "language": language,
        "commits": changes,
        "changelog": entries,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    command = parser.add_subparsers(dest="command", required=True).add_parser("check")
    command.add_argument("version")
    command.add_argument("--repo", default=".")
    command.add_argument("--platform", choices=sorted(forge.CLI))
    args = parser.parse_args()
    try:
        result = check(args.version, args.repo, args.platform, instance.load())
    except ValueError as error:  # ForgeError and InstanceError carry their own 'ERROR [field] …'
        print(error, file=sys.stderr)
        return EXIT_INVALID
    print(json.dumps(result, ensure_ascii=False))
    for problem in result["problems"]:
        print(f"ERROR [release] {problem}", file=sys.stderr)
    return EXIT_PROBLEMS if result["problems"] else EXIT_ASK if result["questions"] else EXIT_READY


if __name__ == "__main__":
    sys.exit(main())
