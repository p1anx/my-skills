#!/usr/bin/env bash
# Symlink every skill in this repo into Claude Code's skills directory for testing.
#
# Usage:
#   scripts/link-skills.sh            # link into ~/.claude/skills (global)
#   scripts/link-skills.sh --project  # link into ./.claude/skills (this project only)
#   scripts/link-skills.sh --remove   # remove symlinks that point into this repo
#
# Existing symlinks are repointed to this repo. Real directories are never
# deleted; they are skipped unless --force is given (then renamed to *.bak-<ts>).

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET_DIR="$HOME/.claude/skills"
MODE="link"
FORCE=0

for arg in "$@"; do
  case "$arg" in
    --project) TARGET_DIR="$REPO_ROOT/.claude/skills" ;;
    --remove)  MODE="remove" ;;
    --force)   FORCE=1 ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

# Skill dirs: top-level dirs containing SKILL.md
mapfile -t SKILLS < <(find "$REPO_ROOT" -mindepth 2 -maxdepth 2 -name SKILL.md -printf '%h\n' | sort)

if [[ ${#SKILLS[@]} -eq 0 ]]; then
  echo "No skills found in $REPO_ROOT" >&2
  exit 1
fi

if [[ "$MODE" == "remove" ]]; then
  for skill_dir in "${SKILLS[@]}"; do
    name="$(basename "$skill_dir")"
    dest="$TARGET_DIR/$name"
    if [[ -L "$dest" && "$(readlink -f "$dest")" == "$skill_dir" ]]; then
      rm "$dest"
      echo "removed  $dest"
    fi
  done
  exit 0
fi

mkdir -p "$TARGET_DIR"

for skill_dir in "${SKILLS[@]}"; do
  name="$(basename "$skill_dir")"
  dest="$TARGET_DIR/$name"

  # Validate frontmatter name matches folder name
  fm_name="$(sed -n '2,10s/^name:[[:space:]]*//p' "$skill_dir/SKILL.md" | head -n1 | tr -d "\"' ")"
  if [[ -n "$fm_name" && "$fm_name" != "$name" ]]; then
    echo "warning: $name/SKILL.md declares name '$fm_name' (Claude expects it to match the folder)" >&2
  fi

  if [[ -L "$dest" ]]; then
    old="$(readlink "$dest")"
    ln -sfn "$skill_dir" "$dest"
    echo "linked   $dest -> $skill_dir (was $old)"
  elif [[ -e "$dest" ]]; then
    if [[ $FORCE -eq 1 ]]; then
      backup="$dest.bak-$(date +%Y%m%d-%H%M%S)"
      mv "$dest" "$backup"
      ln -sfn "$skill_dir" "$dest"
      echo "linked   $dest -> $skill_dir (moved existing to $backup)"
    else
      echo "skipped  $dest (exists and is not a symlink; use --force to move it aside)" >&2
    fi
  else
    ln -sfn "$skill_dir" "$dest"
    echo "linked   $dest -> $skill_dir"
  fi
done

echo
echo "Restart Claude Code, then invoke the skills explicitly with /<name>"
echo "(they have disable-model-invocation: true, so Claude won't auto-trigger them)."
