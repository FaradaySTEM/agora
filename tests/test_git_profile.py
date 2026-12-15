"""Tests for the profile, repository set-up and version warning of plugins/git."""

import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import unittest
from unittest import mock

from git_helpers import SCRIPTS, Sandbox, needs_shell_fakes

import instance  # noqa: E402  (git_helpers puts the scripts in sys.path)

# Loaded by path: the standard library has a module called profile too.
_spec = importlib.util.spec_from_file_location("agora_profile", os.path.join(SCRIPTS, "profile.py"))
profile_script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(profile_script)

CORPORATE = {
    "project_mode": "corporate",
    "email_domains": ["example.com", "example.net"],
    "company_fields": ["team", "role", "job_title", "email_signature"],
}


@needs_shell_fakes
class ProfileCase(Sandbox):
    def key(self, name, account=None, kind="ED25519", extra=""):
        path = os.path.join(self.home, ".ssh", name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(f"type={kind}\n{extra}" + (f"account={account}\n" if account else ""))
        with open(path + ".pub", "w", encoding="utf-8") as handle:
            handle.write("ssh-ed25519 AAAA test\n")
        return path

    def save(self, changes, **env):
        return self.run_script("profile.py", "save", stdin=json.dumps(changes), **env)

    def profile(self, **forge):
        return {
            "name": "Ada Lovelace",
            "email": "ada@example.org",
            "language": "en",
            "forges": {"github.com": {"user": "ada", "key": "main", **forge}},
        }

    @property
    def path(self):
        return os.path.join(self.home, ".config", "agora", "git-profile.json")


class ProfileTest(ProfileCase):
    def test_no_profile_yet(self):
        result = self.run_script("profile.py", "verify")
        self.assertEqual(result.returncode, 1)
        self.assertIn("ERROR [profile]", result.stderr)

    def test_valid_profile_is_saved_private_and_verified(self):
        self.key("main", "ada")
        result = self.save(self.profile())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual(self.run_script("profile.py", "verify", "--keys").returncode, 0)
        self.assertIn("github.com: ada", json.loads(self.run_script("profile.py", "show").stdout)["summary"])

    def test_profile_path_from_the_environment(self):
        self.key("main", "ada")
        other = os.path.join(self.tmp, "elsewhere.json")
        self.assertEqual(self.save(self.profile(), AGORA_GIT_PROFILE=other).returncode, 0)
        self.assertTrue(os.path.exists(other))
        self.assertFalse(os.path.exists(self.path))

    def test_key_of_another_account_is_not_saved(self):
        self.key("main", "grace")
        result = self.save(self.profile())
        self.assertEqual(result.returncode, 3)
        self.assertIn("belongs to 'grace'", result.stderr)
        self.assertFalse(os.path.exists(self.path))

    def test_key_is_offered_alone(self):
        self.key("main", "ada")
        self.save(self.profile())
        with open(self.env["FAKE_SSH_LOG"], encoding="utf-8") as handle:
            log = handle.read()
        for expected in ("-F none", "IdentitiesOnly=yes", "IdentityAgent=none", "BatchMode=yes"):
            self.assertIn(expected, log)

    def test_only_the_missing_field_is_reported(self):
        self.key("main", "ada")
        self.save(self.profile())
        with open(self.path, encoding="utf-8") as handle:
            profile = json.load(handle)
        del profile["language"]
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(profile, handle)
        result = self.run_script("profile.py", "verify")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.strip(), "ERROR [language] must be one of es, en")
        self.assertEqual(self.save({"language": "es"}).returncode, 0)

    def test_older_key_works_with_a_recommendation(self):
        self.key("main", "ada", kind="RSA")
        result = self.save(self.profile())
        self.assertEqual(result.returncode, 0)
        self.assertIn("ed25519", json.loads(result.stdout)["advice"][0])

    def test_personal_profile_refuses_company_data(self):
        self.key("main", "ada")
        result = self.save({**self.profile(), "job_title": "Engineer"})
        self.assertIn("ERROR [job_title]", result.stderr)

    def test_detect_offers_only_keys_that_authenticate(self):
        self.key("main", "ada")
        self.key("stranger")
        self.key("locked", "ada", extra="passphrase\n")
        found = json.loads(self.run_script("profile.py", "detect", "--host", "github.com").stdout)
        self.assertEqual([k["account"] for k in found["keys"]], ["ada"])
        self.assertEqual({k["status"] for k in found["rejected_keys"]}, {"denied", "passphrase"})

    def test_check_key_uses_the_user_and_port_of_the_url(self):
        self.key("main", "ada")
        result = self.run_script(
            "profile.py", "check-key", "--key", "main", "--url", "ssh://forge@gitea.example.com:2222/a/b.git"
        )
        self.assertEqual(json.loads(result.stdout)["account"], "ada")
        with open(self.env["FAKE_SSH_LOG"], encoding="utf-8") as handle:
            log = handle.read()
        self.assertIn("-p 2222", log)
        self.assertIn("host forge@gitea.example.com", log)

    def test_unknown_host_is_not_trusted_silently(self):
        self.key("main", "ada")
        result = self.run_script("profile.py", "check-key", "--key", "main", "--host", "unknown.example.com")
        self.assertEqual(result.returncode, 3)
        self.assertEqual(json.loads(result.stdout)["status"], "host_unknown")

    def test_keygen_creates_ed25519_and_prints_only_the_public_key(self):
        args = ("profile.py", "keygen", "--name", "new", "--host", "github.com", "--email", "ada@example.org")
        result = self.run_script(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        created = json.loads(result.stdout)
        self.assertTrue(created["public_key"].startswith("ssh-ed25519 "))
        self.assertTrue(created["public_key"].endswith("ada@example.org"))
        self.assertNotIn("PRIVATE", result.stdout + result.stderr)
        again = self.run_script(*args)
        self.assertEqual(again.returncode, 2)
        self.assertIn("already exists", again.stderr)

    def test_keys_page(self):
        def page(*args):
            return self.run_script("profile.py", "open-keys-page", "--print-only", *args)

        self.assertIn("github.com/settings/ssh/new", page("--host", "github.com").stdout)
        self.assertIn("/-/user_settings/ssh_keys", page("--host", "gitlab.example.com").stdout)
        self.assertIn("ERROR [platform]", page("--host", "code.example.com").stderr)


class CorporateProfileTest(ProfileCase):
    def setUp(self):
        super().setUp()
        self.env["AGORA_GIT_INSTANCE"] = self.instance(**CORPORATE)
        self.key("main", "ada")
        company = {"team": "Core", "role": "Lead", "job_title": "Engineer", "email_signature": "Ada"}
        self.valid = {**self.profile(), "email": "ada@example.com", **company}

    def test_personal_email_is_refused(self):
        result = self.save({**self.valid, "email": "ada@example.org"})
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.strip(), "ERROR [email] must be in example.com, example.net")

    def test_missing_company_field_is_named(self):
        del self.valid["job_title"]
        self.assertEqual(self.save(self.valid).stderr.strip(), "ERROR [job_title] is missing")

    def test_valid_profile(self):
        self.assertEqual(self.save(self.valid).returncode, 0)

    def test_suggested_emails_use_the_preferred_domain(self):
        self.git("config", "--global", "user.name", "Ada Lovelace", cwd=self.tmp)
        found = json.loads(self.run_script("profile.py", "detect").stdout)
        self.assertIn("ada.lovelace@example.com", found["emails"])

    def test_keygen_refuses_a_foreign_email(self):
        result = self.run_script("profile.py", "keygen", "--name", "n", "--host", "h", "--email", "a@example.org")
        self.assertIn("ERROR [email]", result.stderr)


