"""Tests of plugins/git/scripts/check_pr.sh: branches of known quality and the verdict of each."""

import datetime
import os

from git_helpers import Sandbox

UTC = datetime.timezone.utc
HEADER = "# Changelog\n\n**Note:** All dates are in {zone}.\n\n<!-- markdownlint-disable MD024 -->\n"
TRAILER = "\n\nCo-Authored-By: Test Tool 1.0 <noreply@example.org>"


class PrCheckTest(Sandbox):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo()
        self.today = datetime.datetime.now(UTC).date()
        self.base(f"## [{self.day(-5)}] - Base\n\n- docs: base\n")

    def day(self, offset):
        return (self.today + datetime.timedelta(days=offset)).isoformat()

    def base(self, entries, zone="UTC"):
        self.header = HEADER.format(zone=zone) + "\n"
        self.entries = entries
        self.write("CHANGELOG.md", self.header + entries)
        self.write(".github/pr-check.conf", "# settings\nstray = secret/*\n")
        self.commit_all("docs: base")
        self.git("switch", "-q", "-c", "topic")

    def entry(self, text="- feat(git): add x\n", day=None):
        self.write("CHANGELOG.md", f"{self.header}## [{day or self.day(-1)}] - New\n\n{text}\n{self.entries}")

    def commit(self, subject="feat(git): add x", body="- Add x", trailer=TRAILER):
        self.commit_all(f"{subject}\n\n{body}{trailer}")

    def check(self, *args):
        result = self.run_script("check_pr.sh", "--base", "main", "--skip-openspec", *args, cwd=self.repo)
        return result.returncode, result.stdout + result.stderr

    def assertFails(self, text, *args):
        code, output = self.check(*args)
        self.assertEqual(code, 1, output)
        failures = "\n".join(line for line in output.splitlines() if line.startswith("[FAIL]"))
        self.assertIn(text, failures, output)

    def assertPasses(self, *args):
        code, output = self.check(*args)
        self.assertEqual(code, 0, output)
        return output

    def test_good_request(self):
        self.entry("- feat(git)!: add x, with a long text\n  that continues here\n- revert: drop y\n")
        self.commit()
        body = self.write("body.md", "Adds x.\n", self.tmp)
        self.assertPasses("--title", "feat(git): add x", "--body-file", body)

    def test_messages(self):
        self.entry()
        self.commit(subject="Actualiza documentación", trailer="")
        self.assertFails("seems to be in Spanish")
        self.assertFails("subject is not")
        self.assertFails("Co-Authored-By")
        self.git("commit", "-q", "--amend", "-m", "fixup! feat: add x")
        self.assertFails("fixup")

    def test_message_that_reports_the_changelog(self):
        self.entry()
        self.commit(body="- Update the CHANGELOG")
        self.assertFails("mentions the changelog upkeep")
        self.git("commit", "-q", "--amend", "-m", "feat: x\n\n- Explain the CHANGELOG rules of /git:changelog" + TRAILER)
        self.assertPasses()

    def test_changelog_outside_the_last_commit(self):
        self.entry()
        self.commit()
        first = self.git("rev-parse", "--short", "HEAD").strip()
        self.write("x", "x")
        self.commit()
        self.assertFails(first)

    def test_changelog_not_changed(self):
        self.write("x", "x")
        self.commit()
        self.assertFails("was not changed")

    def test_edited_line(self):
        self.entries = self.entries.replace("docs: base", "docs: edited")
        self.entry()
        self.commit()
        self.assertFails("CHANGELOG.md")

    def test_new_title_for_the_same_day(self):
        self.write("CHANGELOG.md", f"{self.header}## [{self.day(-5)}] - Base and x\n\n- feat: add x\n- docs: base\n")
        self.commit()
        self.assertPasses()

    def test_untyped_line(self):
        self.entry("- add x\n")
        self.commit()
        self.assertFails("neither '- type: text'")

    def test_dates_follow_the_zone_of_the_note(self):
        self.entry(day=self.day(2))
        self.commit()
        self.assertFails("after today")

    def test_local_zone_is_not_utc(self):
        self.git("switch", "-q", "main")
        self.git("branch", "-q", "-D", "topic")
        self.base(self.entries, zone="Mexico City time (CST, UTC-6)")
        self.entry()
        self.commit()
        self.assertIn("(CST6)", self.assertPasses())

    def test_new_changelog(self):
        self.git("switch", "-q", "main")
        self.git("branch", "-q", "-D", "topic")
        self.git("rm", "-q", "CHANGELOG.md")
        self.commit_all("docs: drop it")
        self.git("switch", "-q", "-c", "topic")
        self.write("CHANGELOG.md", f"{self.header}## [{self.day(-1)}] - New\n\n- feat: add x\n")
        self.commit()
        self.assertPasses()

    def test_stray_files_and_title(self):
        self.entry()
        self.write("secret/key.txt", "x")
        self.commit()
        self.assertFails("stray files")
        self.assertFails("request title", "--title", "Fix stuff")

    def test_text_is_never_run(self):
        self.entry()
        self.commit()
        self.check("--title", f"feat: $(touch {self.tmp}/run) `touch {self.tmp}/run`")
        self.assertFalse(os.path.exists(f"{self.tmp}/run"))

    def test_change_of_the_checks_warns(self):
        self.entry()
        self.write(".github/pr-check.conf", "openspec = off\n")
        self.commit()
        self.assertIn("[WARN]", self.assertPasses())

    def test_wrong_use(self):
        self.assertEqual(self.check("--config", self.write("bad.conf", "unknown = 1\n", self.tmp))[0], 2)
        self.assertEqual(self.check("--nope")[0], 2)
        self.assertEqual(self.run_script("check_pr.sh", "--help").returncode, 0)
