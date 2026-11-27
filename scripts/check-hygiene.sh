#!/usr/bin/env bash
# Fails when tracked files contain content that must never reach a public
# repository: private tracker keys or URLs, absolute home paths, or private-key
# material. Patterns use bracket tricks so this file does not match itself.
#
# Usage: scripts/check-hygiene.sh [repo-root]   (default: current directory)
# Exit:  0 clean, 1 findings, 2 usage or environment error.
set -euo pipefail

root="${1:-.}"
cd "$root" || { echo "check-hygiene: cannot enter $root" >&2; exit 2; }
git rev-parse --is-inside-work-tree >/dev/null 2>&1 \
  || { echo "check-hygiene: $root is not a git work tree" >&2; exit 2; }

# name|extended-regex
patterns=(
  'private-tracker-key|\b(HORO|HVDL|AAASM|FORNX)-[0-9]+\b'
  'private-org-name|hor[o]nom'
  'private-tracker-url|atlassian[.]net'
  'absolute-home-path|/(Users|home)/[a-z][a-z0-9._-]+/'
  'private-key-block|-----BEGIN [A-Z ]*PRIVATE KEY-----'
)

tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT

status=0
while IFS= read -r -d '' file; do
  [ -f "$file" ] || continue
  # Skip binaries; grep -I treats them as non-matching.
  for entry in "${patterns[@]}"; do
    name="${entry%%|*}"
    regex="${entry#*|}"
    if grep -IEn -- "$regex" "$file" >"$tmp" 2>/dev/null; then
      while IFS= read -r line; do
        # Report location and rule only; never echo the matched content.
        echo "hygiene: $name at $file:${line%%:*}"
      done <"$tmp"
      status=1
    fi
  done
done < <(git ls-files -z)

if [ "$status" -eq 0 ]; then
  echo "hygiene: PASS"
else
  echo "hygiene: FAIL" >&2
fi
exit "$status"
