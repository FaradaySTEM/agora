#!/usr/bin/env python3
"""Per-user Git profile: detect candidates, save, show, verify, and manage SSH keys.

The profile is {CONFIG_DIR}/git-profile.json (or the path in {ENV_PREFIX}GIT_PROFILE), mode
600, and this script is its only reader and writer:

    {"name": ..., "email": ..., "language": ...,
     "forges": {"<host>": {"user": ..., "key": ..., "key_dir": "~/.ssh",
                           "ssh_user": "git", "port": 22}}}

A corporate instance adds its company fields. Prints one JSON object on standard output and
errors on standard error, one 'ERROR [field] reason' line per invalid field. Only public keys
are ever printed.

Subcommands:
    detect [--host H | --url U]      candidates for the form; with a host, each local key is
                                     offered alone to it and reported with its account
    save [--file F]                  merge the JSON of F (default: standard input) into the
                                     profile, validate it, check every changed key and write it
    show                             the profile and a one-line summary
    verify [--keys]                  validate the profile; --keys also checks every key online
    check-key --key K (--host H | --url U) [--user NAME]
                                     offer one key alone and report the account it belongs to
    keygen --name N --host H [--email E]
                                     create an ed25519 key; refuses existing names
    open-keys-page --host H [--platform github|gitlab] [--print-only]
                                     open the page where the forge registers SSH keys
    values --url U                   name, email and key path for git-init.sh, one per line
    check-repo [--repo DIR]          compare a repository's identity with the profile

Exit codes: 0 = ok, 1 = no profile, 2 = invalid profile or argument (ERROR [field] reason),
3 = the key does not authenticate as declared, or the repository does not match the profile,
10 = unsupported Python.
"""

import python_check

python_check.require()

import plugin_version  # noqa: E402

plugin_version.warn()

import argparse  # noqa: E402
import json  # noqa: E402
import locale  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import shlex  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
import unicodedata  # noqa: E402
import webbrowser  # noqa: E402
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
from pathlib import Path  # noqa: E402

import instance  # noqa: E402

EXIT_OK, EXIT_MISSING, EXIT_INVALID, EXIT_MISMATCH = 0, 1, 2, 3

EMAIL_RE = re.compile(r"^[^@\s<>\"']+@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9-]+)+$")
HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?$")
KEY_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]*$")
SSH_URL_RE = re.compile(r"^ssh://(?:(?P<user>[^@/]+)@)?(?P<host>[^:/]+)(?::(?P<port>\d+))?/(?P<path>.+)$")
SCP_URL_RE = re.compile(r"^(?:(?P<user>[^@/:]+)@)?(?P<host>[^:/]+):(?!//)(?P<path>.+)$")
HTTPS_URL_RE = re.compile(r"^https?://(?:[^@/]+@)?(?P<host>[^:/]+)(?::\d+)?/(?P<path>.+)$")

# Order matters: Gitea and Forgejo greet with "Hi there, <user>!", GitHub with "Hi <user>!".
GREETINGS = (
    ("gitea", re.compile(r"Hi there, ([^!\s]+)!")),
    ("github", re.compile(r"Hi ([^!\s]+)!")),
    ("gitlab", re.compile(r"Welcome to GitLab, @([^!\s]+)!")),
)


class FieldError(ValueError):
    def __init__(self, field, reason, code=EXIT_INVALID):
        super().__init__(f"ERROR [{field}] {reason}")
        self.code = code


def run(command, timeout=30, **kwargs):
    return subprocess.run(
        command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, **kwargs
    )


def git(*args, cwd=None):
    """Output of a Git command, or None when it fails."""
    try:
        result = run(["git", "--no-pager", *args], cwd=cwd)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


# ---------------------------------------------------------------- URLs and keys


def parse_url(url):
    """Return {'user', 'host', 'port'} of an SSH remote URL."""
    match = SSH_URL_RE.match(url) or (None if "://" in url else SCP_URL_RE.match(url))
    if not match:
        https = HTTPS_URL_RE.match(url)
        if https:
            raise FieldError("url", f"HTTPS remote; its SSH form is git@{https['host']}:{https['path']}")
        raise FieldError("url", f"not an SSH remote URL: {url}")
    parts = match.groupdict()
    if not HOST_RE.match(parts["host"]):
        raise FieldError("url", f"invalid host in {url}")
    return {"user": parts["user"] or "git", "host": parts["host"].lower(), "port": int(parts.get("port") or 22)}


def key_path(forge):
    return Path(os.path.expanduser(forge.get("key_dir") or "~/.ssh")) / forge["key"]


