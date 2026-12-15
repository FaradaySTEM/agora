# Changelog

**Note:** All dates are in Mexico City CST (UTC-6).

<!-- markdownlint-disable MD013 MD024 MD022 MD032 -->
## [2026-12-14] - Bootstrap of the agora marketplace

- docs: require that skills, hooks and scripts work the same on macOS, Linux and Windows (Git Bash) in `AGENTS.md` and a new requirement of the `cross-cutting-rules` spec, list the supported systems in the root `README.md`, and tick tasks 4.7, 5.2, 10.3, 10.4, 11.4 and 11.5 of the `bootstrap-skill-marketplace` change
- feat(git): release `git` 0.2.1 with its Windows fixes, and show the new version in the root `README.md`
- fix(git): make the scripts behave the same on Windows: forward slashes in the key path and the message file path, LF in the written licence, Git Bash and PowerShell drive paths in the commit guard and the Windows locale names in the profile language, with tests that skip the shell-script fakes there
- ci: run the workflow jobs on `ubuntu-26.04` instead of `ubuntu-latest`
- docs: list the `ai` plugin in the root `README.md`, say that both plugins have all their planned skills, point security reports to the private advisory form, and tick tasks 4.13 and 5.1 of the `bootstrap-skill-marketplace` change
- test: add `test_ai_init.py`, one test for each row of the decision table of `agents_md.py`
- feat(ai): add the `ai` plugin with its manifest, `README.md`, `agents_md.py`, `plugin_version.py` and the `/ai:init` skill, which leaves `AGENTS.md` imported by a plain-text `CLAUDE.md`, and register it in the catalogue
- docs: make the marketplace public in the root `README.md`, `AGENTS.md`, `CONTRIBUTING.md` and `RELEASING.md` (install with `FaradaySTEM/agora`, no key needed, nothing sensitive in the history), list the new skills, and tick tasks 4.3 and 4.10 to 4.12b of the `bootstrap-skill-marketplace` change with its revised proposal, design and specs
- feat(git): release `git` 0.2.0: document the new skills in its `README.md`, widen the plugin and catalogue descriptions and tags
- feat(git): add `check_pr.sh` and the `/git:pr-check` skill, with tests, to report what would get a pull or merge request rejected
- feat(git): add `license.py`, the `/git:license` skill and the `GPL-3.0-or-later` and `MIT` texts, with tests, to apply the licence file and the credit footer
- feat(git): add `release.py` and the `/git:release` skill for semantic releases with an annotated tag and notes from the changelog
- feat(git): add `forge.py`, with tests, and the `/git:pr` skill to open pull requests on GitHub and merge requests on GitLab
- ci: install Gitleaks once, from shared `GITLEAKS_VERSION` and `GITLEAKS_SHA256` variables, so that the script tests and the history scan use the same checksum-verified binary
- docs: tick tasks 2.7, 4.14 and 10.1 of the `bootstrap-skill-marketplace` change as done
- ci: drop the unproven-validation note from the workflow and close its `TODO.md` item now that `claude plugin validate` has run unauthenticated on GitHub's runners
- ci: add the GitHub Actions workflow that validates the catalogue and every plugin and runs the script tests
- feat(git): add the `/git:commit` skill with `commit_trailer.py`, `commit_guard.py` and `secret_scan.py` for atomic commits behind the changelog gate, and the commit hooks
- feat(git): add the `/git:changelog` and `/git:changelogger` skills with `changelog.py`, `CHANGELOG_RULES.md` and `LINGUISTICS.md`
- feat(git): add `profile.py`, `git-init.sh` and the `/git:init` skill for per-user identity and SSH keys
- feat(git): add the `git` plugin manifest, `README.md`, instance data and version check, and register it in the catalogue
- test: add the shared `python_check.py` interpreter guard with its tests
- chore: add the repository skeleton: catalogue, `LICENSE`, `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`, `RELEASING.md`, `README.md`, `TODO.md` and `.gitignore`
- docs: add the OpenSpec change `bootstrap-skill-marketplace` with its proposal, design, specs and tasks
