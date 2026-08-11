#!/usr/bin/env bash
# Install the cfb-report skill and put the `cfbd` CLI on PATH.
#
# Both links point back into this checkout, so edits take effect immediately
# with no copy step. The CLI link is what lets SKILL.md refer to a bare `cfbd`
# rather than a machine-specific absolute path — a relative path would break
# the moment the skill is invoked from another working directory, which is the
# normal case.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKILL_TARGET="${HOME}/.claude/skills/cfb-report"
BIN_DIR="${HOME}/.local/bin"
BIN_TARGET="${BIN_DIR}/cfbd"
CLI_SOURCE="${ROOT}/.venv/bin/cfbd"

if [ ! -x "${CLI_SOURCE}" ]; then
  echo "No cfbd CLI at ${CLI_SOURCE}. Create the venv first:" >&2
  echo "  python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'" >&2
  exit 1
fi

link() {
  local source="$1" target="$2"
  if [ -L "${target}" ]; then
    rm "${target}"
  elif [ -e "${target}" ]; then
    # Never clobber a real file or directory someone else put here.
    echo "Refusing to replace ${target}: it exists and is not a symlink." >&2
    echo "Move it aside and re-run." >&2
    exit 1
  fi
  ln -s "${source}" "${target}"
  echo "Linked ${target} -> ${source}"
}

mkdir -p "${HOME}/.claude/skills" "${BIN_DIR}"
link "${ROOT}/skills/cfb-report" "${SKILL_TARGET}"
link "${CLI_SOURCE}" "${BIN_TARGET}"

case ":${PATH}:" in
  *":${BIN_DIR}:"*) ;;
  *)
    echo
    echo "Warning: ${BIN_DIR} is not on your PATH, so \`cfbd\` will not resolve." >&2
    echo "Add this to your shell profile:" >&2
    echo "  export PATH=\"\${HOME}/.local/bin:\${PATH}\"" >&2
    ;;
esac
