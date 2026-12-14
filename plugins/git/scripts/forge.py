#!/usr/bin/env python3
"""Facts about a repository's forge, taken from its own `origin`, never from a CLI's default.

Subcommands:
    info [--repo DIR] [--platform github|gitlab]
                        platform, CLI and its login, project, default and current branch, the
                        `dev` branch and whether the project is a fork
    normalise URL       host, project and namespace of an SSH or HTTPS remote URL

`gh` picks the original repository by default when it runs inside a fork: every command must
carry the `project` this script prints, with `--repo`. A host that is an alias of ~/.ssh/config
is resolved to its real name. Prints one JSON object; only reads, and only asks the forge of
`origin`.

Exit codes: 0 = ok, 2 = invalid argument, repository or remote, 3 = unknown host: ask which
forge it is and pass --platform, 10 = unsupported Python.
"""

import python_check

python_check.require()

import plugin_version  # noqa: E402

if __name__ == "__main__":
    plugin_version.warn()

import argparse  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import urllib.parse  # noqa: E402

EXIT_OK, EXIT_INVALID, EXIT_UNKNOWN = 0, 2, 3

URL_RE = re.compile(r"^(?:ssh|https?)://(?:[^@/]+@)?(?P<host>[^:/]+)(?::\d+)?/(?P<path>.+)$")
SCP_RE = re.compile(r"^(?:[^@/:]+@)?(?P<host>[^:/]+):(?!//)(?P<path>.+)$")
CLI = {"github": "gh", "gitlab": "glab"}


class ForgeError(ValueError):
    """An error whose text is 'ERROR [field] reason'."""

    def __init__(self, field, reason, code=EXIT_INVALID):
        super().__init__(f"ERROR [{field}] {reason}")
        self.code = code


def run(*command, timeout=30):
    """(exit code, output) of a command that never prompts; the code is None when it cannot run."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GH_PROMPT_DISABLED": "1", "NO_PROMPT": "1"}
    try:
        result = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None, ""
    return result.returncode, result.stdout.strip("\r\n")  # a bare strip() would take separators too


def git(repo, *args):
    """Output of a Git command, or None when it fails."""
    code, output = run("git", "--no-pager", "-C", repo, *args)
    return output if code == 0 else None


def real_host(host):
    """The name behind an alias of ~/.ssh/config; real forges always have a dot."""
    if "." in host:
        return host
    _, output = run("ssh", "-G", host)
    match = re.search(r"^hostname (\S+)$", output, re.M)
    return match[1] if match else host


def normalise(url):
    """{'host', 'project', 'namespace'} of a remote URL."""
    match = URL_RE.match(url) or (None if "://" in url else SCP_RE.match(url))
    path = re.sub(r"\.git$", "", match["path"].strip("/")) if match else ""
    if not re.fullmatch(r"[\w.~-]+(?:/[\w.~-]+)+", path):
        raise ForgeError("url", "not the URL of a repository on a forge (host and owner/project)")
    return {"host": real_host(match["host"]).lower(), "project": path, "namespace": path.rsplit("/", 1)[0]}


def platform_of(host):
    """github, gitlab or None: self-hosted ones count only when their name says it."""
    labels = host.split(".")
    if host == "github.com" or labels[0] == "github":
        return "github"
    return "gitlab" if host == "gitlab.com" or labels[0] == "gitlab" else None


def api(platform, host, path, paginate=False):
    """(exit code, data) of a read-only request through the forge's own CLI."""
    command = [CLI[platform], "api", "--hostname", host, path] + (["--paginate"] if paginate else [])
    code, output = run(*command)
    try:
        return code, json.loads(output) if code == 0 else None
    except ValueError:
        return 1, None


def project_path(platform, project):
    return f"repos/{project}" if platform == "github" else f"projects/{urllib.parse.quote(project, safe='')}"


def remote_facts(repo, remote="origin"):
    url = git(repo, "remote", "get-url", remote)
    if not url:
        raise ForgeError("origin", f"the repository has no {remote} remote")
    return normalise(url)


def default_branch(repo):
    """The default branch `origin` declares, asked to the remote because the local copy can be old."""
    output = git(repo, "ls-remote", "--symref", "origin", "HEAD") or ""
    match = re.search(r"^ref: refs/heads/(\S+)\s+HEAD$", output, re.M)
    if match:
        return match[1]
    local = git(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    return local.split("/", 1)[1] if local else None


def info(repo, platform=None):
    root = git(repo, "rev-parse", "--show-toplevel")
    if not root:
        raise ForgeError("repo", f"{repo} is not a Git repository")
    facts = remote_facts(root)
    platform = platform or platform_of(facts["host"])
    if not platform:
        raise ForgeError("platform", f"unknown forge {facts['host']}: say whether it is github or gitlab", EXIT_UNKNOWN)
    cli = CLI[platform]
    installed = bool(shutil.which(cli))
    logged_in = installed and run(cli, "auth", "status", "--hostname", facts["host"])[0] == 0
    data = (api(platform, facts["host"], project_path(platform, facts["project"]))[1] if logged_in else None) or {}
    parent = data.get("parent") or data.get("forked_from_project") or {}
    upstream = None
    if git(root, "remote", "get-url", "upstream"):
        upstream = remote_facts(root, "upstream")["project"]
    return {
        "repo": root,
        "platform": platform,
        "cli": {"name": cli, "installed": installed, "logged_in": logged_in},
        **facts,
        "default_branch": data.get("default_branch") or default_branch(root),
        "current_branch": git(root, "symbolic-ref", "--quiet", "--short", "HEAD"),
        "has_dev": bool(git(root, "ls-remote", "--heads", "origin", "refs/heads/dev"))
        or git(root, "show-ref", "--verify", "refs/heads/dev") is not None,
        # Without a login the forge cannot be asked: only an `upstream` remote can tell.
        "fork": True if parent or upstream else False if data else None,
        "parent": parent.get("full_name") or parent.get("path_with_namespace") or upstream,
        "upstream_remote": upstream,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("info")
    command.add_argument("--repo", default=".")
    command.add_argument("--platform", choices=sorted(CLI))
    commands.add_parser("normalise").add_argument("url")
    args = parser.parse_args()
    try:
        result = info(args.repo, args.platform) if args.command == "info" else normalise(args.url)
    except ForgeError as error:
        print(error, file=sys.stderr)
        return error.code
    print(json.dumps(result, ensure_ascii=False))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
