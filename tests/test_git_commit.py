"""Tests for the co-author trailer and the commit guard of plugins/git."""

import itertools
import json
import os
import shlex
import socket
import stat
import subprocess
import sys
import time
import unittest

from git_helpers import BASH, SCRIPTS, Sandbox, posix_path

SESSION = "11111111-2222-3333-4444-555555555555"


class TrailerTest(Sandbox):
    def transcript(self, project, *models, session=SESSION):
        folder = os.path.join(self.home, ".claude", "projects", project)
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"{session}.jsonl")
        with open(path, "w", encoding="utf-8") as handle:
            for model in models:
                record = {"type": "assistant", "sessionId": session, "message": {"model": model}}
                handle.write(json.dumps(record) + "\n")
        return path

    def trailer(self, *args, **env):
        return self.run_script("commit_trailer.py", *args, **{"CLAUDE_CODE_SESSION_ID": SESSION, **env})

    def test_model_of_the_latest_turn(self):
        self.transcript("p", "claude-sonnet-5-5", "claude-opus-5-5", "<synthetic>")
        result = self.trailer(CLAUDE_EFFORT="high")
        self.assertEqual(result.stdout, "Co-Authored-By: Claude Opus 5.5 (high) <noreply@anthropic.com>\n")

    def test_two_transcripts_of_one_session(self):
        old = self.transcript("link", "claude-sonnet-5-5")
        os.utime(old, (time.time() - 100, time.time() - 100))
        self.transcript("real", "claude-opus-5-5")
        self.assertIn("Claude Opus 5.5 <", self.trailer().stdout)

    def test_message_file_is_the_sessions_own(self):
        result = self.trailer("--message-file", TMPDIR=self.tmp)
        self.assertEqual(result.stdout.strip(), os.path.join(self.tmp, f"claude-{SESSION}-commit.txt"))
        self.assertIn("codex-abc-commit.txt", self.run_script(
            "commit_trailer.py", "--message-file", CODEX_THREAD_ID="abc").stdout)

    def test_outside_an_agent_session(self):
        for args in ((), ("--message-file",)):
            result = self.run_script("commit_trailer.py", *args)
            self.assertEqual((result.returncode, result.stdout), (1, ""))
            self.assertIn("ERROR [session]", result.stderr)

    def test_codex_copilot_and_antigravity(self):
        codex = os.path.join(self.home, ".codex", "sessions")
        os.makedirs(codex)
        with open(os.path.join(codex, "rollout-abc.jsonl"), "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"type": "session_meta", "payload": {"id": "abc"}}) + "\n")
            handle.write(json.dumps({"type": "turn_context", "payload": {"model": "gpt-6.1-sol", "effort": "high"}}))
        self.assertEqual(
            self.run_script("commit_trailer.py", CODEX_THREAD_ID="abc").stdout,
            "Co-Authored-By: Codex GPT-6.1 Sol (high) <noreply@openai.com>\n",
        )
        copilot = os.path.join(self.home, ".copilot", "session-state", "abc")
        os.makedirs(copilot)
        with open(os.path.join(copilot, "events.jsonl"), "w", encoding="utf-8") as handle:
            start = {"type": "session.start", "data": {"sessionId": "abc", "producer": "copilot-agent"}}
            usage = {"type": "assistant.usage", "data": {"model": "gpt-6-luna", "reasoningEffort": "low"}}
            handle.write(json.dumps(start) + "\n" + json.dumps(usage) + "\n")
        self.assertIn(
            "Copilot GPT-6 Luna (low)", self.run_script("commit_trailer.py", COPILOT_AGENT_SESSION_ID="abc").stdout
        )
        logs = os.path.join(self.home, ".gemini", "antigravity-cli", "brain", "abc", ".system_generated", "logs")
        os.makedirs(logs)
        content = "The user changed setting `Model Selection` from A to Gemini 3.8 Flash (High). No need to reply."
        with open(os.path.join(logs, "transcript.jsonl"), "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"source": "USER_EXPLICIT", "type": "USER_INPUT", "content": content}))
        self.assertIn(
            "Antigravity Gemini 3.8 Flash (high)",
            self.run_script("commit_trailer.py", ANTIGRAVITY_CONVERSATION_ID="abc").stdout,
        )


class GuardCase(Sandbox):
    def setUp(self):
        super().setUp()
        self.cache = os.path.join(self.tmp, "cache")
        self.env.update(AGORA_GIT_CACHE=self.cache, CLAUDE_CODE_SESSION_ID=SESSION)
        self.repo = self.make_repo()
        self.ids = itertools.count()
        self.write("a.txt", "one\ntwo\nthree\nfour\nfive\n")
        self.commit_all()

    def hook(self, event, tool, values, number, session=SESSION, cwd=None):
        payload = {
            "hook_event_name": event,
            "session_id": session,
            "tool_name": tool,
            "tool_input": values,
            "tool_use_id": f"toolu_{number}",
            "cwd": cwd or self.repo,
        }
        result = self.run_script("commit_guard.py", "hook", stdin=json.dumps(payload))
        self.assertEqual((result.returncode, result.stdout), (0, ""))

    def edit(self, path, text, repo=None):
        """The session writes a file with a file tool."""
        number = next(self.ids)
        values = {"file_path": os.path.join(repo or self.repo, path)}
        self.hook("PreToolUse", "Write", values, number)
        self.write(path, text, repo)
        self.hook("PostToolUse", "Write", values, number)

    def shell(self, command, event="PostToolUse"):
        """The session runs a shell command."""
        number = next(self.ids)
        self.hook("PreToolUse", "Bash", {"command": command}, number)
        subprocess.run([BASH, "-c", command], cwd=self.repo, env=self.env, capture_output=True)
        self.hook(event, "Bash", {"command": command}, number)

    def check(self, *args, repo=None):
        result = self.run_script("commit_guard.py", "check", *args, cwd=repo or self.repo)
        data = json.loads(result.stdout)
        return result.returncode, {entry["path"]: entry["status"] for entry in data["files"]}, data


class GuardTest(GuardCase):
    def test_own_edit(self):
        self.edit("a.txt", "one\nTWO\nthree\nfour\nfive\nsix\n")
        self.edit("new.txt", "mine\n")
        self.git("add", "-A")
        self.assertEqual(self.check()[:2], (0, {"a.txt": "own", "new.txt": "own"}))

    def test_changes_from_before_the_session_are_foreign(self):
        self.write("a.txt", "one\ntwo\nthree\nfour\nfive\ntheirs\n")
        self.edit("a.txt", "ONE\ntwo\nthree\nfour\nfive\ntheirs\n")
        self.git("add", "-A")
        code, files, data = self.check()
        self.assertEqual((code, files), (1, {"a.txt": "foreign"}))
        self.assertEqual(len(data["files"][0]["hunks"]), 1)
        self.assertEqual(data["files"][0]["hunks"][0]["foreign_added"], [6])

    def test_changes_after_the_session_are_foreign(self):
        self.edit("a.txt", "ONE\ntwo\nthree\nfour\nfive\n")
        self.write("a.txt", "ONE\ntwo\nthree\nfive\n")
        self.git("add", "-A")
        code, _, data = self.check()
        self.assertEqual(code, 1)
        self.assertEqual(data["files"][0]["hunks"][0]["foreign_deleted"], [4])

    def test_changes_between_two_edits_are_foreign(self):
        self.edit("a.txt", "ONE\ntwo\nthree\nfour\nfive\n")
        self.write("a.txt", "ONE\ntwo\ntheirs\nthree\nfour\nfive\n")
        self.edit("a.txt", "ONE\ntwo\ntheirs\nthree\nfour\nFIVE\n")
        self.git("add", "-A")
        self.assertEqual(self.check()[2]["files"][0]["hunks"][0]["foreign_added"], [3])

    def test_staging_only_the_sessions_hunks_passes(self):
        self.write("a.txt", "one\ntwo\nthree\nfour\nfive\ntheirs\n")
        self.edit("a.txt", "ONE\ntwo\nthree\nfour\nfive\ntheirs\n")
        self.write("a.txt", "ONE\ntwo\nthree\nfour\nfive\n")
        self.git("add", "-A")
        self.write("a.txt", "ONE\ntwo\nthree\nfour\nfive\ntheirs\n")
        self.assertEqual(self.check()[:2], (0, {"a.txt": "own"}))

    def test_part_of_one_contiguous_change_passes(self):
        self.edit("a.txt", "one\ntwo\nthree\nfour\nfive\nsix\nseven\neight\n")
        self.write("a.txt", "one\ntwo\nthree\nfour\nfive\nsix\nseven\n")
        self.git("add", "-A")
        self.write("a.txt", "one\ntwo\nthree\nfour\nfive\nsix\nseven\neight\n")
        self.assertEqual(self.check()[0], 0)

    def test_writing_over_a_foreign_line_is_foreign_until_it_is_committed(self):
        self.write("a.txt", "one\ntheirs\nthree\nfour\nfive\n")
        self.edit("a.txt", "one\ntheirs, edited\nthree\nfour\nfive\n")
        self.git("add", "-A")
        self.assertEqual(self.check()[0], 1)
        self.write("a.txt", "one\ntheirs\nthree\nfour\nfive\n")
        self.commit_all("chore: theirs")
        self.write("a.txt", "one\ntheirs, edited\nthree\nfour\nfive\n")
        self.git("add", "-A")
        self.assertEqual(self.check()[0], 0)

    def test_untouched_file_and_explicit_acceptance(self):
        self.edit("a.txt", "ONE\ntwo\nthree\nfour\nfive\n")
        self.write("b.txt", "theirs\n")
        self.git("add", "-A")
        self.assertEqual(self.check()[:2], (4, {"a.txt": "own", "b.txt": "unseen"}))
        self.assertEqual(self.check("--accept", "b.txt")[:2], (0, {"a.txt": "own", "b.txt": "accepted"}))

    def test_file_of_another_session_is_foreign_not_unseen(self):
        values = {"file_path": os.path.join(self.repo, "b.txt")}
        self.hook("PreToolUse", "Write", values, 910, session="another")
        self.write("b.txt", "theirs\n")
        self.hook("PostToolUse", "Write", values, 910, session="another")
        self.edit("a.txt", "ONE\ntwo\nthree\nfour\nfive\n")
        self.write("by-hand.txt", "x\n")
        self.git("add", "-A")
        self.assertEqual(self.check()[:2], (1, {"a.txt": "own", "b.txt": "foreign", "by-hand.txt": "unseen"}))

    def test_worktree_created_by_the_command_itself(self):
        tree = os.path.join(self.tmp, "tree")
        self.shell(f"git worktree add -q '{tree}' && echo x > '{tree}/new.txt' && echo six >> '{tree}/a.txt'")
        self.write("theirs.txt", "x\n", tree)
        self.git("add", "-A", cwd=tree)
        self.assertEqual(self.check(repo=tree)[:2], (4, {"a.txt": "own", "new.txt": "own", "theirs.txt": "unseen"}))

    def test_script_that_writes_in_a_worktree_without_naming_it(self):
        tree = os.path.join(self.tmp, "tree")
        self.git("worktree", "add", "-q", tree)
        self.write("theirs.txt", "x\n", tree)
        script = self.write("write.sh", f"echo x > '{tree}/new.txt'\n", self.home)
        self.shell(f"sh '{script}'")
        self.git("add", "-A", cwd=tree)
        self.assertEqual(self.check(repo=tree)[1], {"new.txt": "own", "theirs.txt": "unseen"})

    def test_repository_the_session_changed_stays_watched(self):
        other = self.make_repo("other")
        self.edit("mine.txt", "x\n", other)
        script = self.write("write.sh", f"echo x > '{other}/new.txt'\n", self.home)
        self.shell(f"sh '{script}'")
        self.git("add", "-A", cwd=other)
        self.assertEqual(self.check(repo=other)[:2], (0, {"mine.txt": "own", "new.txt": "own"}))

    def test_worktree_that_already_existed_is_never_taken_as_new(self):
        tree = os.path.join(self.tmp, "tree")
        self.git("worktree", "add", "-q", tree)
        self.write("theirs.txt", "x\n", tree)
        self.shell("git worktree list; true")
        self.git("add", "-A", cwd=tree)
        self.assertEqual(self.check(repo=tree)[:2], (4, {"theirs.txt": "unseen"}))

    def test_shell_commands(self):
        self.write("theirs.txt", "x\n")
        self.shell("sed -i.bak 's/two/TWO/' a.txt && rm a.txt.bak; printf 'n\\n' > 'n ñ.txt'")
        self.git("add", "-A")
        self.assertEqual(self.check()[1], {"a.txt": "own", "n ñ.txt": "own", "theirs.txt": "unseen"})

    def test_failed_shell_command_counts_too(self):
        self.shell("echo six >> a.txt; false", event="PostToolUseFailure")
        self.git("add", "-A")
        self.assertEqual(self.check()[0], 0)

    def test_deletion_and_rename(self):
        self.write("b.txt", "b\n")
        self.commit_all("chore: b")
        self.shell("git rm -q a.txt; git mv b.txt c.txt")
        self.assertEqual(self.check()[:2], (0, {"a.txt": "own", "b.txt": "own", "c.txt": "own"}))

    def test_shell_command_naming_another_repository(self):
        other = self.make_repo("other repo")
        self.write("z.txt", "z\n", other)
        self.commit_all(repo=other)
        posix = posix_path(other)  # a Windows path in a Python literal would read \U as an escape
        python = shlex.quote(posix_path(sys.executable))  # Windows may have no python3 command
        self.shell(f"{python} - <<'PY'\nopen('{posix}/z.txt', 'a').write('more\\n')\nPY")
        self.git("add", "-A", cwd=other)
        self.assertEqual(self.check(repo=other)[:2], (0, {"z.txt": "own"}))

    @unittest.skipUnless(os.name == "nt", "Windows paths")
    def test_git_bash_drive_folder_naming_another_repository(self):
        other = self.make_repo("other")
        self.write("z.txt", "z\n", other)
        self.commit_all(repo=other)
        drive, rest = os.path.splitdrive(other)
        self.shell(f"echo more >> /{drive[0].lower()}{posix_path(rest)}/z.txt")
        self.git("add", "-A", cwd=other)
        self.assertEqual(self.check(repo=other)[:2], (0, {"z.txt": "own"}))

    @unittest.skipUnless(os.name == "nt", "Windows paths")
    def test_powershell_command_naming_another_repository(self):
        other = self.make_repo("other")
        self.write("z.txt", "z\n", other)
        self.commit_all(repo=other)
        values, number = {"command": f"Add-Content -Path {other}\\z.txt -Value more"}, next(self.ids)
        self.hook("PreToolUse", "PowerShell", values, number)
        self.write("z.txt", "z\nmore\n", other)
        self.hook("PostToolUse", "PowerShell", values, number)
        self.git("add", "-A", cwd=other)
        self.assertEqual(self.check(repo=other)[:2], (0, {"z.txt": "own"}))

    def test_first_commit_of_a_repository(self):
        fresh = self.make_repo("fresh")
        self.write("theirs.txt", "x\n", fresh)
        self.edit("mine.txt", "x\n", fresh)
        self.git("add", "-A", cwd=fresh)
        self.assertEqual(self.check(repo=fresh)[1], {"mine.txt": "own", "theirs.txt": "unseen"})

    def test_parallel_tools_of_one_session(self):
        for event in ("PreToolUse", "PostToolUse"):
            for number, text in ((901, "ONE\ntwo\nthree\nfour\nfive\n"), (902, "ONE\ntwo\nthree\nfour\nFIVE\n")):
                if event == "PostToolUse":
                    self.write("a.txt", text)
                self.hook(event, "Bash", {"command": "true"}, number)
        self.git("add", "-A")
        self.assertEqual(self.check()[0], 0)

    def test_binary_files(self):
        self.shell("printf 'a\\0b' > mine.bin")
        self.write("theirs.bin", "a\0b")
        self.shell("printf 'c\\0d' > theirs.bin")
        self.git("add", "-A")
        self.assertEqual(self.check()[1], {"mine.bin": "own", "theirs.bin": "foreign"})

    def test_no_ledger(self):
        self.write("a.txt", "x\n")
        self.git("add", "-A")
        code, files, _ = self.check("--session", "another")
        self.assertEqual((code, files), (3, {"a.txt": "unchecked"}))

    def test_ledger_is_private_expires_and_skips_ignored_files(self):
        old = os.path.join(self.cache, "ledgers", "old")
        os.makedirs(old)
        os.utime(old, (1, 1))
        self.write(".gitignore", ".env\n")
        self.edit(".env", "TOKEN=abc\n")
        self.edit("a.txt", "x\n")
        self.assertFalse(os.path.exists(old))
        if os.name == "nt":  # Windows keeps no POSIX modes: the folder is private through the user's profile
            return
        for folder, _, names in os.walk(os.path.join(self.cache, "ledgers")):
            self.assertEqual(stat.S_IMODE(os.stat(folder).st_mode), 0o700)
            for name in names:
                path = os.path.join(folder, name)
                self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
                with open(path, encoding="utf-8") as handle:
                    self.assertNotIn("TOKEN=abc", handle.read())

    def test_snapshots_of_refused_tools_expire(self):
        folder = os.path.join(self.cache, "ledgers", SESSION)
        self.write("b.txt", "theirs\n")
        self.hook("PreToolUse", "Bash", {"command": "refused"}, 900)
        for name in ("pending", "blobs"):
            for entry in os.scandir(os.path.join(folder, name)):
                os.utime(entry.path, (1, 1))
        self.shell("true")
        self.assertEqual([os.listdir(os.path.join(folder, name)) for name in ("pending", "blobs")], [[], []])

    def test_hook_never_fails(self):
        for text in ("", "{", "[]", json.dumps({"session_id": "../x", "tool_name": "Bash"})):
            result = self.run_script("commit_guard.py", "hook", stdin=text)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""), text)
        result = self.run_script("commit_guard.py", "hook", stdin="{}", AGORA_GIT_INSTANCE="/nonexistent")
        self.assertEqual((result.returncode, result.stdout), (0, ""))


class GateTest(GuardCase):
    def gate(self):
        return self.run_script("commit_guard.py", "gate", cwd=self.repo)

    def test_repository_without_a_gate(self):
        self.write("AGENTS.md", "# Rules\n\n## Git workflow\n\n- Mention of a commit gate in `prose`.\n")
        self.assertEqual(json.loads(self.gate().stdout), {"gated": False})

    def test_gated_repository(self):
        here = socket.gethostname()
        self.write(
            "AGENTS.md",
            f"# Rules\n\n## Commit gate\n\n- `far` on `elsewhere`\n- `near` on `{here}`\n\n## Other\n\n- `no`\n",
        )
        self.edit("a.txt", "x\n")
        self.git("add", "a.txt")
        data = json.loads(self.gate().stdout)
        self.assertEqual([(o["session"], o["here"]) for o in data["orchestrators"]], [("far", False), ("near", True)])
        self.assertEqual(data["request"]["staged"], ["a.txt"])
        self.assertEqual(data["request"]["foreign_lines"], "ok")
        self.write("b.txt", "x\n")
        self.git("add", "b.txt")
        self.assertEqual(json.loads(self.gate().stdout)["request"]["foreign_lines"], "unseen")


if __name__ == "__main__":
    unittest.main()
