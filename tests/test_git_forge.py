"""Tests of plugins/git/scripts/forge.py and release.py, with fake gh and glab."""

import json
import os

from git_helpers import Sandbox, needs_shell_fakes

# Answers `auth status` and `api <path>` from the files of $FAKE_FORGE; anything else fails.
FAKE_CLI = """#!/bin/sh
echo "$(basename "$0") $*" >> "$FAKE_FORGE/log"
[ "$1 $2" = "auth status" ] && { [ ! -e "$FAKE_FORGE/logged-out" ]; exit; }
[ "$1" = api ] || exit 1
name=$(printf '%s' "$4" | tr '/?&=%' '_____')
cat "$FAKE_FORGE/$name" 2>/dev/null
"""


@needs_shell_fakes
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


CHANGELOG = "# Changelog\n\n**Note:** All dates are in UTC.\n\n## [2026-01-01] - One\n\n"


class ReleaseTest(ForgeCase):
    def setUp(self):
        super().setUp()
        self.answer("repos/ada/x", {"default_branch": "main"})
        self.answer("repos/ada/x/releases?per_page=100", [])

    def check(self, version):
        result = self.run_script("release.py", "check", version, cwd=self.repo)
        return result.returncode, json.loads(result.stdout) if result.stdout else None, result.stderr

    def tag(self, name):
        self.git("tag", "-a", name, "-m", name)
        self.git("push", "-q", "origin", name)

    def test_first_release(self):
        self.publish("feat: one", changelog=CHANGELOG + "- feat: one\n")
        code, data, error = self.check("v0.1.0")
        self.assertEqual((code, data["problems"], error), (0, [], ""))
        self.assertEqual((data["previous"]["tag"], data["language"]), (None, "en"))

    def test_version_format(self):
        self.publish("feat: one")
        for version in ("1.2.0", "v1.2", "v1.2.0-rc1", "v01.2.0"):
            self.assertEqual(self.check(version)[0], 2, version)
        self.assertIn("v1.2.0", self.check("1.2.0")[2])

    def test_version_against_the_changes(self):
        self.publish("feat: one", changelog=CHANGELOG + "- feat: one\n")
        self.tag("v1.2.3")
        self.publish("fix: two", changelog=CHANGELOG + "- fix: two\n- feat: one\n")
        self.assertEqual(self.check("v1.2.4")[0], 0)
        self.assertEqual([entry["text"] for entry in self.check("v1.2.4")[1]["changelog"]], ["fix: two"])
        self.assertEqual(self.check("v1.3.0")[0], 1)  # larger than the changes need
        self.assertEqual(self.check("v1.2.5")[0], 1)  # skips one
        self.assertEqual(self.check("v1.2.2")[0], 3)  # older
        self.publish("feat: three")
        self.assertEqual(self.check("v1.2.4")[1]["bump"], {"required": "minor", "asked": "patch"})
        self.assertEqual(self.check("v1.2.4")[0], 1)
        self.assertEqual(self.check("v1.3.0")[0], 0)
        self.publish("fix!: four")
        self.assertEqual(self.check("v1.3.0")[1]["bump"]["required"], "major")

    def test_breaking_change_before_1_0_and_empty_bodies(self):
        self.publish("feat: one", changelog=CHANGELOG + "- feat: one\n")
        self.tag("v0.1.0")
        self.publish("fix: two\n\nBREAKING CHANGE: no more one", changelog=CHANGELOG + "- fix: two\n- feat: one\n")
        self.publish("docs: three")
        code, data, _ = self.check("v0.2.0")
        self.assertEqual((code, data["bump"]["required"], len(data["commits"])), (0, "minor", 2))

    def test_state_of_the_repository(self):
        self.publish("feat: one", changelog=CHANGELOG + "- feat: one\n")
        self.write("file.txt", "pending")
        self.assertIn("uncommitted", self.check("v0.1.0")[2])
        self.commit_all("fix: two")
        self.assertIn("1 commits ahead", self.check("v0.1.0")[2])
        self.git("push", "-q", "origin", "HEAD")
        self.git("switch", "-q", "-c", "topic")
        self.assertIn("the current branch is topic", self.check("v0.1.0")[2])

    def test_tags_and_releases_in_use(self):
        self.publish("feat: one", changelog=CHANGELOG + "- feat: one\n")
        self.tag("v0.1.0")
        code, _, error = self.check("v0.1.0")
        self.assertEqual(code, 3)
        self.assertIn("v0.1.0 already exists on origin", error)
        self.git("tag", "0.2.0")
        self.git("tag", "v0.3")
        self.assertIn("not vX.Y.Z: 0.2.0, v0.3", self.check("v0.4.0")[2])
        self.answer("repos/ada/x/releases?per_page=100", [{"tag_name": "v9.0.0", "name": "v9.0.0 — Lost"}])
        self.assertIn("releases without a tag on origin: v9.0.0", self.check("v0.4.0")[2])

    def test_dev_branch(self):
        self.publish("feat: one", changelog=CHANGELOG + "- feat: one\n")
        self.git("switch", "-q", "-c", "dev")
        self.publish("feat: two")
        code, data, _ = self.check("v0.1.0")
        self.assertEqual((code, data["source_branch"], data["default_branch"]), (0, "dev", "main"))

    def test_fork_asks_only_about_itself(self):
        self.publish("feat: one", changelog=CHANGELOG + "- feat: one\n")
        self.answer("repos/ada/x", {"default_branch": "main", "parent": {"full_name": "up/x"}})
        self.answer("repos/up/x/git/ref/tags/v1.0.0", {"ref": "refs/tags/v1.0.0"})
        self.tag("v1.0.0")
        self.publish("fix: two")
        data = self.check("v1.0.1")[1]
        self.assertEqual(data["previous"], {"tag": "v1.0.0", "from_original_repository": True})
        with open(os.path.join(self.forge, "log"), encoding="utf-8") as handle:
            self.assertNotIn("repos/up/x/releases", handle.read())

    def test_unreadable_releases_stop_it(self):
        self.publish("feat: one")
        os.unlink(os.path.join(self.forge, "repos_ada_x_releases_per_page_100"))
        code, _, error = self.check("v0.1.0")
        self.assertEqual(code, 2)
        self.assertIn("ERROR [releases]", error)
