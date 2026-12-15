# Tasks

"Origin" paths below are files of the public `rules` repository,
<https://github.com/incognia/rules>, at the tag recorded as `{ORIGIN_REF}`.

Licence of the origin: only `marketplace/` (these specs and the starter kit) is MIT. The other
origin files named below (skills, CoTs, rulesets and scripts such as `scripts/commit_trailer.py`
or `scripts/check-pr.sh`) are GPLv3. An instance whose own licence is GPLv3 may copy and adapt
them; an instance under MIT or another licence uses them only as a description of the behaviour
and writes its own implementation from these specs.

Personal data of the origin: those files serve one person, so some hold that person's values.
Whoever ports one replaces every name, email, account, key name, time zone, `~/rules/` path and
technology of the author's stack with the instance's parameter, and searches the result for them
before committing it. The tasks below name the known cases.

## 1. Parameters

- [x] 1.0 **Project gate:** choose `{PROJECT_MODE}`: `corporate` (company data in every profile: `{COMPANY_FIELDS}`, `{EMAIL_DOMAINS}`, the company's licence and `{TEAMS}`) or `personal` (flat profile, any email the owner has, their own licence). No later task starts until it is recorded
- [x] 1.1 **Format gate:** choose `{FORMAT_MODE}`: `multinational` (UTC, recommended when teams span time zones) or `regional` (for example Mexico: `{LOCAL_TZ}` `CST6`, `{REGION_LANGUAGE}` Spanish Mexican). Commits stay in international English (UK) in both. No later task starts until it is recorded
- [x] 1.2 Fill the parameter table of `design.md` with the instance's values (`{ORIGIN_REF}`, `{ORG}`, `{MARKETPLACE}`, `{GIT_HOST}`, `{EMAIL_DOMAINS}`, languages, `{LOCAL_TZ}`, `{LICENCES}`, `{CONFIG_DIR}`, `{ENV_PREFIX}`, `{PYTHON_MINIMUMS}` and the rest); in `corporate` mode `{LICENCES}` holds exactly one licence
- [x] 1.3 Choose `{PLUGINS}` and delete the delta specs and tasks of the optional plugins the instance leaves out
- [x] 1.4 Check the current Python security releases and set `{PYTHON_MINIMUMS}` from them, never from this table's example
- [x] 1.5 Run `openspec validate --strict` on the instantiated change

## 2. Repository skeleton

- [x] 2.0 Create a new, dedicated repository for the marketplace on `{GIT_HOST}` (every later task runs there, never in the origin `rules` repository or in the reference instance's repository) and set the maintainer's identity and SSH remote, until `/git:init` exists, with the origin's `.agents/skills/git-init/SKILL.md`, `cot/git_init.md`, `rulesets/GIT.md` and `scripts/git-init-context.sh` (the script hard-codes the author's name, two emails, forge accounts and default keys for its personal and corporate contexts: replace them all with the maintainer's own)
- [x] 2.1 Copy into it the origin's starter kit (`marketplace/kit/`, MIT like all of `marketplace/`, so a corporate instance can use it; `marketplace/kit/README.md` explains it): `kit/skeleton/` as the repository root (`.claude-plugin/marketplace.json`, the example plugin with the inline skill `hello`, the forked skill `report`, `scripts/` and `references/`, `scripts/python_check.py`, `tests/`, `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`, `RELEASING.md`, `README.md` and `.gitignore`), then remove or rename the example plugin. Only `kit/skeleton/` is copied as is; `kit/templates/` and `kit/ci/` are taken piece by piece in tasks 2.7, 4.4 and 10.2
- [x] 2.2 Add `LICENSE` (the first of `{LICENCES}`, `{LICENCE_HOLDER}`; the kit ships none, because it depends on the instance) and check that the kit's `.gitignore` excludes environment files, keys, Python caches, editor files and the generated catalogue output
- [x] 2.3 Adapt the kit's `.claude-plugin/marketplace.json`: `name` `{MARKETPLACE}`, the multilingual description and `owner`; keep the example plugin's entry until the first real plugin replaces it (task 4.1)
- [x] 2.4 Fill the placeholders of the kit's `AGENTS.md` (what the repository is, plugin rules, languages, Git workflow, parameters) and keep its `CLAUDE.md` holding only `@AGENTS.md`
- [x] 2.5 Adapt the kit's `CONTRIBUTING.md` and `RELEASING.md`: layout, manifest fields, description languages, version rule, validation commands, documentation languages, Git workflow, review and security
- [x] 2.6 Complete the kit's `README.md` in `{DOC_LANGUAGE}`: installation, access check, updates, team-repository scope, plugin table, layout, contributing and security; then one `README.<lang>.md` per `{DOC_TRANSLATIONS}` with the same structure
- [x] 2.7 Create `TODO.md` (the kit ships none), and `CHANGELOG.md` from the kit's `templates/CHANGELOG.multinational.md` or `templates/CHANGELOG.regional.md`, as `{FORMAT_MODE}` declares (UTC or `{LOCAL_TZ}`)
- [x] 2.8 Run `claude plugin validate .`

## 3. Shared rules

- [x] 3.1 Adapt the kit's `scripts/python_check.py`: minimums per branch from task 1.4, exit code `10`, fix-it message (with the macOS system-Python case), `{ENV_PREFIX}ALLOW_PYTHON` escape hatch, importable by old interpreters; keep its `tests/` passing
- [ ] 3.2 Test it on an end-of-life interpreter, on each supported branch below and at its minimum, and on a newer branch
- [x] 3.3 Document in `AGENTS.md` and `CONTRIBUTING.md` the rules of `cross-cutting-rules`: secrets, conversation language, README synchronisation, non-interactive commands, confirmation before outward actions

## 4. `git` plugin

- [x] 4.1 Create `plugins/git/` with `plugin.json` (`0.1.0`), `README.md` and a copy of `python_check.py`; register it in the catalogue
- [x] 4.2 Write `scripts/profile.py`: `detect`, `save`, `show`, `verify` (exit `0`, `1`, `2`), `keygen` and `open-keys-page`, with the profile shape of `{PROJECT_MODE}` (company fields and email allow-list only in `corporate`), one key per forge host, the identities-only key check on each host, ed25519 for every generated key and a non-blocking recommendation for RSA, ECDSA or DSA keys
- [x] 4.3 Write `scripts/git-init.sh` (repository-level identity, `core.sshCommand`, branch, SSH-only `origin`) and the `/git:init` skill with its two-step form, the key check against the target remote's host, key creation and registration guide
- [x] 4.4 Write the plugin's instance data file (`scripts/instance.json`, from the kit's `templates/instance.corporate.json` or `templates/instance.personal.json`, with the keys `project_mode`, `org`, `org_namespaces` (`{ORG_NAMESPACES}`, for `/git:license`), `forge_host` (`{GIT_HOST_DOMAIN}`, the forge of the profile's main key), `licence_holder`, `licences` (SPDX list, first one the default), `licence_footer_language` (`{LICENCE_FOOTER_LANGUAGE}`), `email_domains`, `company_fields`, `format_mode`, `local_tz` and `region_language`) that the profile, licence and changelog skills read
- [x] 4.5 Write the `/git:changelog` skill (UTC, international English (UK), deterministic modes, insert-only edits, forked context, format gate in create mode)
- [x] 4.6 Write the `/git:changelogger` skill (`TZ={LOCAL_TZ}` as a POSIX string, repository language, format gate in create mode) and the language reference it reads as `${CLAUDE_PLUGIN_ROOT}/references/<file>.md`, starting from the origin's `.agents/skills/changelogger/SKILL.md`, `cot/changelog.md`, the changelog section of `rulesets/COMMITTING.md` and `rulesets/LINGUISTICS.md` (which already prescribes `TZ=CST6`)
- [x] 4.7 Test `/git:changelogger` in Git Bash on Windows between 18:00 and 23:59 local time: the entry keeps the local date
- [x] 4.8 Write `scripts/commit_trailer.py` (four agents, active session only, and `--message-file` printing `<tmp>/<tool>-<session-id>-commit.txt`), starting from the origin's `scripts/commit_trailer.py`; no separate message-file script
- [x] 4.9 Write the `/git:commit` skill, inline (never `context: fork`), from the origin's `.agents/skills/commit/SKILL.md` and `cot/committing.md`: identity check, changelog gate, atomic plan, message file from the trailer helper or `mktemp` outside an agent session, message checked against the staged diff, push and clean-up
- [x] 4.9b Write `scripts/commit_guard.py` (`hook`, `check`, `gate`) with the plugin's `hooks/hooks.json` (before and after every file tool and shell command; always exit 0) and its tests: a private per-session ledger of edits, the foreign lines check that `/git:commit` runs before every commit, and the optional commit gate declared in `AGENTS.md`
- [x] 4.9c Write `scripts/plugin_version.py`, called by every entry script of the plugin: a warning on stderr when the script runs from a cached copy that is not the installed one, silent when the record is missing; and tell the commit and changelog skills to call scripts only through the paths loaded in the current turn
- [x] 4.9d Extend `scripts/commit_guard.py`, with tests: watch the repositories the session already changed and every worktree of the watched ones, take a worktree created by the command as starting clean, and report a file that no session recorded as `unseen` (exit `4`), apart from the foreign ones
- [x] 4.9e Write `scripts/secret_scan.py` (`staged`, `push`; exit `3` when nothing was scanned), with tests, and call it from `/git:commit` before every commit and before the push, with the same rules and exceptions as the CI job
- [x] 4.10 Write `scripts/forge.py` (`info`, `normalise`; exit `3` on an unknown host) and the `/git:pr` skill (pull requests on GitHub, merge requests on GitLab)
- [x] 4.11 Write `scripts/release.py` (`check`), with tests, and the `/git:release` skill: version format, preconditions, tag history, SemVer check, annotated tag, notes from the changelog, fork safety
- [x] 4.12 Write `scripts/license.py` (`plan`, `apply`, markers, approval exit codes, the choice among `{LICENCES}`) and the `/git:license` skill with the `{ORG_NAMESPACES}` check, from the origin's `.agents/skills/licensing/SKILL.md`, `cot/licensing.md`, `rulesets/LICENSING.md` and `rulesets/ATTRIBUTION.md`
- [x] 4.12b Write `scripts/check_pr.sh` and the `/git:pr-check` skill from the origin's `scripts/check-pr.sh`, `rulesets/PR_CHECK.md` and `cot/pr_check.md`, with its tests; the origin's check for future changelog dates fixes Mexico City time (`TZ=CST6` and its messages): use UTC or `{LOCAL_TZ}`, as `{FORMAT_MODE}` declares. Document the CI job that runs it from a pinned marketplace version
- [x] 4.13 Validate the plugin, update the README table and its translations, and record the release in `CHANGELOG.md`
- [x] 4.14 Commit the marketplace with its own changelog skill (the one of its `{FORMAT_MODE}`) and `/git:commit`, the first commit included, loading the plugin from its local folder (`claude --plugin-dir ./plugins/git`) until it is installed

## 5. `ai` plugin

- [x] 5.1 Create `plugins/ai/` with its manifest, README and the `/ai:init` skill (create, replace a link, ask on own content, migrate, idempotent, no commit)
- [x] 5.2 Test it on each case of its decision table, including a link checked out on Windows

<!-- Sections 6 to 9 (sdd, llm, security, provision) were removed: agora does not include those plugins yet. -->

## 10. CI and catalogue

- [x] 10.1 Add a CI job that compares every copy of `python_check.py` with `scripts/python_check.py`
- [ ] 10.2 Starting from the kit's `ci/gitlab-ci.yaml` or `ci/github.yaml` (by `{GIT_HOST}`), add a CI job that runs `claude plugin validate` on the marketplace and every plugin on each merge or pull request, on a glibc slim image with an explicit version
- [x] 10.3 If `{CATALOGUE}` is enabled, write `scripts/build_catalogue.py` and a job that publishes the page from the default branch on an isolated runner (not applicable: `{CATALOGUE}` is `no`)
- [x] 10.4 Turn off the forge's shared fallback runners if the instance's policy requires its own, and put tags on every job (not applicable: no policy asks for runners of one's own, and GitHub's are used)

## 11. Verification

- [ ] 11.1 Install every plugin from scratch, one by one, on a clean machine without an SSH key, following only the README; then check that `claude plugin update` works there
- [ ] 11.2 Run `/git:init`, `/git:changelog`, `/git:commit`, `/git:pr` and `/git:release` on a real repository of each forge, a fork included, checking nothing lands upstream
- [ ] 11.3 Run the Git workflow with one member per team and conversation language
- [x] 11.4 Have a native speaker review each README translation (not applicable: there are no README translations)
- [x] 11.5 Add `CODEOWNERS` once a second team publishes a plugin (not applicable: a `personal` instance has one owner)
- [ ] 11.6 Record open items in `TODO.md` and archive this change