class RepositoryTest(ProfileCase):
    def setUp(self):
        super().setUp()
        self.key("main", "ada")
        self.key("lab", "ada")
        profile = self.profile()
        profile["forges"]["gitlab.example.com"] = {"user": "ada", "key": "lab"}
        self.assertEqual(self.save(profile).returncode, 0)
        self.repo = os.path.join(self.tmp, "with space")
        os.makedirs(self.repo)

    def init(self, *args):
        return self.run_script("git-init.sh", *args, cwd=self.repo)

    def test_each_repository_gets_the_key_of_its_own_host(self):
        result = self.init("git@github.com:ada/x.git")
        # The fake forge answers but serves no repository, so access is what fails.
        self.assertEqual(result.returncode, 5, result.stderr)
        self.assertFalse(json.loads(result.stdout)["access"])
        self.assertIn(".ssh/main", self.git("config", "--local", "core.sshCommand"))
        self.assertEqual(self.git("symbolic-ref", "--short", "HEAD").strip(), "main")
        self.assertFalse(os.path.exists(self.env["GIT_CONFIG_GLOBAL"]))
        self.init("ssh://git@gitlab.example.com:2222/g/x.git", "trunk")
        self.assertIn(".ssh/lab", self.git("config", "--local", "core.sshCommand"))
        self.assertEqual(self.git("symbolic-ref", "--short", "HEAD").strip(), "trunk")

    def test_https_remote_changes_nothing(self):
        result = self.init("https://github.com/ada/x")
        self.assertEqual(result.returncode, 4)
        self.assertIn("git@github.com:ada/x.git", result.stderr)
        self.assertEqual(os.listdir(self.repo), [])

    def test_forge_without_a_key(self):
        result = self.init("git@gitea.example.com:ada/x.git")
        self.assertEqual(result.returncode, 2)
        self.assertIn("ERROR [forges]", result.stderr)

    def test_existing_branch_is_kept_unless_named(self):
        self.git("init", "-q", "-b", "work")
        self.git("-c", "user.name=a", "-c", "user.email=a@b.co", "commit", "-q", "--allow-empty", "-m", "x")
        self.init("git@github.com:ada/x.git")
        self.assertEqual(self.git("symbolic-ref", "--short", "HEAD").strip(), "work")

    def check(self):
        return self.run_script("profile.py", "check-repo", cwd=self.repo)

    def test_check_repo(self):
        self.init("git@github.com:ada/x.git")
        self.assertEqual(self.check().returncode, 0, self.check().stderr)
        self.git("config", "user.email", "other@example.org")
        result = self.check()
        self.assertEqual(result.returncode, 3)
        self.assertIn("ERROR [user.email]", result.stderr)

    def test_check_repo_names_a_wrong_key_and_an_https_origin(self):
        self.init("git@github.com:ada/x.git")
        self.git("config", "core.sshCommand", "ssh -i ~/.ssh/lab -o IdentitiesOnly=yes")
        self.assertIn("ERROR [core.sshCommand]", self.check().stderr)
        self.git("remote", "set-url", "origin", "https://github.com/ada/x.git")
        self.assertIn("ERROR [origin]", self.check().stderr)


