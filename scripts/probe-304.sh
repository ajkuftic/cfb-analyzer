#!/usr/bin/env bash
# Build-time investigation: does a conditional request returning 304 consume quota?
#
# Method mirrors the positive control that confirmed /info is unbilled:
# read usedCalls before and after each request, using the free /info endpoint
# as the meter so measuring does not perturb what is measured.
#
# Cost: 1 billed call, plus 1 more only if 304s turn out to be billed.
#
# Usage: CFBD_API_KEY=... ./scripts/probe-304.sh [endpoint]   (default /conferences)

set -euo pipefail

BASE="https://api.collegefootballdata.com"
ENDPOINT="${1:-/conferences}"

# Load .env if present, without echoing its contents.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [ -f "${ROOT}/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  . "${ROOT}/.env"
  set +a
fi

if [ -z "${CFBD_API_KEY:-}" ]; then
  echo "CFBD_API_KEY is not set. Get a key at https://collegefootballdata.com/key" >&2
  exit 1
fi

auth=(-H "Authorization: Bearer ${CFBD_API_KEY}")

meter() {
  curl -sS "${auth[@]}" "${BASE}/info" \
    | python3 -c 'import sys, json; d = json.load(sys.stdin); print("used=%s remaining=%s" % (d["usedCalls"], d["remainingCalls"]))'
}

echo "endpoint under test: ${ENDPOINT}"
echo

echo "1. baseline                 $(meter)"

etag=$(curl -sS -D- -o /dev/null "${auth[@]}" "${BASE}${ENDPOINT}" \
       | awk -F': ' 'tolower($1)=="etag"{print $2}' | tr -d '\r')

if [ -z "${etag}" ]; then
  echo "   no ETag returned for ${ENDPOINT} — conditional requests are not possible here." >&2
  echo "2. after unconditional GET  $(meter)"
  exit 2
fi

echo "   ETag: ${etag}"
echo "2. after unconditional GET  $(meter)   <- expect used +1"

code=$(curl -sS -o /dev/null -w '%{http_code}' \
       "${auth[@]}" -H "If-None-Match: ${etag}" "${BASE}${ENDPOINT}")

echo "3. revalidation status      HTTP ${code}"
echo "4. after revalidation       $(meter)"
echo
echo "Interpretation:"
echo "  304 and used unchanged  -> revalidation is free; use ETags for the weekly tier"
echo "  304 and used +1         -> revalidation is billed; ETags save bandwidth, not quota"
echo "  200                     -> API ignores If-None-Match; ETags are useless here"
