# agora

Rodrigo Álvarez's personal marketplace of Claude Code plugins and skills.

> [!NOTE]
> The marketplace is being built. Both plugins have all their planned skills; verification is under way. The plan is in [openspec/changes/bootstrap-skill-marketplace/](./openspec/changes/bootstrap-skill-marketplace/tasks.md).

## Install

Inside Claude Code:

```text
/plugin marketplace add FaradaySTEM/agora
/plugin install git@agora
/plugin install ai@agora
```

The repository is public, so no account or key is needed: Claude Code clones it over SSH when your key works with GitHub, and over HTTPS otherwise. To always use HTTPS, set `CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1` or add `https://github.com/FaradaySTEM/agora.git` instead.

### Requirements

- macOS, Linux or Windows; on Windows, Claude Code with Git Bash.
- Git. Each plugin's README lists what else it needs; `git`, for example, works with SSH remotes and needs a key of yours on the forge.
- A supported Python with current security patches: 3.11.18, 3.12.16, 3.13.18, 3.14.11, 3.15.3 or any newer branch. The scripts refuse anything else with exit code `10`.

`AGORA_ALLOW_PYTHON=1` lets a distribution build with backported fixes run. It is a security exception: record it.

### If you are not the owner

The plugins carry the owner's parameters in [`instance.json`](./plugins/git/scripts/instance.json): `/git:changelogger` dates entries in Mexico City time, and `/git:license` names the owner as the copyright holder. `/git:init`, `/git:changelog`, `/git:commit`, `/git:pr`, `/git:pr-check` and `/git:release` work with your own profile and repositories. For a marketplace of your own, fork this one and change that file.

## Plugins

| Plugin | Owner | Version | Skills |
|--------|-------|---------|--------|
| [`git`](./plugins/git/README.md) | Rodrigo Álvarez | 0.2.1 | `/git:init`, `/git:changelogger`, `/git:changelog`, `/git:commit`, `/git:pr`, `/git:pr-check`, `/git:release`, `/git:license` |
| [`ai`](./plugins/ai/README.md) | Rodrigo Álvarez | 0.1.0 | `/ai:init` |

### Two marketplaces with a plugin of the same name

Skills are named after the plugin, so `git@agora` and another marketplace's `git` both claim `/git:commit`. Enable only one of them per repository, in its `.claude/settings.local.json`:

```json
{
  "enabledPlugins": {
    "git@agora": true,
    "git@<other>": false
  }
}
```

## Updates

Claude Code does not update this marketplace automatically unless you turn it on: `/plugin`, **Marketplaces** tab, `agora`. To update by hand:

```bash
claude plugin marketplace update agora
```

```bash
claude plugin update <plugin>@agora
```

An open session keeps the old version until `/reload-plugins` or a new session. Each plugin is installed once on every machine before it can be updated there; otherwise the update fails with «is not installed».

## Team repositories

```bash
claude plugin marketplace add FaradaySTEM/agora --scope project
```

Commit the `.claude/settings.json` it writes: whoever clones and trusts the repository is offered the marketplace.

## Layout

```text
.claude-plugin/marketplace.json     # catalogue: one entry per plugin
plugins/<plugin>/                   # manifest, README, skills, scripts and references
scripts/python_check.py             # the copy every plugin's copy must equal
tests/                              # tests of the shared scripts
openspec/                           # specification and build plan
```

## Contributing and security

See [CONTRIBUTING.md](./CONTRIBUTING.md) and [RELEASING.md](./RELEASING.md). Report a security problem through the [private form](https://github.com/FaradaySTEM/agora/security/advisories/new), never in an issue: only the owner and you can read the report until it is published.

<!-- licence:start -->

---

*This project was created by Rodrigo Álvarez (@incognia) and is distributed under the GPLv3 licence. See the LICENSE file for details.*

*Copyright © 2026, Rodrigo Ernesto Álvarez Aguilera. This is free software under the terms of the GNU General Public License v3 or later.*

<!-- licence:end -->