class InstanceTest(unittest.TestCase):
    def test_posix_time_zones(self):
        for value in ("CST6", "UTC0", "IST-2IDT,M3.4.4/26,M10.5.0", "<-03>3"):
            instance.check_posix_tz(value)
        for value in ("America/Mexico_City", "CST", "EST5EDT", "", None):
            with self.assertRaises(instance.InstanceError, msg=value):
                instance.check_posix_tz(value)


class PluginVersionTest(Sandbox):
    def copy(self, version):
        folder = os.path.join(self.home, ".claude", "plugins", "cache", "agora", "git", version)
        shutil.copytree(SCRIPTS, os.path.join(folder, "scripts"), ignore=shutil.ignore_patterns("__pycache__"))
        return folder

    def gate(self, folder):
        script = os.path.join(folder, "scripts", "commit_trailer.py")
        return subprocess.run([sys.executable, script], capture_output=True, text=True, env=self.env).stderr

    def test_only_a_stale_copy_warns(self):
        old, new = self.copy("0.1.0"), self.copy("0.2.0")
        self.assertNotIn("WARNING [plugin]", self.gate(old), "no installation record")
        record = {"version": 2, "plugins": {"git@agora": [{"installPath": new, "version": "0.2.0"}]}}
        with open(os.path.join(self.home, ".claude", "plugins", "installed_plugins.json"), "w") as handle:
            json.dump(record, handle)
        self.assertEqual(self.gate(old).count("WARNING [plugin]"), 1)
        self.assertNotIn("WARNING [plugin]", self.gate(new))
        self.assertNotIn("WARNING [plugin]", self.run_script("commit_trailer.py").stderr, "local folder")


class LanguageTest(unittest.TestCase):
    def test_windows_names_the_locale_in_words(self):
        empty = {"LC_ALL": "", "LC_MESSAGES": "", "LANG": ""}
        with mock.patch.dict(os.environ, empty), mock.patch.object(profile_script.sys, "platform", "win32"):
            with mock.patch.object(profile_script.locale, "getlocale", return_value=("Spanish_Mexico", "1252")):
                self.assertEqual(profile_script.detected_language({"conversation_languages": ["en", "es"]}), "es")
            with mock.patch.object(profile_script.locale, "getlocale", return_value=("English_United Kingdom", "1252")):
                self.assertEqual(profile_script.detected_language({"conversation_languages": ["es", "en"]}), "en")


if __name__ == "__main__":
    unittest.main()
