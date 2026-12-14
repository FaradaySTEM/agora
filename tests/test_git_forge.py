"""Tests of plugins/git/scripts/forge.py, with fake gh and glab."""

import json
import os

from git_helpers import Sandbox

# Answers `auth status` and `api <path>` from the files of $FAKE_FORGE; anything else fails.
FAKE_CLI = """#!/bin/sh
echo "$(basename "$0") $*" >> "$FAKE_FORGE/log"
[ "$1 $2" = "auth status" ] && { [ ! -e "$FAKE_FORGE/logged-out" ]; exit; }
[ "$1" = api ] || exit 1
name=$(printf '%s' "$4" | tr '/?&=%' '_____')
cat "$FAKE_FORGE/$name" 2>/dev/null
"""


class ForgeCase(Sandbox):
    def setUp(self):
        super().setUp()
        self.forge = os.path.join(self.tmp, "forge")
        os.makedirs(self.forge)
        self.env["FAKE_FORGE"] = self.forge
        for name in ("gh", "glab"):
            os.chmod(self.write(name, FAKE_CLI, self.bin), 0o755)
        self.repo = self.make_repo()
        self.origin = os.path.join(self.tmp, "origin.git")
        self.git("init", "-q", "--bare", "-b", "main", self.origin)
        self.git("remote", "add", "origin", "git@github.com:ada/x.git")
        # Git talks to a local folder through this ssh, while the remote keeps a forge's URL.
        script = f"#!/bin/sh\nfor a in \"$@\"; do last=\"$a\"; done\nexec ${{last%% *}} '{self.origin}'\n"
        path = self.write("git-ssh", script, self.bin)
        os.chmod(path, 0o755)
        self.git("config", "core.sshCommand", path)

    def answer(self, path, data):
        name = path.translate(str.maketrans("/?&=%", "_____"))
        self.write(name, json.dumps(data), self.forge)

    def publish(self, *subjects, changelog=None):
        for subject in subjects:
            if changelog is not None:
                self.write("CHANGELOG.md", changelog)
            self.write("file.txt", subject)
            self.commit_all(subject)
        self.git("push", "-q", "origin", "HEAD")


class FactsTest(ForgeCase):
    def info(self, *args, cwd=None):
        result = self.run_script("forge.py", "info", *args, cwd=cwd or self.repo)
        return result.returncode, json.loads(result.stdout) if result.stdout else None, result.stderr

    def test_facts_of_origin(self):
        self.publish("feat: one")
        self.git("switch", "-q", "-c", "topic")
        code, data, _ = self.info()
        self.assertEqual(code, 0)
        self.assertEqual((data["platform"], data["project"], data["cli"]["logged_in"]), ("github", "ada/x", True))
        self.assertEqual((data["default_branch"], data["current_branch"]), ("main", "topic"))
        self.assertEqual((data["has_dev"], data["fork"]), (False, None))

    def test_fork(self):
        self.publish("feat: one")
        self.answer("repos/ada/x", {"default_branch": "trunk", "parent": {"full_name": "up/x"}})
        data = self.info()[1]
        self.assertEqual((data["fork"], data["parent"], data["default_branch"]), (True, "up/x", "trunk"))
        self.answer("repos/ada/x", {"default_branch": "main"})
        self.assertIs(self.info()[1]["fork"], False)

    def test_gitlab_and_logged_out(self):
        self.publish("feat: one")
        self.git("remote", "set-url", "origin", "git@gitlab.example.org:a/b/x.git")
        self.answer("projects/a%2Fb%2Fx", {"default_branch": "main", "forked_from_project": {"path_with_namespace": "u/x"}})
        data = self.info()[1]
        self.assertEqual((data["cli"]["name"], data["namespace"], data["parent"]), ("glab", "a/b", "u/x"))
        self.write("logged-out", "", self.forge)
        data = self.info()[1]
        self.assertEqual((data["cli"]["logged_in"], data["fork"]), (False, None))

    def test_unknown_host(self):
        self.git("remote", "set-url", "origin", "git@code.example.org:a/x.git")
        code, _, error = self.info()
        self.assertEqual(code, 3)
        self.assertIn("ERROR [platform]", error)
        self.assertEqual(self.info("--platform", "gitlab")[1]["platform"], "gitlab")

    def test_no_origin_and_no_repository(self):
        self.git("remote", "remove", "origin")
        self.assertEqual(self.info()[0], 2)
        self.assertEqual(self.info(cwd=self.home)[0], 2)

    def test_normalise(self):
        for url, host, project in (
            ("git@github.com:o/r.git", "github.com", "o/r"),
            ("https://user:secret@GitLab.example.org:8443/a/b/r.git/", "gitlab.example.org", "a/b/r"),
            ("ssh://git@h.example.org:22/o/r", "h.example.org", "o/r"),
        ):
            data = json.loads(self.run_script("forge.py", "normalise", url).stdout)
            self.assertEqual((data["host"], data["project"]), (host, project), url)
        for url in ("/srv/x.git", "https://user:secret@h.example.org", "git@h.example.org:x"):
            result = self.run_script("forge.py", "normalise", url)
            self.assertEqual(result.returncode, 2, url)
            self.assertNotIn("secret", result.stderr)
