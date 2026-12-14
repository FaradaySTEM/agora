# git

Git workflow for personal repositories: identity and SSH key per repository, changelog, and atomic commits.

| Skill | What it does | Context |
|-------|--------------|---------|
| `/git:init [ssh_url] [branch]` | Saves your profile the first time, then sets the repository's identity, SSH key, branch and SSH-only `origin` | inline |
| `/git:changelogger` | Maintains `CHANGELOG.md` with local dates (`CST6`) in the repository's main language; the default here | forked subagent |
| `/git:changelog` | The same with UTC dates, in international English (UK) | forked subagent |
| `/git:commit` | Commits the pending changes as atomic Conventional Commits and pushes them | inline |

The usual order is the changelog skill first and `/git:commit` next: the commit skill stops when `CHANGELOG.md` has no pending change.

## Install

```text
/plugin install git@agora
```

The marketplace's [README](../../README.md#install) explains how to add it first. To try it from a local clone, for one session only:

```bash
claude --plugin-dir ./plugins/git
```

## Requirements

- A supported Python with current security patches, as `python3`: the scripts refuse anything else with exit code `10`. `AGORA_ALLOW_PYTHON=1` lets a distribution build with backported fixes run; it is a security exception, so record it.
- `git`, `ssh` and `ssh-keygen`; on Windows, the ones of Git Bash.
- [Gitleaks](https://github.com/gitleaks/gitleaks) 8.19 or later, for the secret scan (on macOS, `brew install gitleaks`). Without it `/git:commit` still works and says that nothing was scanned.
- The forge's host in `~/.ssh/known_hosts` and a key that loads without a passphrase prompt.

## What it writes

| Where | What |
|-------|------|
| The repository's own Git configuration | `user.name`, `user.email`, `core.sshCommand`, `origin` and the branch; never the global configuration |
| `~/.config/agora/git-profile.json` | Your profile, mode `600`: name, email, language and, per forge, the account and the key's name. `AGORA_GIT_PROFILE` gives another path |
| `~/.ssh/` | Only a new ed25519 key, when you accept creating one |
| `~/.cache/agora-git/ledgers/` | The edit ledger described below, mode `600`. `AGORA_GIT_CACHE` gives another folder |
| The temporary folder | The commit message of each session, deleted after the push |

## Foreign lines

When several sessions work in one folder, a commit can carry someone else's lines. The plugin's hooks run before and after every file tool and shell command and record, line by line, what this session wrote; `/git:commit` refuses a staged hunk that it did not write, unless you accept the file explicitly.

- The hooks never block a tool and print nothing.
- The ledger holds the text of the files the session touched, except the ones Git ignores. It is deleted after seven days without use.
- A shell command is watched in the repository it runs in, those it names, those the session already changed, and all their worktrees, a new one included.
- It starts when the plugin is loaded. A file that no session recorded is reported as unseen, apart from the foreign ones, and `/git:commit` asks whether it goes in.
- A change someone else makes while one of the session's shell commands is running is recorded as the session's.

## Secrets

`/git:commit` runs Gitleaks twice: on the staged changes before each commit, and before the push on every commit that the remote does not have. A finding stops it, and it shows the rule, the file and the line, never the value.

- The rules and exceptions are the repository's own, `.gitleaks.toml` and `.gitleaksignore`, so a CI job that runs Gitleaks agrees with it.
- It covers what goes through the skill. A `git push` made by hand, or by the agent outside the skill, is not scanned: keep the CI job.

## Commit gate

A repository can require the approval of an orchestrating session before each commit, with this section in its `AGENTS.md`:

```markdown
## Commit gate

- `<session name or id>` on `<machine>`
```

Without that section, nothing changes.

## Scripts

Standard library only; each documents its subcommands and exit codes in its header. They print one JSON object, except two that print plain lines for the shell: `commit_trailer.py` and `profile.py values`.

| Script | Purpose |
|--------|---------|
| `profile.py` | The profile, the key checks and the repository's identity |
| `git-init.sh` | Configures a repository from the profile |
| `changelog.py` | Mode, date, insertion and checks of `CHANGELOG.md` |
| `commit_trailer.py` | Co-author trailer and message file of the active session |
| `commit_guard.py` | Edit ledger, foreign lines check and commit gate |
| `secret_scan.py` | Looks for secrets in the staged changes or in the commits to push |
| `plugin_version.py` | Warns when an old copy of the plugin is running |
| `instance.py`, `instance.json` | The marketplace's parameters |

`commit_trailer.py`, the changelog rules and the commit flow are adapted from <https://github.com/incognia/rules> (GPLv3).
