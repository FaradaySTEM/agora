#!/usr/bin/env python3
"""Look for secrets in what is about to be committed or pushed, with Gitleaks.

Subcommands:
    staged [--repo DIR]                 scan the staged changes
    push [--repo DIR] [--remote NAME]   scan the commits of HEAD that the remote does not have
                                        (default: the one `git push` uses)

It runs the installed `gitleaks` the way the CI job does: default rules, or the repository's own
.gitleaks.toml, and the exceptions of its .gitleaksignore. A secret that a later commit removes
is still found, because the push would publish it. Prints one JSON object with the rule, file,
line, commit and fingerprint of each finding, never the value.

Limits: what the remote already has is not scanned again, and neither is the conflict
resolution of a merge commit. Nothing is installed or downloaded.

Exit codes: 0 = no secrets, 1 = secrets found, 2 = invalid argument or repository,
3 = not scanned (Gitleaks is missing, too old or failed), 10 = unsupported Python.
"""

import python_check

python_check.require()

import plugin_version  # noqa: E402

plugin_version.warn()

import argparse  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402

EXIT_OK, EXIT_FOUND, EXIT_INVALID, EXIT_NOT_SCANNED = 0, 1, 2, 3

LEAKS = 99  # what Gitleaks returns for findings here, apart from its own errors (1)
TIMEOUT = 300
INSTALL = "install it from https://github.com/gitleaks/gitleaks (on macOS: brew install gitleaks)"


class NotScanned(Exception):
    pass


def git(repo, *args):
    """Output of a Git command without its last line break, or None when it fails."""
    result = subprocess.run(
        ["git", "--no-pager", "-C", repo, *args], capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    return result.stdout.rstrip("\n") if result.returncode == 0 else None


def default_remote(repo):
    """The remote that `git push` without arguments uses."""
    branch = git(repo, "symbolic-ref", "--quiet", "--short", "HEAD") or ""
    for key in (f"branch.{branch}.pushRemote", "remote.pushDefault", f"branch.{branch}.remote"):
        if name := git(repo, "config", "--get", key):
            return name
    return "origin"


def gitleaks(repo, *options):
    """Findings of one Gitleaks run over the repository."""
    binary = shutil.which("gitleaks")
    if not binary:
        raise NotScanned(f"gitleaks is not installed; {INSTALL}")
    with tempfile.TemporaryDirectory(prefix="agora-scan-") as folder:
        report = os.path.join(folder, "report.json")
        command = [binary, "git", "--redact", "--no-banner", "--no-color", "--log-level", "error"]
        command += ["--exit-code", str(LEAKS), "--report-format", "json", "--report-path", report, *options, "."]
        try:
            # From the root, where Gitleaks looks for the repository's configuration and exceptions.
            result = subprocess.run(
                command, cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise NotScanned(f"gitleaks did not finish: {error}") from None
        # With --log-level error, anything on standard error means an incomplete scan.
        if result.returncode not in (0, LEAKS) or (result.returncode == 0 and result.stderr.strip()):
            text = re.sub(r"\x1b\[[0-9;]*m", "", result.stderr).strip()
            reason = (text.splitlines() or [f"exit code {result.returncode}"])[-1]
            raise NotScanned(f"gitleaks failed, or is older than 8.19: {reason}")
        try:
            with open(report, encoding="utf-8") as handle:
                found = json.load(handle) or []
        except (OSError, ValueError) as error:
            raise NotScanned(f"gitleaks left no readable report: {error}") from None
    if result.returncode == LEAKS and not found:
        raise NotScanned("gitleaks reported secrets without listing them")
    return [
        {
            "rule": item.get("RuleID"),
            "file": item.get("File"),
            "line": item.get("StartLine"),
            "commit": item.get("Commit") or None,
            "fingerprint": item.get("Fingerprint"),
        }
        for item in found
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="scope", required=True)
    for name in ("staged", "push"):
        command = commands.add_parser(name)
        command.add_argument("--repo", default=".")
        if name == "push":
            command.add_argument("--remote")
    args = parser.parse_args()

    repo = git(args.repo, "rev-parse", "--show-toplevel")
    if not repo:
        print(f"ERROR [repo] {args.repo} is not a Git repository", file=sys.stderr)
        return EXIT_INVALID
    result = {"scope": args.scope, "repo": repo, "scanned": True, "findings": []}
    if args.scope == "staged":
        options = ["--staged"]
    else:
        remote = args.remote or default_remote(repo)
        if remote not in (git(repo, "remote") or "").splitlines():
            print(f"ERROR [remote] the repository has no remote called '{remote}'", file=sys.stderr)
            return EXIT_INVALID
        commits = git(repo, "rev-list", "--count", "HEAD", "--not", f"--remotes={remote}")
        if commits is None:
            print("ERROR [repo] there is no commit to push", file=sys.stderr)
            return EXIT_INVALID
        result.update(remote=remote, commits=int(commits))
        options = [f"--log-opts=HEAD --not --remotes={remote}"] if result["commits"] else None
    try:
        result["findings"] = gitleaks(repo, *options) if options else []
    except NotScanned as error:
        result["scanned"] = False
        print(json.dumps(result, ensure_ascii=False))
        print(f"ERROR [scanner] {error}", file=sys.stderr)
        return EXIT_NOT_SCANNED
    print(json.dumps(result, ensure_ascii=False))
    if result["findings"]:
        places = ", ".join(f"{item['file']}:{item['line']} ({item['rule']})" for item in result["findings"])
        print(f"ERROR [secret] {places}", file=sys.stderr)
        return EXIT_FOUND
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
