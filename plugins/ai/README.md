# ai

One instructions file per repository for every AI coding agent: `AGENTS.md`, imported by a plain-text `CLAUDE.md`.

| Skill | What it does | Context |
|-------|--------------|---------|
| `/ai:init` | Creates or repairs the import, migrates a repository that only had `CLAUDE.md`, and asks before touching text of your own | inline |

## Install

```text
/plugin install ai@agora
```

The marketplace's [README](../../README.md#install) explains how to add it first. To try it from a local clone, for one session only:

```bash
claude --plugin-dir ./plugins/ai
```

## Requirements

- A supported Python with current security patches, as `python3`: the script refuses anything else with exit code `10`. `AGORA_ALLOW_PYTHON=1` lets a distribution build with backported fixes run; it is a security exception, so record it.
- `git`.

## What it does in each case

| `AGENTS.md` | `CLAUDE.md` | Result |
|-------------|-------------|--------|
| Exists | Missing, empty or with the same text | `CLAUDE.md` is written with the import |
| Exists | Symbolic link to it, also as Windows checks it out | The link is replaced by the import file, in the index too |
| Exists | Already imports it | Nothing changes |
| Exists | Has text of its own | You choose: keep it below the import, move it into `AGENTS.md` or leave it |
| Exists | Link to another file | Nothing changes; you decide |
| Missing, empty or a link to `CLAUDE.md` | Has text | It is renamed to `AGENTS.md`, keeping its history, and the import is written |
| Missing | Missing, or a broken link | Nothing changes, unless you ask for a minimal `AGENTS.md` |

It never commits. It reports `.claude/CLAUDE.md` and `CLAUDE.local.md`, and does not touch them.

## Scripts

Standard library only; `agents_md.py` documents its subcommands, states and exit codes in its header.

| Script | Purpose |
|--------|---------|
| `agents_md.py` | Plans and applies the changes to both files |
| `plugin_version.py` | Warns when an old copy of the plugin is running |

The rule comes from <https://github.com/incognia/rules> (GPLv3).
