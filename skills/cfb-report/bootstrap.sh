#!/usr/bin/env bash
# Self-contained installer for the cfb-report skill.
#
# This directory carries its own copy of the CLI source under vendor/, so it
# can install `cfbd` without the cfb-analyzer git repo — the repo is private,
# so an environment that only has this skill directory (not a clone) has no
# other way to get the source. Only needs python3; nothing else must be
# pre-installed.
set -euo pipefail

SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENDOR_DIR="${SKILL_DIR}/vendor"

if [ ! -f "${VENDOR_DIR}/pyproject.toml" ]; then
  echo "No vendored source at ${VENDOR_DIR}. This skill install is incomplete." >&2
  exit 1
fi

HOME_DIR="${CFB_REPORT_HOME:-${HOME}/.local/share/cfb-report}"
VENV_DIR="${HOME_DIR}/venv"
BIN_DIR="${HOME}/.local/bin"
BIN_TARGET="${BIN_DIR}/cfbd"
ENV_FILE="${VENDOR_DIR}/.env"

mkdir -p "${HOME_DIR}" "${BIN_DIR}"
[ -d "${VENV_DIR}" ] || python3 -m venv "${VENV_DIR}"
"${VENV_DIR}/bin/pip" install -q --upgrade pip
"${VENV_DIR}/bin/pip" install -q -e "${VENDOR_DIR}"

if [ -L "${BIN_TARGET}" ] || [ ! -e "${BIN_TARGET}" ]; then
  ln -sf "${VENV_DIR}/bin/cfbd" "${BIN_TARGET}"
  echo "Linked ${BIN_TARGET} -> ${VENV_DIR}/bin/cfbd"
else
  echo "Refusing to replace ${BIN_TARGET}: it exists and is not a symlink." >&2
  echo "Move it aside and re-run." >&2
  exit 1
fi

if [ ! -f "${ENV_FILE}" ]; then
  {
    echo "CFBD_CACHE_DIR=${HOME_DIR}/data"
    echo "CFBD_API_KEY="
  } >"${ENV_FILE}"
  echo
  echo "Created ${ENV_FILE} — add your CFBD_API_KEY there before running any"
  echo "command that hits the network. Get a free key at:"
  echo "  https://collegefootballdata.com/key"
else
  echo "${ENV_FILE} already exists, left untouched."
fi

case ":${PATH}:" in
  *":${BIN_DIR}:"*) ;;
  *)
    echo
    echo "Warning: ${BIN_DIR} is not on your PATH, so \`cfbd\` will not resolve." >&2
    echo "Add this to your shell profile:" >&2
    echo "  export PATH=\"\${HOME}/.local/bin:\${PATH}\"" >&2
    ;;
esac
