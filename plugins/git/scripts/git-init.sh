#!/usr/bin/env bash
# Configure a repository from the user's Git profile, in the repository's own configuration.
#
#   git-init.sh <ssh_url> [branch]
#
# Runs git init when the folder is not a repository yet, then sets user.name, user.email,
# core.sshCommand (the profile's key for the remote's host, identities-only), the branch and
# an SSH-only origin, and tests the access with git ls-remote. The global Git configuration
# is never changed. An existing branch is renamed only when a branch name is given.
#
# Prints one JSON object on standard output; errors go to standard error.
#
# Exit codes: 0 = configured and reachable, 1 = no profile, 2 = invalid argument or profile
# (ERROR [field] reason), 3 = not run from the repository root, 4 = HTTPS remote (its SSH form
# is in the message), 5 = configured, but origin refuses the key or the account lacks access,
# 10 = unsupported Python.
set -euo pipefail

scripts="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
url="${1:-}"
branch="${2:-}"

fail() {
  echo "ERROR [$1] $2" >&2
  exit "$3"
}

[ "$#" -ge 1 ] && [ "$#" -le 2 ] || fail arguments "usage: git-init.sh <ssh_url> [branch]" 2

if [[ "$url" =~ ^https?://([^@/]+@)?([^:/]+)(:[0-9]+)?/(.+)$ ]]; then
  path="${BASH_REMATCH[4]%/}"
  fail url "HTTPS remote; its SSH form is git@${BASH_REMATCH[2]}:${path%.git}.git" 4
fi
if [ -n "$branch" ] && ! git check-ref-format --branch "$branch" >/dev/null 2>&1; then
  fail branch "invalid branch name: $branch" 2
fi

# Name, email and key path, one per line; on failure the script's own message and code stand.
status=0
values="$(python3 "$scripts/profile.py" values --url "$url")" || status=$?
[ "$status" -eq 0 ] || exit "$status"
{ IFS= read -r name; IFS= read -r email; IFS= read -r key; } <<<"$values"
key="${key%$'\r'}" email="${email%$'\r'}" name="${name%$'\r'}"

if top="$(git rev-parse --show-toplevel 2>/dev/null)"; then
  [ "$(cd "$top" && pwd -P)" = "$(pwd -P)" ] || fail repo "run it from the repository root: $top" 3
else
  git init --quiet
fi

git config user.name "$name"
git config user.email "$email"
git config core.sshCommand "ssh -i $(printf '%q' "$key") -o IdentitiesOnly=yes"

if git rev-parse --verify --quiet HEAD >/dev/null; then
  if [ -n "$branch" ] && [ "$(git symbolic-ref --quiet --short HEAD || true)" != "$branch" ]; then
    git branch -m "$branch" || fail branch "cannot rename the current branch to $branch" 2
  fi
else
  git symbolic-ref HEAD "refs/heads/${branch:-main}"
fi

if git remote get-url origin >/dev/null 2>&1; then
  git remote set-url origin "$url"
else
  git remote add origin "$url"
fi

access=true
reason="$(GIT_TERMINAL_PROMPT=0 git ls-remote origin HEAD 2>&1 >/dev/null)" || access=false

NAME="$name" EMAIL="$email" KEY="$key" URL="$url" ACCESS="$access" \
  BRANCH="$(git symbolic-ref --quiet --short HEAD || true)" python3 - <<'PY'
import json
import os

print(json.dumps({
    "name": os.environ["NAME"],
    "email": os.environ["EMAIL"],
    "key": os.environ["KEY"],
    "origin": os.environ["URL"],
    "branch": os.environ["BRANCH"],
    "access": os.environ["ACCESS"] == "true",
}, ensure_ascii=False))
PY

if [ "$access" = false ]; then
  echo "ERROR [access] origin refused the request: the repository does not exist or the account lacks access" >&2
  [ -z "$reason" ] || echo "$reason" >&2
  exit 5
fi