def key_type(path):
    """ED25519, RSA, ECDSA or DSA, read from the public half when there is one."""
    public = Path(f"{path}.pub")
    try:
        result = run(["ssh-keygen", "-l", "-f", str(public if public.is_file() else path)])
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(r"\(([A-Z0-9-]+)\)\s*$", result.stdout)
    return match.group(1) if match else None


def needs_passphrase(path):
    try:
        return run(["ssh-keygen", "-y", "-P", "", "-f", str(path)]).returncode != 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def check_key(path, host, ssh_user="git", port=22):
    """Offer one key alone to a forge, without the SSH configuration or the agent.

    With either of them, another key that also authenticates would hide one that does not.
    """
    report = {"key": str(path), "host": host, "type": None, "account": None, "forge": None}
    if not Path(path).is_file():
        return {**report, "status": "missing", "detail": "the private key does not exist"}
    report["type"] = key_type(path)
    if report["type"] and report["type"] != "ED25519":
        report["recommendation"] = "replace it with an ed25519 key when convenient; the old key stays on disk"
    if needs_passphrase(path):
        return {**report, "status": "passphrase", "detail": "the key does not load without a passphrase prompt"}
    command = ["ssh", "-F", "none", "-i", str(path), "-p", str(port)]
    for option in (
        "IdentitiesOnly=yes",
        "IdentityAgent=none",
        "BatchMode=yes",
        "StrictHostKeyChecking=yes",
        "ConnectTimeout=15",
    ):
        command += ["-o", option]
    try:
        result = run([*command, "-T", f"{ssh_user}@{host}"], stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return {**report, "status": "unreachable", "detail": "the connection timed out"}
    except OSError as error:
        return {**report, "status": "unreachable", "detail": str(error)}
    text = result.stdout + result.stderr
    for forge, pattern in GREETINGS:
        match = pattern.search(text)
        if match:
            report["forge"] = forge
            if "/" in match.group(1):
                return {**report, "status": "deploy_key", "detail": f"deploy key of {match.group(1)}, not an account"}
            return {**report, "status": "ok", "account": match.group(1)}
    if "Host key verification failed" in text:
        return {**report, "status": "host_unknown", "detail": f"{host} is not in known_hosts, or its key changed"}
    if "Permission denied" in text:
        return {**report, "status": "denied", "detail": "the forge does not know this key"}
    return {**report, "status": "unreachable", "detail": (text.strip().splitlines() or ["no answer"])[-1]}


def expect_account(report, user):
    """Turn a key report into an error unless it authenticates as the declared forge user."""
    if report["status"] == "ok" and report["account"].lower() == user.lower():
        return
    if report["status"] == "ok":
        reason = f"the key belongs to '{report['account']}', not to '{user}'"
    else:
        reason = report["detail"]
    raise FieldError("key", f"{report['host']}: {reason}", EXIT_MISMATCH)


def local_keys():
    folder = Path.home() / ".ssh"
    if not folder.is_dir():
        return []
    return [p.with_suffix("") for p in sorted(folder.glob("*.pub")) if p.with_suffix("").is_file()]


# ---------------------------------------------------------------- profile


def load_profile(data):
    path = instance.profile_path(data)
    if not path.is_file():
        return None
    try:
        profile = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise FieldError("profile", f"cannot read {path}: {error}") from None
    if not isinstance(profile, dict):
        raise FieldError("profile", f"{path} does not hold a JSON object")
    return profile


def clean_text(value):
    return isinstance(value, str) and bool(value.strip()) and not re.search(r"[\x00-\x1f<>]", value)


def check_email(email, data):
    """Reason why an email is not valid for this instance, or None."""
    if not isinstance(email, str) or not EMAIL_RE.match(email):
        return "not an email address"
    domains = data.get("email_domains") or []
    if data["project_mode"] == "corporate" and email.rsplit("@", 1)[1].lower() not in [d.lower() for d in domains]:
        return f"must be in {', '.join(domains)}"
    return None


def validate(profile, data):
    """Return the list of 'ERROR [field] reason' lines of a profile."""
    errors = []

    def fail(field, reason):
        errors.append(f"ERROR [{field}] {reason}")

    if not clean_text(profile.get("name")):
        fail("name", "the full name is missing or has invalid characters")
    reason = check_email(profile.get("email"), data)
    if reason:
        fail("email", reason)
    languages = data.get("conversation_languages") or ["en"]
    if profile.get("language") not in languages:
        fail("language", f"must be one of {', '.join(languages)}")
    if data["project_mode"] == "corporate":
        for field in data.get("company_fields") or []:
            value = profile.get(field)
            if not isinstance(value, str) or not value.strip():
                fail(field, "is missing")
    forges = profile.get("forges")
    if not isinstance(forges, dict) or not forges:
        fail("forges", f"no forge recorded; start with {data.get('forge_host')}")
        return errors
    for host, forge in forges.items():
        if not HOST_RE.match(host) or not isinstance(forge, dict):
            fail("forges", f"invalid entry '{host}'")
            continue
        if not clean_text(forge.get("user")) or re.search(r"\s", forge["user"]):
            fail("user", f"{host}: the forge user is missing or invalid")
        port = forge.get("port", 22)
        if not isinstance(port, int) or isinstance(port, bool) or not 0 < port < 65536:
            fail("port", f"{host}: invalid port")
        if not isinstance(forge.get("key"), str) or not KEY_NAME_RE.match(forge["key"]):
            fail("key", f"{host}: the key name is missing or invalid")
        elif not key_path(forge).is_file():
            fail("key", f"{host}: {key_path(forge)} does not exist")
    return errors


def summary(profile):
    forges = "; ".join(f"{host}: {forge['user']} ({key_path(forge)})" for host, forge in profile["forges"].items())
    return f"{profile['name']} <{profile['email']}> | {profile['language']} | {forges}"


def require_profile(data):
    profile = load_profile(data)
    if profile is None:
        raise FieldError("profile", f"no profile at {instance.profile_path(data)}; run /git:init", EXIT_MISSING)
    errors = validate(profile, data)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        raise SystemExit(EXIT_INVALID)
    return profile


def write_private(path, text):
    """Write a file atomically with mode 600 in a folder with mode 700."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".profile-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.unlink(temporary)
        raise


# ---------------------------------------------------------------- candidates


def os_full_name():
    if sys.platform == "darwin":
        try:
            return run(["id", "-F"]).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            return ""
    try:
        import pwd

        return pwd.getpwuid(os.getuid()).pw_gecos.split(",")[0].strip()
    except (ImportError, AttributeError, KeyError):
        return ""


def unique(values):
    return list(dict.fromkeys(v for v in values if v))


def ascii_words(name):
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.findall(r"[a-z]+", plain.lower())


def suggested_emails(names, data):
    """Addresses built from the name, only in a corporate instance and its first domain."""
    if data["project_mode"] != "corporate":
        return []
    found = []
    for name in names:
        words = ascii_words(name)
        if len(words) >= 2:
            found += [f"{words[0]}.{words[1]}", f"{words[0][0]}{words[1]}"]
    return [f"{local}@{data['email_domains'][0]}" for local in unique(found)]


def detected_language(data):
    languages = data.get("conversation_languages") or ["en"]
    candidates = [os.environ.get(v) for v in ("LC_ALL", "LC_MESSAGES", "LANG")]
    if sys.platform == "darwin":
        try:
            candidates.append(run(["defaults", "read", "-g", "AppleLocale"]).stdout.strip())
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        candidates.append(locale.getlocale()[0])
    except ValueError:
        pass
    for candidate in candidates:
        code = re.split(r"[_.\-]", candidate or "")[0].lower()
        # Windows names the locale in English words, such as Spanish_Mexico.
        code = {"spanish": "es", "english": "en"}.get(code, code)
        if code in languages:
            return code
    return languages[0]


# ---------------------------------------------------------------- subcommands


def target(args):
    """The {'user', 'host', 'port'} named by --url or --host."""
    if getattr(args, "url", None):
        return parse_url(args.url)
    if not args.host or not HOST_RE.match(args.host):
        raise FieldError("host", "missing or invalid host")
    return {"user": "git", "host": args.host.lower(), "port": 22}


def cmd_detect(args, data):
    names = unique([git("config", "--global", "user.name"), git("config", "user.name"), os_full_name()])
    emails = unique([git("config", "--global", "user.email"), git("config", "user.email")])
    emails = [email for email in emails if check_email(email, data) is None]
    found = {
        "project_mode": data["project_mode"],
        "org": data["org"],
        "company_fields": data.get("company_fields") or [],
        "forge_host": data["forge_host"],
        "languages": data.get("conversation_languages"),
        "names": names,
        "emails": unique(emails + suggested_emails(names, data)),
        "language": detected_language(data),
    }
    if args.host or args.url:
        remote = target(args)
        with ThreadPoolExecutor(max_workers=4) as pool:
            reports = list(
                pool.map(lambda p: check_key(p, remote["host"], remote["user"], remote["port"]), local_keys())
            )
        found["host"] = remote["host"]
        found["keys"] = [report for report in reports if report["status"] == "ok"]
        found["rejected_keys"] = [
            {"key": r["key"], "status": r["status"], "detail": r["detail"]} for r in reports if r["status"] != "ok"
        ]
    else:
        found["local_keys"] = [{"key": str(path), "type": key_type(path)} for path in local_keys()]
    return found


def merge(profile, changes):
    merged = {**profile, **{k: v for k, v in changes.items() if k != "forges"}}
    forges = {host: dict(forge) for host, forge in (profile.get("forges") or {}).items()}
    for host, forge in (changes.get("forges") or {}).items():
        if not isinstance(forge, dict):
            raise FieldError("forges", f"invalid entry '{host}'")
        forges[host.lower()] = {**forges.get(host.lower(), {}), **forge}
    merged["forges"] = forges
    return merged


def cmd_save(args, data):
    try:
        text = Path(args.file).read_text(encoding="utf-8") if args.file else sys.stdin.read()
        changes = json.loads(text)
    except (OSError, ValueError) as error:
        raise FieldError("file", f"cannot read the profile values: {error}") from None
    if not isinstance(changes, dict) or not isinstance(changes.get("forges") or {}, dict):
        raise FieldError("file", "must hold a JSON object, with 'forges' as an object")
    allowed = ["name", "email", "language", "forges"]
    if data["project_mode"] == "corporate":
        allowed += data.get("company_fields") or []
    unknown = sorted(set(changes) - set(allowed))
    if unknown:
        raise FieldError(unknown[0], "is not a field of this instance's profile")
    current = load_profile(data) or {}
    merged = merge(current, changes)
    errors = validate(merged, data)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        raise SystemExit(EXIT_INVALID)
    advice = []
    for host, forge in merged["forges"].items():
        if (current.get("forges") or {}).get(host) == forge:
            continue
        report = check_key(key_path(forge), host, forge.get("ssh_user", "git"), forge.get("port", 22))
        expect_account(report, forge["user"])
        if report.get("recommendation"):
            advice.append(f"{host}: {report['type']} key; {report['recommendation']}")
    path = instance.profile_path(data)
    main = data["forge_host"]
    merged["forges"] = dict(sorted(merged["forges"].items(), key=lambda item: (item[0] != main, item[0])))
    write_private(path, json.dumps(merged, ensure_ascii=False, indent=2) + "\n")
    return {"saved": str(path), "summary": summary(merged), "advice": advice}


def cmd_show(args, data):
    profile = require_profile(data)
    return {"profile": profile, "summary": summary(profile)}


def cmd_verify(args, data):
    profile = require_profile(data)
    if args.keys:
        for host, forge in profile["forges"].items():
            report = check_key(key_path(forge), host, forge.get("ssh_user", "git"), forge.get("port", 22))
            try:
                expect_account(report, forge["user"])
            except FieldError as error:
                raise FieldError("key", str(error).split("] ", 1)[1], EXIT_INVALID) from None
    return {"valid": True, "summary": summary(profile), "language": profile["language"]}


def cmd_check_key(args, data):
    remote = target(args)
    path = Path(os.path.expanduser(args.key))
    if not path.is_absolute():
        path = Path.home() / ".ssh" / args.key
    report = check_key(path, remote["host"], remote["user"], remote["port"])
    print(json.dumps(report, ensure_ascii=False))
    expect_account(report, args.user or report["account"] or "")
    return None


def keys_page(host, platform=None):
    platform = platform or ("github" if host == "github.com" else "gitlab" if "gitlab" in host else None)
    if platform == "github":
        return f"https://{host}/settings/ssh/new"
    if platform == "gitlab":
        return f"https://{host}/-/user_settings/ssh_keys"
    raise FieldError("platform", f"unknown forge {host}: say whether it is github or gitlab")


def cmd_keygen(args, data):
    if not KEY_NAME_RE.match(args.name) or args.name.endswith(".pub"):
        raise FieldError("key", "use a plain key name, created in ~/.ssh")
    email = args.email
    if not email:
        email = (load_profile(data) or {}).get("email")
    reason = check_email(email, data)
    if reason:
        raise FieldError("email", reason)
    folder = Path.home() / ".ssh"
    path = folder / args.name
    if path.exists() or Path(f"{path}.pub").exists():
        raise FieldError("key", f"{path} already exists; choose another name")
    folder.mkdir(mode=0o700, exist_ok=True)
    result = run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", email, "-f", str(path)])
    if result.returncode != 0:
        raise FieldError("key", f"ssh-keygen failed: {result.stderr.strip()}")
    return {
        "key": str(path),
        "type": "ED25519",
        "public_key": Path(f"{path}.pub").read_text(encoding="utf-8").strip(),
        "host": args.host,
    }


def cmd_open_keys_page(args, data):
    url = keys_page(target(args)["host"], args.platform)
    opened = False if args.print_only else webbrowser.open(url)
    return {"url": url, "opened": bool(opened)}


def cmd_values(args, data):
    profile = require_profile(data)
    remote = parse_url(args.url)
    forge = profile["forges"].get(remote["host"])
    if not forge:
        raise FieldError("forges", f"the profile has no key for {remote['host']}")
    # The key path ends up in core.sshCommand, which Git runs through sh: forward slashes on Windows too.
    for value in (profile["name"], profile["email"], key_path(forge).as_posix()):
        print(value)
    return None


def ssh_command_key(command):
    """Path of the -i argument of a core.sshCommand value, or None."""
    try:
        words = shlex.split(command or "")
    except ValueError:
        return None
    for index, word in enumerate(words):
        if word == "-i" and index + 1 < len(words):
            return words[index + 1]
        if word.startswith("-i") and len(word) > 2:
            return word[2:]
    return None


def cmd_check_repo(args, data):
    root = git("rev-parse", "--show-toplevel", cwd=args.repo)
    if not root:
        raise FieldError("repo", f"{args.repo} is not a Git repository")
    profile = require_profile(data)
    errors = []
    name, email = git("config", "user.name", cwd=root), git("config", "user.email", cwd=root)
    if name != profile["name"]:
        errors.append(f"ERROR [user.name] the repository has '{name or ''}', the profile '{profile['name']}'")
    if email != profile["email"]:
        errors.append(f"ERROR [user.email] the repository has '{email or ''}', the profile '{profile['email']}'")
    if email and check_email(email, data):
        errors.append(f"ERROR [user.email] {check_email(email, data)}")
    origin = git("remote", "get-url", "origin", cwd=root)
    configured = ssh_command_key(git("config", "core.sshCommand", cwd=root))
    if not origin:
        errors.append("ERROR [origin] the repository has no origin remote")
    else:
        try:
            host = parse_url(origin)["host"]
        except FieldError as error:
            errors.append(str(error).replace("[url]", "[origin]"))
        else:
            forge = profile["forges"].get(host)
            if not forge:
                errors.append(f"ERROR [forges] the profile has no key for {host}")
            elif not configured or os.path.realpath(os.path.expanduser(configured)) != os.path.realpath(
                key_path(forge)
            ):
                errors.append(
                    f"ERROR [core.sshCommand] the repository uses '{configured or 'no key of its own'}', "
                    f"the profile {key_path(forge)}"
                )
    if errors:
        print("\n".join(errors), file=sys.stderr)
        raise SystemExit(EXIT_MISMATCH)
    return {"repo": root, "name": name, "email": email, "key": configured, "origin": origin, "language": profile["language"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name, handler, *options):
        command = commands.add_parser(name)
        for flags, settings in options:
            command.add_argument(*flags, **settings)
        command.set_defaults(handler=handler)

    host, url = (("--host",), {}), (("--url",), {})
    add("detect", cmd_detect, host, url)
    add("save", cmd_save, (("--file",), {}))
    add("show", cmd_show)
    add("verify", cmd_verify, (("--keys",), {"action": "store_true"}))
    add("check-key", cmd_check_key, (("--key",), {"required": True}), host, url, (("--user",), {}))
    add("keygen", cmd_keygen, (("--name",), {"required": True}), (("--host",), {"required": True}), (("--email",), {}))
    add(
        "open-keys-page",
        cmd_open_keys_page,
        (("--host",), {"required": True}),
        (("--platform",), {"choices": ("github", "gitlab")}),
        (("--print-only",), {"action": "store_true"}),
    )
    add("values", cmd_values, (("--url",), {"required": True}))
    add("check-repo", cmd_check_repo, (("--repo",), {"default": "."}))
    args = parser.parse_args()
    for tool in ("git", "ssh", "ssh-keygen"):
        if not shutil.which(tool):
            print(f"ERROR [{tool}] is not installed or not in PATH", file=sys.stderr)
            return EXIT_INVALID
    try:
        result = args.handler(args, instance.load())
    except FieldError as error:
        print(error, file=sys.stderr)
        return error.code
    except instance.InstanceError as error:
        print(error, file=sys.stderr)
        return EXIT_INVALID
    if result is not None:
        print(json.dumps(result, ensure_ascii=False))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
