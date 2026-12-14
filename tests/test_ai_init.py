"""Tests of plugins/ai/scripts/agents_md.py: one per row of its decision table."""

import filecmp
import glob
import json
import os
import subprocess
import sys

from git_helpers import ROOT, Sandbox

SCRIPT = os.path.join(ROOT, "plugins", "ai", "scripts", "agents_md.py")
IMPORT = "@AGENTS.md\n"


class AgentsTest(Sandbox):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo()

    def call(self, command, *args, cwd=None):
        result = subprocess.run(
            [sys.executable, SCRIPT, command, *args],
            cwd=cwd or self.repo, capture_output=True, text=True, encoding="utf-8", env=self.env,
        )
        return result.returncode, json.loads(result.stdout) if result.stdout else None, result.stderr

    def status(self):
        return self.git("status", "--porcelain").splitlines()

    def assertUntouched(self, state, code, *args):
        before = self.status()
        result, data, error = self.call("apply", *args)
        self.assertEqual((result, data["state"], data["changed"]), (code, state, []), error)
        self.assertEqual(self.status(), before)

    def test_agents_only(self):
        self.write("AGENTS.md", "# Rules\n")
        self.commit_all()
        self.assertEqual(self.call("plan")[1]["state"], "import")
        self.assertEqual(self.status(), [])
        self.assertEqual(self.call("apply")[0], 0)
        self.assertEqual(self.read("CLAUDE.md"), IMPORT)
        self.assertUntouched("configured", 0)

    def test_tracked_link(self):
        self.write("AGENTS.md", "# Rules\n")
        os.symlink("AGENTS.md", os.path.join(self.repo, "CLAUDE.md"))
        self.commit_all()
        self.assertEqual(self.call("apply")[0], 0)
        self.assertFalse(os.path.islink(os.path.join(self.repo, "CLAUDE.md")))
        self.assertEqual(self.read("CLAUDE.md"), IMPORT)
        self.assertEqual(self.read("AGENTS.md"), "# Rules\n")
        self.assertEqual(self.status(), ["T  CLAUDE.md"])

    def test_link_checked_out_on_windows(self):
        self.write("AGENTS.md", "# Rules\n")
        os.symlink("AGENTS.md", os.path.join(self.repo, "CLAUDE.md"))
        self.commit_all()
        self.git("config", "core.symlinks", "false")
        os.unlink(os.path.join(self.repo, "CLAUDE.md"))
        self.git("checkout", "--", "CLAUDE.md")
        self.assertEqual(self.read("CLAUDE.md"), "AGENTS.md")  # a text file, as on Windows
        self.assertEqual(self.call("plan")[1]["why"], "link")
        self.assertEqual(self.call("apply")[0], 0)
        self.assertEqual(self.read("CLAUDE.md"), IMPORT)
        self.assertEqual(self.status(), ["T  CLAUDE.md"])
        self.assertTrue(self.git("ls-files", "-s", "CLAUDE.md").startswith("100644"))

    def test_untracked_file_with_a_bare_path(self):
        self.write("AGENTS.md", "# Rules\n")
        self.write("CLAUDE.md", "./AGENTS.md\r\n")
        self.assertEqual(self.call("apply")[1]["why"], "link")
        self.assertEqual(self.read("CLAUDE.md"), IMPORT)

    def test_own_content_needs_a_choice(self):
        self.write("AGENTS.md", "# Rules\r\n")
        self.write("CLAUDE.md", "﻿# Mine\r\n\r\nUse plan mode.\r\n")
        self.commit_all()
        data = self.call("plan")[1]
        self.assertEqual(data["claude_only"], [{"line": 3, "text": "Use plan mode."}])
        self.assertUntouched("own-content", 4)

    def test_own_content_as_notes(self):
        self.write("AGENTS.md", "# Rules\n")
        self.write("CLAUDE.md", "﻿# Mine\r\n\r\nText.\r\n")
        self.assertEqual(self.call("apply", "--choice", "notes")[0], 0)
        self.assertEqual(self.read("CLAUDE.md"), IMPORT + "\n# Mine\n\nText.\n")
        self.assertEqual(self.read("AGENTS.md"), "# Rules\n")
        self.assertUntouched("configured", 0)

    def test_own_content_moved(self):
        self.write("AGENTS.md", "# Rules\r\n")
        self.write("CLAUDE.md", "# Mine\n\nText.\n")
        self.assertEqual(self.call("apply", "--choice", "move")[1]["changed"], ["AGENTS.md", "CLAUDE.md"])
        self.assertEqual(self.read("CLAUDE.md"), IMPORT)
        self.assertEqual(self.read("AGENTS.md"), "# Rules\r\n\r\n# Mine\r\n\r\nText.\r\n")

    def test_repeated_or_empty_claude_is_not_a_choice(self):
        self.write("AGENTS.md", "# Rules\n")
        for text in ("", "\n", "# Rules\r\n"):
            self.write("CLAUDE.md", text)
            self.assertEqual(self.call("apply")[0], 0)
            self.assertEqual(self.read("CLAUDE.md"), IMPORT)

    def test_migration_keeps_the_history(self):
        self.write("CLAUDE.md", "# Rules\n\nRun the tests.\nUse subagents.\n")
        self.commit_all()
        code, data, _ = self.call("apply")
        self.assertEqual((code, data["state"], [i["line"] for i in data["claude_only"]]), (0, "migrate", [4]))
        self.assertEqual(self.status(), ["R  CLAUDE.md -> AGENTS.md", "?? CLAUDE.md"])
        self.assertEqual(self.read("CLAUDE.md"), IMPORT)

    def test_migration_of_untracked_and_of_a_reversed_link(self):
        self.write("CLAUDE.md", "# Rules\n")
        self.assertEqual(self.call("apply")[0], 0)
        self.assertEqual(self.read("AGENTS.md"), "# Rules\n")
        os.unlink(os.path.join(self.repo, "AGENTS.md"))
        self.write("CLAUDE.md", "# Rules\n")
        os.symlink("CLAUDE.md", os.path.join(self.repo, "AGENTS.md"))
        self.commit_all()
        self.assertEqual(self.call("apply")[1]["state"], "migrate")
        self.assertFalse(os.path.islink(os.path.join(self.repo, "AGENTS.md")))
        self.assertEqual((self.read("AGENTS.md"), self.read("CLAUDE.md")), ("# Rules\n", IMPORT))

    def test_nothing_to_import(self):
        self.assertUntouched("nothing", 3)
        os.symlink("AGENTS.md", os.path.join(self.repo, "CLAUDE.md"))
        self.assertUntouched("nothing", 3)
        self.assertEqual(self.call("apply", "--create")[0], 0)
        self.assertEqual(self.read("CLAUDE.md"), IMPORT)
        self.assertTrue(self.read("AGENTS.md").startswith("# AGENTS.md\n"))

    def test_import_of_a_missing_file(self):
        self.write("CLAUDE.md", IMPORT + "\nNotes.\n")
        self.assertUntouched("nothing", 3)
        self.assertEqual(self.call("apply", "--create")[1]["changed"], ["AGENTS.md"])
        self.assertEqual(self.read("CLAUDE.md"), IMPORT + "\nNotes.\n")

    def test_link_to_another_file(self):
        self.write("AGENTS.md", "# Rules\n")
        self.write("docs/claude.md", "# Other\n")
        os.symlink("docs/claude.md", os.path.join(self.repo, "CLAUDE.md"))
        self.assertUntouched("link-elsewhere", 3)

    def test_import_already_there(self):
        self.write("AGENTS.md", "# Rules\n")
        self.write("CLAUDE.md", "# Notes\n\nSee @AGENTS.md.\n")
        self.assertUntouched("configured", 0)
        for text in ("Write `@AGENTS.md` first.\n", "```text\n@AGENTS.md\n```\n", "@AGENTS.md.bak\n"):
            self.write("CLAUDE.md", text)
            self.assertEqual(self.call("plan")[1]["state"], "own-content", text)

    def test_other_claude_files_are_only_reported(self):
        self.write("AGENTS.md", "# Rules\n")
        self.write(".claude/CLAUDE.md", "a\n")
        self.write("CLAUDE.local.md", "b\n")
        self.assertEqual(self.call("apply")[1]["others"], [".claude/CLAUDE.md", "CLAUDE.local.md"])
        self.assertEqual((self.read(".claude/CLAUDE.md"), self.read("CLAUDE.local.md")), ("a\n", "b\n"))

    def test_another_case_is_never_overwritten(self):
        self.write("AGENTS.md", "# Rules\n")
        self.write("claude.md", "# Mine\n")
        code, _, error = self.call("apply")
        self.assertEqual(code, 2)
        self.assertIn("rename claude.md", error)
        self.assertEqual(self.read("claude.md"), "# Mine\n")

    def test_runs_from_a_subfolder_and_needs_a_repository(self):
        self.write("AGENTS.md", "# Rules\n")
        self.write("docs/x.md", "x\n")
        self.assertEqual(self.call("apply", cwd=os.path.join(self.repo, "docs"))[0], 0)
        self.assertEqual(self.read("CLAUDE.md"), IMPORT)
        self.assertEqual(self.call("plan", cwd=self.home)[0], 2)


class SharedCopiesTest(Sandbox):
    def test_every_copy_of_the_shared_helpers_is_equal(self):
        for name in ("python_check.py", "plugin_version.py"):
            copies = glob.glob(os.path.join(ROOT, "plugins", "*", "scripts", name))
            self.assertGreater(len(copies), 1)
            for copy in copies:
                self.assertTrue(filecmp.cmp(copies[0], copy, shallow=False), copy)
