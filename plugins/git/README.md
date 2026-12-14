# git

Git workflow for personal repositories: identity and SSH key per repository, changelog, atomic commits, pull and merge requests, releases and licences.

| Skill | What it does | Context |
|-------|--------------|---------|
| `/git:init [ssh_url] [branch]` | Saves your profile the first time, then sets the repository's identity, SSH key, branch and SSH-only `origin` | inline |
| `/git:changelogger` | Maintains `CHANGELOG.md` with local dates (`CST6`) in the repository's main language; the default here | forked subagent |
| `/git:changelog` | The same with UTC dates, in international English (UK) | forked subagent |
| `/git:commit` | Commits the pending changes as atomic Conventional Commits and pushes them | inline |
| `/git:pr [target] [draft] [@reviewer ...]` | Opens a pull request on GitHub or a merge request on GitLab from the current branch, after you approve the draft | inline |
| `/git:pr-check [base]` | Checks the commits of a request against the conventions and changes nothing | inline |
| `/git:release vX.Y.Z` | Checks the repository and the version, then publishes the annotated tag and the release you approved | inline |
| `/git:license [licence] [en\|es]` | Writes `LICENSE` and the licence footer of every README | inline |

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
- [`gh`](https://cli.github.com/) for GitHub or [`glab`](https://gitlab.com/gitlab-org/cli) for GitLab, logged in, for `/git:pr` and `/git:release`.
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

`/git:commit` runs Gitleaks twice: on the staged changes before each commit, and before the push on every commit that the remote does not have. `/git:pr` and `/git:release` run the second one before they publish. A finding stops it, and it shows the rule, the file and the line, never the value.

- The rules and exceptions are the repository's own, `.gitleaks.toml` and `.gitleaksignore`, so a CI job that runs Gitleaks agrees with it.
- It covers what goes through the skill. A `git push` made by hand, or by the agent outside the skill, is not scanned: keep the CI job.

## Commit gate

A repository can require the approval of an orchestrating session before each commit, with this section in its `AGENTS.md`:

```markdown
## Commit gate

- `<session name or id>` on `<machine>`
```

Without that section, nothing changes.

## Requests and releases

- The platform and the project come from `origin`, and every `gh` and `glab` command names the project: inside a fork, `gh` would otherwise pick the original repository.
- Reviewers come from the arguments, a reviewers section of the repository's `AGENTS.md` or its `CODEOWNERS`; with none, the skill asks.
- No skill merges, approves or closes a request, nor deletes or moves a published tag.

## Licence

- `/git:license` keeps the licence of a repository when it is `GPL-3.0-or-later` or `MIT`, and asks otherwise.
- The footer lives between `<!-- licence:start -->` and `<!-- licence:end -->`, in Spanish unless you ask for `en`. Nothing outside the markers changes, except earlier credit lines that you approve moving.
- It works in the repositories of the marketplace's owner; in any other, it writes only after you confirm that the repository is theirs.

## Request check in CI

`scripts/check_pr.sh` needs only bash and Git, so a repository can run the same check on every request. Pin the marketplace to a full commit, and pass the title and the description through the environment, never inside the script's text:

```yaml
name: Request check

on:
  pull_request:
    types: [opened, edited, reopened, synchronize]

permissions:
  contents: read

jobs:
  conventions:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0
          ref: ${{ github.event.pull_request.head.sha }}
      - uses: actions/checkout@v7
        with:
          repository: FaradaySTEM/agora
          ref: <full commit SHA>
          path: .agora
          persist-credentials: false
      - env:
          BASE_REF: ${{ github.event.pull_request.base.ref }}
          TITLE: ${{ github.event.pull_request.title }}
          BODY: ${{ github.event.pull_request.body }}
        run: |
          printf '%s\n' "$BODY" > "$RUNNER_TEMP/body.md"
          bash .agora/plugins/git/scripts/check_pr.sh --base "origin/$BASE_REF" --title "$TITLE" --body-file "$RUNNER_TEMP/body.md"
```

On GitLab, use a job for merge request pipelines with `GIT_DEPTH: 0`, `$CI_MERGE_REQUEST_DIFF_BASE_SHA` as the base, and `$CI_MERGE_REQUEST_TITLE` and `$CI_MERGE_REQUEST_DESCRIPTION`. The job must be able to read this marketplace. The settings of `.github/pr-check.conf` are in the script's header.

## Scripts

Standard library only; each documents its subcommands and exit codes in its header. They print one JSON object, except `commit_trailer.py` and `profile.py values`, which print plain lines for the shell, and `check_pr.sh`, which prints one line per check.

| Script | Purpose |
|--------|---------|
| `profile.py` | The profile, the key checks and the repository's identity |
| `git-init.sh` | Configures a repository from the profile |
| `changelog.py` | Mode, date, insertion and checks of `CHANGELOG.md` |
| `commit_trailer.py` | Co-author trailer and message file of the active session |
| `commit_guard.py` | Edit ledger, foreign lines check and commit gate |
| `secret_scan.py` | Looks for secrets in the staged changes or in the commits to push |
| `forge.py` | Platform, project, branches and fork status, from `origin` |
| `release.py` | Everything a release needs before it is published |
| `license.py` | Plans and writes `LICENSE` and the footers |
| `check_pr.sh` | Conventions of the commits, title and description of a request |
| `plugin_version.py` | Warns when an old copy of the plugin is running |
| `instance.py`, `instance.json` | The marketplace's parameters |

`commit_trailer.py`, `check_pr.sh`, the changelog rules and the commit, request, release and licence flows are adapted from <https://github.com/incognia/rules> (GPLv3).
