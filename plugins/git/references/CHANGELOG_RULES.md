# Rules for changelog entries

Read by `/git:changelog` and `/git:changelogger`. The script computes the date, picks the mode, edits the file and checks the edit; these rules are about what you write.

## Cover every change

1. Read the full diff of every file that `git status` lists: `git --no-pager diff`, `git --no-pager diff --cached` and the content of each untracked file. A listed file has changes: never call it unchanged without reading its diff.
2. Group the hunks by purpose. One group is one atomic commit and one bullet, and the bullet describes everything in its group.
3. When one file mixes groups, do not stop or ask: write one bullet per group and report which hunks of that file go with each bullet, so `/git:commit` stages them separately.
4. Follow the arguments when they ask for another grouping, for example a single commit.
5. Leave out what no commit will carry, such as empty folders.

## Write the bullets

- Format: `- type: description`, one line or with continuation lines indented by two spaces. A scope is allowed: `- feat(git): …`.
- Types: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`, `revert`.
- A change to a skill, or to a file an agent follows, is never `docs`: it is `feat` for new behaviour, `fix` for a correction and `refactor` for a reshuffle. Use `docs` only when nothing the agent does changes.
- Order: the commits go from the bottom bullet to the top one. The bullet of the last commit, the one that carries `CHANGELOG.md`, goes first in the file you send.
- Before adding a bullet, look at today's block (`today.bullets` in the state): if one already covers the same change, do not add another. With nothing new to record, change nothing and say so.
- No emojis, no `###` headings, no unreleased section. Never write the changelog's own maintenance as a change.

## Title of the day

- A new block needs a short title in sentence case that names the day's changes.
- An existing title stays. When it no longer covers the whole block, say so in the report and propose one for all of it.
- Replace it only on an explicit order, `retitle: <title>` (or `retitular: <título>`) in the arguments, and only today's: never a date or another block's heading.

## The repository's Git policy

Read once the Git or commit section of the repository's `AGENTS.md` (or `CLAUDE.md`). Branches, requests, direct pushes and who authorises a series of commits are decided there: do not warn, recommend another flow or ask about what it settles. Mention it only when a change contradicts a rule written there, and quote the rule.

## Report

Tell the main session, briefly:

- the date, the mode and the bullets added, or that nothing changed;
- per file, its groups and the bullet that covers each one, with the hunks of every file that mixes groups;
- the commits in order, from the bottom bullet to the top one;
- the title you propose, if today's no longer fits, and any `warnings` of the state;
- inconsistencies seen in older blocks, which you never correct.
