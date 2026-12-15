"""Shared set-up for the tests of plugins/git: throwaway home, repositories and a fake ssh."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "plugins", "git", "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

# Answers like a forge: the account is the text after "account=" in the private key file.
FAKE_SSH = """#!/bin/sh
key=""; host=""
while [ $# -gt 0 ]; do
  case "$1" in
    -i) key="$2"; shift ;;
    -F|-p|-o) echo "$1 $2" >> "$FAKE_SSH_LOG"; shift ;;
    -T) ;;
    *@*) host="$1" ;;
  esac
  shift
done
echo "host $host" >> "$FAKE_SSH_LOG"
account=$(sed -n 's/^account=//p' "$key")
[ -n "$account" ] || { echo "git@host: Permission denied (publickey)." >&2; exit 255; }
case "$host" in
  *gitlab*) echo "Welcome to GitLab, @$account!" ;;
  *gitea*) echo "Hi there, $account! You've successfully authenticated with the key named x" ;;
  *unknown*) echo "Host key verification failed." >&2; exit 255 ;;
  *) echo "Hi $account! You've successfully authenticated, but GitHub does not provide shell access." >&2; exit 1 ;;
esac
"""

# Real ssh-keygen except for reading the test keys, which are plain text.
FAKE_KEYGEN = """#!/bin/sh
case "$1" in
  -l) type=$(sed -n 's/^type=//p' "${3%.pub}"); echo "256 SHA256:x comment (${type:-ED25519})" ;;
  -y) grep -q '^passphrase' "$5" && exit 255; exit 0 ;;
  *) exec "$REAL_KEYGEN" "$@" ;;
esac
"""


# The bash on PATH: on Windows, a bare "bash" finds WSL's launcher in System32 before Git Bash.
BASH = shutil.which("bash") or "bash"

# The fake ssh, ssh-keygen, gh and gitleaks are shell scripts, which Windows does not execute.
needs_shell_fakes = unittest.skipIf(os.name == "nt", "the fake tools are shell scripts, which Windows does not run")


def posix_path(path):
    """A path that a shell line keeps as it is."""
    return path.replace(os.sep, "/")


class Sandbox(unittest.TestCase):
    """A temporary home, so no test reads or writes the user's own files."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="agora-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(os.path.join(self.home, ".ssh"))
        os.makedirs(self.bin)
        for name, text in (("ssh", FAKE_SSH), ("ssh-keygen", FAKE_KEYGEN)):
            path = os.path.join(self.bin, name)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
            os.chmod(path, 0o755)
        private = ("AGORA_", "GIT_", "CLAUDE")
        self.env = {k: v for k, v in os.environ.items() if k == "AGORA_ALLOW_PYTHON" or not k.startswith(private)}
        # Windows reads the home from USERPROFILE, not HOME: set both, or keygen writes to the real ~/.ssh.
        self.env.update(
            HOME=self.home,
            USERPROFILE=self.home,
            PATH=self.bin + os.pathsep + os.environ["PATH"],
            REAL_KEYGEN=shutil.which("ssh-keygen") or "ssh-keygen",
            FAKE_SSH_LOG=os.path.join(self.tmp, "ssh.log"),
            GIT_CONFIG_GLOBAL=os.path.join(self.home, ".gitconfig"),
            GIT_CONFIG_NOSYSTEM="1",
            PYTHONDONTWRITEBYTECODE="1",
        )

    def run_script(self, name, *args, cwd=None, stdin=None, **env):
        command = [BASH] if name.endswith(".sh") else [sys.executable]
        return subprocess.run(
            [*command, os.path.join(SCRIPTS, name), *args],
            cwd=cwd or self.tmp,
            input=stdin,
            stdin=subprocess.DEVNULL if stdin is None else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**self.env, **env},
        )

    def git(self, *args, cwd=None):
        result = subprocess.run(
            ["git", *args], cwd=cwd or self.repo, capture_output=True, text=True, encoding="utf-8", env=self.env
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def make_repo(self, name="repo"):
        path = os.path.join(self.tmp, name)
        os.makedirs(path)
        self.git("init", "-q", "-b", "main", cwd=path)
        self.git("config", "user.name", "Ada Lovelace", cwd=path)
        self.git("config", "user.email", "ada@example.org", cwd=path)
        return path

    def write(self, path, text, repo=None):
        full = os.path.join(repo or self.repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        return full

    def read(self, path, repo=None):
        with open(os.path.join(repo or self.repo, path), encoding="utf-8", newline="") as handle:
            return handle.read()

    def commit_all(self, message="chore: start", repo=None):
        self.git("add", "-A", cwd=repo)
        self.git("commit", "-q", "-m", message, cwd=repo)

    def instance(self, **changes):
        """Path of an instance.json that differs from the shipped one."""
        with open(os.path.join(SCRIPTS, "instance.json"), encoding="utf-8") as handle:
            data = {**json.load(handle), **changes}
        path = os.path.join(self.tmp, "instance.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        return path
