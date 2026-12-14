#!/usr/bin/env python3
"""Warn when a script runs from a cached plugin copy that is not the installed one.

Every entry script calls warn() right after python_check.require(). It writes one line on
standard error and never stops the script. It stays silent when the plugin runs from a
local folder (--plugin-dir) or when the agent tool keeps no installation record.

Run directly, it prints one JSON object with what it found.

Exit codes: 0 = always, 10 = unsupported Python.
"""

import python_check

if __name__ == "__main__":
    python_check.require()

import json  # noqa: E402
import os  # noqa: E402
import sys  # noqa: E402

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _same(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def status(root=PLUGIN_ROOT, config=None):
    """Return {'state': 'local' | 'unknown' | 'installed' | 'stale', ...}."""
    config = config or os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    plugins = os.path.join(config, "plugins")
    cache = os.path.realpath(os.path.join(plugins, "cache"))
    relative = os.path.relpath(os.path.realpath(root), cache).split(os.sep)
    # A cached copy lives in cache/<marketplace>/<plugin>/<version>.
    if relative[0] == os.pardir or len(relative) < 3:
        return {"state": "local", "root": root}
    marketplace, plugin = relative[0], relative[1]
    try:
        with open(os.path.join(plugins, "installed_plugins.json"), encoding="utf-8") as handle:
            entries = json.load(handle)["plugins"][f"{plugin}@{marketplace}"]
        installed = [entry for entry in entries if entry.get("installPath")]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"state": "unknown", "root": root}
    if not installed:
        return {"state": "unknown", "root": root}
    if any(_same(entry["installPath"], root) for entry in installed):
        return {"state": "installed", "root": root}
    return {
        "state": "stale",
        "root": root,
        "running": relative[2],
        "installed": sorted({str(entry.get("version")) for entry in installed}),
    }


def warn():
    """Write the warning, if any. Nothing here may ever break the calling script."""
    try:
        found = status()
        if found["state"] == "stale":
            sys.stderr.write(
                "WARNING [plugin] this is version %s of the plugin, but %s is installed: "
                "run /reload-plugins or open a new session.\n" % (found["running"], ", ".join(found["installed"]))
            )
    except Exception:  # noqa: BLE001
        pass


if __name__ == "__main__":
    print(json.dumps(status()))
