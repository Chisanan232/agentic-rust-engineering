#!/usr/bin/env bash
# Behavioural tests for scripts/check-hygiene.sh using throwaway git repos.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
script="$here/../check-hygiene.sh"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
fail=0

# Forbidden fixtures are assembled from fragments so this file stays clean
# under the very scan it tests.
KEY="HO""RO"
HOST="atlassian"".net"
HOMEDIR="Us""ers"
ALGO="RS""A"
ORG="hor""onom"

new_repo() {
  local dir="$work/$1"
  mkdir -p "$dir"
  git -C "$dir" init -q
  git -C "$dir" config user.email t@example.invalid
  git -C "$dir" config user.name t
  echo "$dir"
}

expect() { # name expected_exit repo
  local name="$1" want="$2" repo="$3" out got
  set +e
  out="$("$script" "$repo" 2>&1)"
  got=$?
  set -e
  if [ "$got" -ne "$want" ]; then
    echo "FAIL $name: exit $got, wanted $want"
    echo "$out"
    fail=1
  else
    echo "ok   $name"
  fi
  LAST_OUT="$out"
}

# Positive: clean content passes.
r="$(new_repo clean)"
printf '# Title\nplain text\n' >"$r/a.md"
git -C "$r" add -A
expect clean-passes 0 "$r"

# Negative: each forbidden class must be detected (no false PASS).
check_detected() { # name content
  local r
  r="$(new_repo "$1")"
  printf '%s\n' "$2" >"$r/f.txt"
  git -C "$r" add -A
  expect "$1-detected" 1 "$r"
  # The matched content must never be echoed.
  case "$LAST_OUT" in *"$2"*) echo "FAIL $1: matched content echoed"; fail=1 ;; esac
}
check_detected tracker-key "see ticket ${KEY}-123 for details"
check_detected tracker-url "https://example.${HOST}/browse/X-1"
check_detected home-path "/${HOMEDIR}/someone/project"
check_detected private-key "-----BEGIN ${ALGO} PRIVATE KEY-----"
check_detected org-name "built at ${ORG}"

# Untracked files are out of scope; only tracked content is scanned.
r="$(new_repo untracked)"
echo "ok" >"$r/a.md"
git -C "$r" add -A
echo "${KEY}-9" >"$r/untracked.txt"
expect untracked-ignored 0 "$r"

# Environment error: not a git work tree.
set +e
"$script" "$work" >/dev/null 2>&1
rc=$?
set -e
if [ "$rc" -eq 2 ]; then echo "ok   non-repo-is-error"; else echo "FAIL non-repo-is-error: exit $rc"; fail=1; fi

exit "$fail"
