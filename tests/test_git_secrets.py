"""Tests of plugins/git/scripts/secret_scan.py."""

import json
import os
import random
import shutil
import string
import unittest

from git_helpers import Sandbox, needs_shell_fakes

# Built at run time, so this file never holds anything that looks like a secret.
TOKEN = "ghp_" + "".join(random.Random(7).choices(string.ascii_letters + string.digits, k=36))

FAKE = """#!/bin/sh
echo "$@" >> "$FAKE_LOG"
while [ $# -gt 0 ]; do [ "$1" = --report-path ] && report="$2"; shift; done
[ -z "$FAKE_REPORT" ] || printf '%s' "$FAKE_REPORT" > "$report"
[ -z "$FAKE_ERROR" ] || echo "$FAKE_ERROR" >&2
exit "${FAKE_EXIT:-0}"
"""


class ScanCase(Sandbox):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo()
        self.git("remote", "add", "origin", "git@example.org:ada/x.git")

    def scan(self, *args, **env):
        result = self.run_script("secret_scan.py", *args, cwd=self.repo, **env)
        self.assertNotIn(TOKEN, result.stdout + result.stderr)
        return result.returncode, json.loads(result.stdout) if result.stdout else None, result.stderr


@needs_shell_fakes
class FakeScannerTest(ScanCase):
    """What the script does with each answer, without Gitleaks installed."""

    def setUp(self):
        super().setUp()
        self.log = os.path.join(self.tmp, "gitleaks.log")
        self.env["FAKE_LOG"] = self.log
        path = self.write("gitleaks", FAKE, self.bin)
        os.chmod(path, 0o755)

    def test_clean_and_found(self):
        self.assertEqual(self.scan("staged", FAKE_REPORT="[]")[0], 0)
        item = {"RuleID": "r", "File": "a", "StartLine": 3, "Commit": "", "Fingerprint": "a:r:3", "Secret": TOKEN}
        code, data, error = self.scan("staged", FAKE_REPORT=json.dumps([item]), FAKE_EXIT="99")
        self.assertEqual(code, 1)
        self.assertEqual(
            data["findings"], [{"rule": "r", "file": "a", "line": 3, "commit": None, "fingerprint": "a:r:3"}]
        )
        self.assertIn("ERROR [secret] a:3 (r)", error)

    def test_failures_never_pass_as_clean(self):
        for env in (
            {"FAKE_EXIT": "1", "FAKE_ERROR": "unknown flag"},
            {"FAKE_REPORT": "[]", "FAKE_ERROR": "partial scan"},
            {"FAKE_REPORT": "[]", "FAKE_EXIT": "99"},
            {"FAKE_REPORT": "{"},
            {},
        ):
            code, data, error = self.scan("staged", **env)
            self.assertEqual((code, data["scanned"]), (3, False), env)
            self.assertIn("ERROR [scanner]", error)

    def test_range_and_remote(self):
        self.assertEqual(self.scan("push")[0], 2)  # no commit yet
        self.write("a.txt", "x\n")
        self.commit_all()
        self.assertEqual(self.scan("push", "--remote", "nowhere")[0], 2)
        code, data, _ = self.scan("push", FAKE_REPORT="[]")
        self.assertEqual((code, data["remote"], data["commits"]), (0, "origin", 1))
        self.assertIn("--log-opts=HEAD --not --remotes=origin", self.read(self.log))
        self.git("remote", "add", "fork", "git@example.org:bob/x.git")
        self.git("config", "remote.pushDefault", "fork")
        self.assertEqual(self.scan("push", FAKE_REPORT="[]")[1]["remote"], "fork")
        self.git("update-ref", "refs/remotes/fork/main", "HEAD")
        self.assertEqual(self.scan("push", FAKE_EXIT="1")[0], 0)  # nothing to publish, nothing to scan

    def test_not_a_repository(self):
        self.assertEqual(self.scan("staged", "--repo", self.home)[0], 2)


class MissingScannerTest(ScanCase):
    @unittest.skipIf(os.name == "nt", "a PATH with only git needs git.exe and its DLLs on Windows")
    def test_gitleaks_is_not_installed(self):
        os.symlink(shutil.which("git"), os.path.join(self.bin, "git"))
        code, data, error = self.scan("staged", PATH=self.bin)
        self.assertEqual((code, data["scanned"]), (3, False))
        self.assertIn("not installed", error)


@unittest.skipUnless(shutil.which("gitleaks"), "gitleaks is not installed")
class RealScannerTest(ScanCase):
    def test_staged_secret_and_approved_exception(self):
        self.write("a.txt", f"token = '{TOKEN}'\n")
        self.git("add", "a.txt")
        code, data, _ = self.scan("staged")
        self.assertEqual((code, data["findings"][0]["file"], data["findings"][0]["line"]), (1, "a.txt", 1))
        rule = data["findings"][0]["rule"]
        self.write(".gitleaksignore", f"a.txt:{rule}:1\n")
        self.assertEqual(self.scan("staged")[0], 0)
        self.commit_all()
        self.assertEqual(self.scan("push")[0], 0)

    def test_secret_removed_by_a_later_commit(self):
        self.write("a.txt", f"token = '{TOKEN}'\n")
        self.commit_all("feat: one")
        first = self.git("rev-parse", "HEAD").strip()
        self.write("a.txt", "token = read()\n")
        self.commit_all("fix: two")
        code, data, _ = self.scan("push")
        self.assertEqual((code, data["commits"], data["findings"][0]["commit"]), (1, 2, first))
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.assertEqual(self.scan("push")[0], 0)


if __name__ == "__main__":
    unittest.main()
