#!/usr/bin/env bash
# Check that README.md lists exactly the skills in this repository.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
README="$REPO_ROOT/README.md"

mapfile -t ON_DISK < <(find "$REPO_ROOT" -mindepth 2 -maxdepth 2 -name SKILL.md -printf '%h\n' | xargs -n1 basename | sort)
mapfile -t IN_README < <(awk '/^## Skills/{f=1;next} /^## /{f=0} f && /^\|/' "$README" | sed -n 's/^| `\([^`]*\)` |.*/\1/p' | sort)

status=0
for name in "${ON_DISK[@]}"; do
  if ! printf '%s\n' "${IN_README[@]}" | grep -qx "$name"; then
    echo "missing from README Skills table: $name" >&2
    status=1
  fi
done
for name in "${IN_README[@]}"; do
  if ! printf '%s\n' "${ON_DISK[@]}" | grep -qx "$name"; then
    echo "README lists a skill with no folder: $name" >&2
    status=1
  fi
done

if [[ $status -eq 0 ]]; then
  echo "README Skills table matches ${#ON_DISK[@]} skills."
fi
exit $status
