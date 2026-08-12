#!/usr/bin/env bash
# Build a single self-extracting installer for the cfb-report skill.
#
# For handing this to someone who has (and can get) no checkout of this repo
# — it's private, so `git clone` isn't an option for them. The output is one
# file: running it drops the skill into ~/.claude/skills/cfb-report and runs
# its bootstrap.sh, no separate download-then-extract step.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
"${ROOT}/scripts/sync-skill-vendor.sh"

DIST="${ROOT}/dist"
mkdir -p "${DIST}"
OUT="${DIST}/cfb-report-skill-install.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"' EXIT
PAYLOAD="${WORK}/payload.tar.gz"

tar czf "${PAYLOAD}" -C "${ROOT}/skills" \
  --exclude='cfb-report/vendor/.env' \
  --exclude='cfb-report/vendor/data' \
  --exclude='cfb-report/vendor/*.egg-info' \
  --exclude='__pycache__' \
  cfb-report

cat >"${OUT}" <<'HEADER'
#!/usr/bin/env bash
# Self-extracting installer for the cfb-report Claude Code skill.
# Installs into ~/.claude/skills/cfb-report and runs bootstrap.sh.
set -euo pipefail

TARGET="${HOME}/.claude/skills/cfb-report"
mkdir -p "${HOME}/.claude/skills"

ARCHIVE_LINE=$(awk '/^__PAYLOAD_BELOW__$/{print NR + 1; exit}' "$0")
tail -n +"${ARCHIVE_LINE}" "$0" | tar xz -C "${HOME}/.claude/skills"

echo "Installed skill files to ${TARGET}"
bash "${TARGET}/bootstrap.sh"

echo
echo "Next: add your CollegeFootballData key to ${TARGET}/vendor/.env"
echo "  (free key: https://collegefootballdata.com/key)"
echo "Then ask Claude Code for a college football report."
exit 0
__PAYLOAD_BELOW__
HEADER

cat "${PAYLOAD}" >>"${OUT}"
chmod +x "${OUT}"

echo "Built ${OUT}"
du -h "${OUT}" | cut -f1
