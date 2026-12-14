"""Tests for the changelog helper of plugins/git."""

import json
import os
import re
import unittest
from datetime import datetime, timezone

from git_helpers import Sandbox

import changelog  # noqa: E402  (git_helpers puts the scripts in sys.path)
import instance  # noqa: E402

LOCAL_NOTE = "**Note:** All dates are in Mexico City CST (UTC-6)."


def stamp(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp()


class DateTest(unittest.TestCase):
    def test_evening_in_mexico_keeps_the_local_day(self):
        # 18:30 and 23:30 in Mexico City are already the next day in UTC.
        for moment in ("2026-12-15T00:30:00", "2026-12-15T05:30:00"):
            self.assertEqual(changelog.today("local", {"local_tz": "CST6"}, stamp(moment)), "2026-12-14")
            self.assertEqual(changelog.today("utc", {}, stamp(moment)), "2026-12-15")

    def test_region_with_daylight_saving(self):
        zone = {"local_tz": "IST-2IDT,M3.4.4/26,M10.5.0"}
        # 23:30 local time: UTC+2 in winter, UTC+3 in summer.
        self.assertEqual(changelog.today("local", zone, stamp("2026-01-15T21:30:00")), "2026-01-15")
        self.assertEqual(changelog.today("local", zone, stamp("2026-07-15T20:30:00")), "2026-07-15")
        self.assertEqual(changelog.today("local", zone, stamp("2026-07-15T21:30:00")), "2026-07-16")

    def test_the_process_zone_is_restored(self):
        before = os.environ.get("TZ")
        changelog.local_date("IST-2IDT,M3.4.4/26,M10.5.0", stamp("2026-07-15T21:30:00"))
        self.assertEqual(os.environ.get("TZ"), before)


class ChangelogCase(Sandbox):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo()
        self.today = changelog.today("local", instance.load())

    def call(self, *args, stdin=None, **env):
        return self.run_script("changelog.py", *args, cwd=self.repo, stdin=stdin, **env)

    def state(self, variant="local", **env):
        return json.loads(self.call("state", "--variant", variant, **env).stdout)

    def insert(self, bullets, *args, variant="local"):
        return self.call("insert", "--variant", variant, "--bullets", "-", *args, stdin=bullets)

    def text(self):
        return self.read("CHANGELOG.md")

    def canonical(self, note=LOCAL_NOTE, extra=""):
        return f"# Changelog\n\n{note}\n\n{changelog.LINT}\n{extra}## [2026-01-02] - Start\n\n- chore: start\n"


class CreateTest(ChangelogCase):
    def test_english_repository(self):
        self.write("README.md", "# Tool\n\nThis is the tool that you use for the job and with the others.\n")
        result = self.insert("- feat: add the tool\n", "--title", "First version")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.text(),
            f"# Changelog\n\n{LOCAL_NOTE}\n\n{changelog.LINT}\n## [{self.today}] - First version\n\n- feat: add the tool\n",
        )
        self.assertEqual(self.state()["mode"], "insert")

    def test_spanish_repository(self):
        self.write("README.md", "# Herramienta\n\nEsta es la herramienta que usas para los trabajos con el equipo.\n")
        self.insert("- feat: agregar la herramienta\n", "--title", "Primera versión")
        self.assertTrue(self.text().startswith("# Historial de cambios\n\n**Nota:** Todas las fechas"))
        self.assertIn("CST de Ciudad de México (UTC-6)", self.text())

    def test_repository_without_documents_uses_the_region_language(self):
        self.assertEqual(self.state()["language"], "es")

    def test_wrong_skill_stops_until_the_user_confirms(self):
        state = self.state("utc")
        self.assertEqual((state["mode"], state["suggest"]), ("stop", "/git:changelogger"))
        refused = self.insert("- chore: x\n", "--title", "T", variant="utc")
        self.assertEqual(refused.returncode, 3)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "CHANGELOG.md")))
        self.assertEqual(self.insert("- chore: x\n", "--title", "T", "--confirm-variant", variant="utc").returncode, 0)
        self.assertIn("All dates are in UTC.", self.text())

    def test_undeclared_mode_stops(self):
        state = self.state(AGORA_GIT_INSTANCE=self.instance(format_mode=None))
        self.assertEqual((state["mode"], state["reason"]), ("stop", "no_format_mode"))

    def test_iana_time_zone_is_refused(self):
        result = self.call(
            "state", "--variant", "local", AGORA_GIT_INSTANCE=self.instance(local_tz="America/Mexico_City")
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("ERROR [local_tz]", result.stderr)


class InsertTest(ChangelogCase):
    def setUp(self):
        super().setUp()
        self.write("CHANGELOG.md", self.canonical())
        self.commit_all()

    def test_new_day_then_same_day_then_again(self):
        self.assertEqual(self.insert("- fix: one\n", "--title", "Day").returncode, 0)
        self.assertEqual(self.insert("- docs: three\n- feat: two\n  continued\n").returncode, 0)
        block = f"## [{self.today}] - Day\n\n- docs: three\n- feat: two\n  continued\n- fix: one\n\n## [2026-01-02] - Start\n"
        self.assertIn(block, self.text())
        self.assertEqual(len(re.findall(re.escape(self.today), self.text())), 1)
        removed = [l for l in self.git("diff", "CHANGELOG.md").splitlines() if re.match(r"-(?!--)", l)]
        self.assertEqual(removed, [])
        before = self.text()
        again = json.loads(self.insert("- docs: three\n- feat: two\n  continued\n").stdout)
        self.assertEqual((again["changed"], again["skipped"]), (False, 2))
        self.assertEqual(self.text(), before)
        self.assertEqual(self.call("check", "--variant", "local").returncode, 0)

    def test_retitle_touches_only_todays_title(self):
        self.insert("- fix: one\n", "--title", "Day")
        self.commit_all("fix: one")
        self.assertEqual(self.insert("- feat: two\n", "--retitle", "Whole day").returncode, 0)
        self.assertIn(f"## [{self.today}] - Whole day\n\n- feat: two\n- fix: one\n", self.text())
        self.assertIn("## [2026-01-02] - Start", self.text())
        self.assertEqual(self.call("check", "--variant", "local").returncode, 3)
        self.assertEqual(self.call("check", "--variant", "local", "--retitled").returncode, 0)

    def test_a_title_alone_never_replaces_an_existing_one(self):
        self.insert("- fix: one\n", "--title", "Day")
        self.insert("- fix: two\n", "--title", "Other")
        self.assertIn(f"## [{self.today}] - Day\n", self.text())

    def test_invalid_bullets_write_nothing(self):
        before = self.text()
        for bullets in ("- no type\n", "feat: no marker\n", "### Added\n"):
            self.assertEqual(self.insert(bullets, "--title", "T").returncode, 2, bullets)
        self.assertEqual(self.insert("- fix: one\n").returncode, 2, "a new block needs a title")
        self.assertEqual(self.text(), before)

    def test_check_refuses_an_edit_of_an_older_block(self):
        self.insert("- fix: one\n", "--title", "Day")
        self.write("CHANGELOG.md", self.text().replace("- chore: start", "- chore: begin"))
        result = self.call("check", "--variant", "local")
        self.assertEqual(result.returncode, 3)
        self.assertIn("removed or changed", result.stderr)

    def test_crlf_checkout_keeps_its_line_endings(self):
        self.write("CHANGELOG.md", self.text().replace("\n", "\r\n"))
        self.insert("- fix: one\n", "--title", "Day")
        self.assertEqual(self.text().count("\n"), self.text().count("\r\n"))

    def test_gate(self):
        result = self.call("gate")
        self.assertEqual(result.returncode, 1)
        self.assertIn("/git:changelogger", result.stderr)
        self.insert("- fix: one\n", "--title", "Day")
        self.assertEqual(self.call("gate").returncode, 0)
        self.git("add", "CHANGELOG.md")
        self.assertEqual(self.call("gate").returncode, 0)


class OtherFilesTest(ChangelogCase):
    def test_untracked_changelog_passes_the_gate(self):
        self.write("CHANGELOG.md", self.canonical())
        self.assertEqual(self.call("gate").returncode, 0)

    def test_the_other_variants_file_is_left_alone(self):
        for note, variant, skill in (
            (LOCAL_NOTE, "utc", "/git:changelogger"),
            ("**Note:** All dates are in UTC.", "local", "/git:changelog"),
        ):
            self.write("CHANGELOG.md", self.canonical(note))
            self.commit_all("chore: variant")
            state = self.state(variant)
            self.assertEqual((state["mode"], state["reason"]), ("stop", "other_variant"))
            self.assertEqual(state["suggest"], skill)
            self.assertEqual(self.insert("- fix: x\n", "--title", "T", variant=variant).returncode, 3)
            self.assertEqual(self.text(), self.canonical(note))

    def test_tracked_foreign_format_stops(self):
        self.write("CHANGELOG.md", "# Changelog\n\n## [Unreleased]\n\n### Added\n\n- thing\n")
        self.commit_all()
        state = self.state()
        self.assertEqual((state["mode"], state["reason"]), ("stop", "not_canonical"))
        self.assertIn("has ### headings", state["deviations"])

    def test_untracked_foreign_format_is_rewritten_only_on_request(self):
        self.write("CHANGELOG.md", "# Changelog\n\n## [Unreleased]\n\n### Added\n\n- thing\n")
        self.assertEqual(self.state()["mode"], "normalise")
        self.assertEqual(self.insert("- feat: thing\n", "--title", "T").returncode, 3)
        self.assertEqual(self.insert("- feat: thing\n", "--title", "T", "--normalise").returncode, 0)
        self.assertNotIn("Unreleased", self.text())
        self.assertEqual(self.state()["mode"], "insert")


if __name__ == "__main__":
    unittest.main()
