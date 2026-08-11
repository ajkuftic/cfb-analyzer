#!/usr/bin/env bash
# Remove the symlinks the retired cfb-report installer created.
#
# The skill moved to archive/, so ~/.claude/skills/cfb-report now dangles.
# Removing it deliberately beats leaving a broken link to confuse a future
# reader. The `cfbd` CLI link is also removed; the CLI itself stays in the repo
# for local development.
set -euo pipefail

remove_link() {
  local target="$1"
  if [ -L "${target}" ]; then
    rm "${target}"
    echo "Removed symlink ${target}"
  elif [ -e "${target}" ]; then
    echo "Left ${target} alone: it exists and is not a symlink." >&2
  else
    echo "Nothing at ${target}"
  fi
}

remove_link "${HOME}/.claude/skills/cfb-report"
remove_link "${HOME}/.local/bin/cfbd"
echo
echo "The MCP server replaces the skill. See docker-compose.yml to run it."
