"""Tests of plugins/git/scripts/license.py."""

import datetime
import json
import os

from git_helpers import ROOT, Sandbox

YEAR = datetime.date.today().year
HOLDER = "Rodrigo Ernesto Álvarez Aguilera"
START, END = "<!-- licence:start -->", "<!-- licence:end -->"


class LicenceTest(Sandbox):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo()
        self.git("remote", "add", "origin", "git@github.com:incognia/x.git")
        for name in ("main", "main.pub"):
            self.write(f".ssh/{name}", "type=ED25519\naccount=ada\n", self.home)
        self.save_profile()

    def save_profile(self, **changes):
        person = {"name": "Ada Lovelace", "email": "ada@example.org", "language": "en"}
        person["forges"] = {"github.com": {"user": "ada", "key": "main"}}
        self.write(".config/agora/git-profile.json", json.dumps({**person, **changes}), self.home)

    def call(self, command, *args, **env):
        result = self.run_script("license.py", command, *args, cwd=self.repo, **env)
        return result.returncode, json.loads(result.stdout) if result.stdout else None, result.stderr

    def template(self, name):
        path = os.path.join(ROOT, "plugins", "git", "references", "licences", f"{name}.txt")
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def test_new_repository_asks_which_licence(self):
        self.write("README.md", "# x\n")
        code, plan, _ = self.call("plan")
        self.assertEqual((code, plan["licence"]["state"], plan["needs"]), (0, "missing", ["choice"]))
        self.assertEqual(plan["licence"]["options"][0], "GPL-3.0-or-later")
        self.assertEqual(self.call("apply")[0], 4)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "LICENSE")))
        self.assertEqual(self.read("README.md"), "# x\n")

    def test_mit_and_footer_in_every_readme(self):
        for name in ("README.md", "README.es-MX.md", "README.draft.txt", "docs/README.md"):
            self.write(name, "# x\n\nText.\n")
        code, data, error = self.call("apply", "--licence", "MIT")
        self.assertEqual((code, data["written"]), (0, ["LICENSE", "README.es-MX.md", "README.md"]), error)
        self.assertIn(f"Copyright (c) {YEAR}, {HOLDER}\n", self.read("LICENSE"))
        readme = self.read("README.md")
        self.assertTrue(readme.startswith(f"# x\n\nText.\n\n{START}\n"), readme)
        self.assertTrue(readme.endswith(f"\n{END}\n"), readme)
        self.assertIn("elaborado por Ada Lovelace (@ada) y se distribuye bajo la licencia MIT", readme)
        self.assertEqual(self.read("docs/README.md"), "# x\n\nText.\n")
        self.assertEqual(self.call("apply")[1]["written"], [])

    def test_keeps_the_licence_in_place(self):
        self.write("LICENSE", self.template("GPL-3.0-or-later"))
        self.write("README.md", f"# x\n\n{START}\nold\n{END}\n\nAfter.\n")
        code, data, _ = self.call("apply", "--language", "en")
        self.assertEqual((code, data["licence"], data["written"]), (0, "GPL-3.0-or-later", ["README.md"]))
        readme = self.read("README.md")
        self.assertIn("distributed under the GPLv3 licence", readme)
        self.assertTrue(readme.endswith(f"{END}\n\nAfter.\n"), readme)

    def test_last_years_licence_needs_approval(self):
        old = self.template("MIT").replace("{YEAR}", str(YEAR - 1)).replace("{HOLDER}", HOLDER)
        self.write("LICENSE", old)
        plan = self.call("plan")[1]
        self.assertEqual((plan["licence"]["state"], plan["needs"]), ("differs", ["licence"]))
        self.assertIn(f"-Copyright (c) {YEAR - 1}", plan["licence"]["diff"])
        self.assertEqual(self.call("apply")[0], 4)
        self.assertEqual(self.read("LICENSE"), old)
        self.assertEqual(self.call("apply", "--approve-licence")[0], 0)
        self.assertIn(str(YEAR), self.read("LICENSE"))

    def test_another_licence(self):
        self.write("LICENSE", "Apache License\nVersion 2.0\n")
        self.assertEqual(self.call("plan")[1]["needs"], ["choice", "licence"])
        self.assertEqual(self.call("apply", "--licence", "MIT")[0], 4)
        self.assertEqual(self.call("apply", "--licence", "Apache-2.0")[0], 2)
        self.assertEqual(self.call("apply", "--licence", "MIT", "--approve-licence")[0], 0)

    def test_unmarked_footer_moves_only_after_approval(self):
        text = (
            "# x\n\nThe icons are distributed under the MIT licence.\n\n```text\nCopyright (c) 2020, Example\n```\n\n"
            "---\n\n*This project was created by Ada and is distributed under the MIT licence.*\n\n"
            "*Copyright © 2024, Ada.*\n"
        )
        self.write("README.md", text)
        code, data, _ = self.call("apply", "--licence", "MIT")
        self.assertEqual((code, data["missing"], self.read("README.md")), (4, ["footer:README.md"], text))
        lines = [line["line"] for line in self.call("plan")[1]["readmes"][0]["lines"]]
        self.assertEqual(lines, [9, 11, 13])
        self.assertEqual(self.call("apply", "--licence", "MIT", "--approve-footer", "README.md")[0], 0)
        readme = self.read("README.md")
        self.assertIn("The icons are distributed under the MIT licence.", readme)
        self.assertIn("Copyright (c) 2020, Example\n```\n\n<!-- licence:start -->", readme)
        self.assertNotIn("2024", readme)
        self.assertNotIn("\n\n\n", readme)

    def test_windows_line_endings_are_kept(self):
        self.write("README.md", "# x\r\n\r\nText.\r\n")
        self.assertEqual(self.call("apply", "--licence", "MIT")[0], 0)
        readme = self.read("README.md")
        self.assertEqual(readme.count("\n"), readme.count("\r\n"))

    def test_broken_markers(self):
        self.write("README.md", f"# x\n\n{START}\n")
        code, _, error = self.call("apply", "--licence", "MIT")
        self.assertEqual(code, 2)
        self.assertIn("ERROR [footer]", error)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "LICENSE")))

    def test_somebody_elses_repository(self):
        for url in ("git@github.com:other/x.git", "git@gitlab.com:incognia/x.git", "git@github.com:incognia-x/x.git"):
            self.git("remote", "set-url", "origin", url)
            self.assertEqual(self.call("apply", "--licence", "MIT")[1]["missing"], ["owner"], url)
        self.assertEqual(self.call("apply", "--licence", "MIT", "--confirm-owner")[0], 0)

    def test_corporate_instance(self):
        path = self.instance(
            project_mode="corporate", org="Example Ltd", licences=["MIT"], licence_holder="Example Ltd",
            email_domains=["example.org"], company_fields=["job_title"], licence_footer_language="en",
        )
        self.save_profile(job_title="Engineer")
        self.write("README.md", "# x\n")
        code, _, error = self.call("apply", AGORA_GIT_INSTANCE=path)
        self.assertEqual(code, 0, error)
        self.assertIn("created by Ada Lovelace, Engineer, for Example Ltd and", self.read("README.md"))

    def test_without_a_profile(self):
        os.unlink(os.path.join(self.home, ".config", "agora", "git-profile.json"))
        self.assertEqual(self.call("plan")[0], 1)
