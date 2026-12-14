# agora

Rodrigo Álvarez's personal marketplace of Claude Code plugins and skills.

> [!NOTE]
> The marketplace is being built. `git` has its first skills; the rest of it and `ai` come next. The plan is in [openspec/changes/bootstrap-skill-marketplace/](./openspec/changes/bootstrap-skill-marketplace/tasks.md).

## Install

Check access first; it must print a commit or fail without prompting:

```bash
git -c core.askPass= ls-remote git@github.com:FaradaySTEM/agora.git HEAD
```

Then, inside Claude Code:

```text
/plugin marketplace add git@github.com:FaradaySTEM/agora.git
/plugin install git@agora
```

### Requirements

- Your own SSH key, registered on GitHub with read access to this repository and loaded without a prompt.
- `github.com` in `~/.ssh/known_hosts`.
- A supported Python with current security patches: 3.11.18, 3.12.16, 3.13.18, 3.14.11, 3.15.3 or any newer branch. The scripts refuse anything else with exit code `10`.

`AGORA_ALLOW_PYTHON=1` lets a distribution build with backported fixes run. It is a security exception: record it.

### Machines with a read-only deploy key

Add an alias that pins the key to `~/.ssh/config`:

```text
Host github-agora
  HostName github.com
  User git
  IdentityFile ~/.ssh/<deploy-key>
  IdentitiesOnly yes
```

Then add the marketplace as `git@github-agora:FaradaySTEM/agora.git`.

## Plugins

| Plugin | Owner | Version | Skills |
|--------|-------|---------|--------|
| [`git`](./plugins/git/README.md) | Rodrigo Álvarez | 0.2.0 | `/git:init`, `/git:changelogger`, `/git:changelog`, `/git:commit`, `/git:pr`, `/git:pr-check`, `/git:release`, `/git:license` |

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

Private marketplaces do not update automatically unless you turn it on in `/plugin`. To update by hand:

```bash
claude plugin marketplace update agora
```

```bash
claude plugin update <plugin>@agora
```

An open session keeps the old version until `/reload-plugins` or a new session. Each plugin is installed once on every machine before it can be updated there; otherwise the update fails with «is not installed».

## Team repositories

```bash
claude plugin marketplace add git@github.com:FaradaySTEM/agora.git --scope project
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

See [CONTRIBUTING.md](./CONTRIBUTING.md) and [RELEASING.md](./RELEASING.md). Report a security problem privately to the owner, never in an issue.

<!-- licence:start -->

---

*This project was created by Rodrigo Álvarez (@incognia) and is distributed under the GPLv3 licence. See the LICENSE file for details.*

*Copyright © 2026, Rodrigo Ernesto Álvarez Aguilera. This is free software under the terms of the GNU General Public License v3 or later.*

<!-- licence:end -->
