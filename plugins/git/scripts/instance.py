"""Instance data and per-user paths shared by the plugin's entry scripts (not an entry script)."""

import json
import os
import re
from pathlib import Path

import python_check

INSTANCE_FILE = Path(__file__).resolve().parent / "instance.json"

# A full POSIX TZ string: STD and offset, plus DST with both of its rules. Names without an
# offset or with a region (America/Mexico_City) are IANA names, which Git Bash cannot resolve.
_NAME = r"(?:[A-Za-z]{3,}|<[A-Za-z0-9+-]{3,}>)"
_TIME = r"\d{1,3}(?::\d{2}){0,2}"
_RULE = r"(?:M\d{1,2}\.[1-5]\.[0-6]|J?\d{1,3})(?:/[+-]?" + _TIME + ")?"
POSIX_TZ_RE = re.compile(
    "^" + _NAME + r"(?P<offset>[+-]?" + _TIME + ")"
    "(?P<dst>" + _NAME + "(?:[+-]?" + _TIME + ")?," + _RULE + "," + _RULE + ")?$"
)


class InstanceError(ValueError):
    """Invalid instance data; str() is 'ERROR [field] reason'."""

    def __init__(self, field, reason):
        super().__init__(f"ERROR [{field}] {reason}")


def env(name):
    """Value of an environment variable of this marketplace ({ENV_PREFIX}<name>)."""
    return os.environ.get(python_check.ENV_PREFIX + name)


def load():
    """Read instance.json ({ENV_PREFIX}GIT_INSTANCE replaces it, for tests) and validate it."""
    path = Path(env("GIT_INSTANCE") or INSTANCE_FILE)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise InstanceError("instance", f"cannot read {path}: {error}") from None
    if data.get("project_mode") not in ("corporate", "personal"):
        raise InstanceError("project_mode", "must be 'corporate' or 'personal'")
    if data.get("format_mode") not in ("multinational", "regional", None):
        raise InstanceError("format_mode", "must be 'multinational' or 'regional'")
    if data.get("format_mode") == "regional" or data.get("local_tz"):
        check_posix_tz(data.get("local_tz"))
    if data["project_mode"] == "corporate" and not data.get("email_domains"):
        raise InstanceError("email_domains", "a corporate instance needs at least one domain")
    return data


def check_posix_tz(value):
    if not isinstance(value, str) or not POSIX_TZ_RE.match(value):
        raise InstanceError(
            "local_tz",
            f"'{value}' is not a full POSIX time-zone string; use one such as CST6 (no daylight "
            "saving) or IST-2IDT,M3.4.4/26,M10.5.0, never an IANA name",
        )


def marketplace(data):
    return data.get("marketplace") or "marketplace"


def config_dir(data):
    return Path.home() / ".config" / marketplace(data)


def cache_dir(data):
    """Per-user cache of this plugin ({CACHE_DIR}); {ENV_PREFIX}GIT_CACHE replaces it."""
    return Path(env("GIT_CACHE") or Path.home() / ".cache" / f"{marketplace(data)}-git")


def profile_path(data):
    return Path(env("GIT_PROFILE") or config_dir(data) / "git-profile.json")
