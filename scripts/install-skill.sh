#!/usr/bin/env bash
# Symlink the skill into ~/.claude/skills so edits take effect without copying.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET="${HOME}/.claude/skills/cfb-report"

mkdir -p "${HOME}/.claude/skills"
if [ -L "${TARGET}" ] || [ -e "${TARGET}" ]; then
  echo "Removing existing ${TARGET}"
  rm -rf "${TARGET}"
fi
ln -s "${ROOT}/skills/cfb-report" "${TARGET}"
echo "Linked ${TARGET} -> ${ROOT}/skills/cfb-report"
