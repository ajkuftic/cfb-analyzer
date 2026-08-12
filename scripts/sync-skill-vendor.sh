#!/usr/bin/env bash
# Refresh the CLI source bundled with the cfb-report skill.
#
# skills/cfb-report/vendor/ is a snapshot of src/{cfb_cli,cfb_reports,cfbd_core}
# so the skill can install itself without cloning this (private) repo. It is
# not the source of truth — src/ is. Run this after any change to those
# packages and commit the result alongside the source change.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="${ROOT}/skills/cfb-report/vendor/src"

mkdir -p "${DEST}"
for pkg in cfb_cli cfb_reports cfbd_core; do
  rsync -a --delete \
    --exclude='__pycache__' --exclude='*.pyc' \
    "${ROOT}/src/${pkg}/" "${DEST}/${pkg}/"
done

echo "Synced vendor/src from src/. Review and commit:"
echo "  git status skills/cfb-report/vendor"
