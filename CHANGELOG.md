# Changelog

**Note:** All dates are in Mexico City CST (UTC-6).

<!-- markdownlint-disable MD013 MD024 MD022 MD032 -->
## [2026-12-14] - Bootstrap of the agora marketplace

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
