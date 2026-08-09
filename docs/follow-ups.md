# Follow-ups

Known gaps and deferred findings. None block use.

## Open

- Two `Call`s sharing a `name` would collide in a recipe's response dict.
  Recipe-authoring responsibility, currently untested. All four shipped
  recipes are checked for unique names.
- `default=str` in `_cmd_report`'s JSON dump is a defensive no-op today; a
  future `datetime` or `Decimal` field would be silently stringified rather
  than failing loudly.
- `tests/test_quota.py`'s `_info()` uses a shallow `dict(FIXTURE)` copy. Safe
  for current tests, which only delete top-level keys, but a future test
  mutating a nested dict in place would corrupt the shared fixture.
- No test covers a `.env`-sourced `op://` secret reference; the code path is
  identical to the environment-sourced one, which is tested.
- `betting-edge` takes the median spread across providers. CFBD's own ATS
  record agrees on Michigan 2024 (6-7-0), but a team whose providers disagree
  more widely could diverge; the report discloses the difference when it
  happens rather than picking a winner.

## Resolved

**Cache path was relative to the working directory.** `Client` defaulted to
`Cache("data/cfbd.sqlite")`, so running `cfbd` from anywhere but the repo root
created a fresh empty cache and re-spent quota. Now resolved through
`config.resolve_cache_path()`, which anchors to the package and accepts a
`CFBD_CACHE_DIR` override.

**No ad-hoc cost preview, no call budget.** `cfbd get --dry-run` now reports
cost without spending, and every recipe run refuses above `CFBD_MAX_CALLS`
(default 25) unless `--max-calls` raises it. Cached calls do not count.

**`estimate()` skipped validation and feature gating.** It now applies both,
so a preview cannot promise a call that `get()` would reject, and gated
endpoints are reported separately rather than counted as pending work.

**`SKILL.md` hardcoded an absolute path.** `install-skill.sh` now also links
the CLI into `~/.local/bin`, so the skill refers to a bare `cfbd` that works
from any directory.

**`bar_chart` emitted invalid SVG for negative values.** Previously judged
out-of-domain; betting cover margins are legitimately negative, so the
baseline now sits at zero and bars grow in both directions.

**Completed seasons were re-fetched for "live" endpoints.** `tier_for`
checked the endpoint list before the year, so historical `/lines` data was
re-fetched on every run. A completed season is now immutable regardless of
endpoint — `betting-edge` re-runs cost nothing.

**`cfbd report` printed a human-readable line to stdout**, making the JSON
output unparseable when redirected. That line now goes to stderr.

## Deliberate non-issues

Recorded so they are not "fixed" by mistake:

- `summarize_weights` treats `weight: 0` as missing rather than as data. A
  0 lb lineman is an upstream artifact; routing it to `missing_weight` is more
  truthful than letting it drag the mean down while reporting full coverage.
- `totalOpportunies` is misspelled upstream by CFBD. Match their spelling.
- `/draft/picks` keys the college by `school`; `team` means the NFL club.
- `/teams/matchup` returns an object rather than an array, and omits
  `startYear`/`endYear` despite the spec advertising them. The series span is
  derived from the games instead.
- CFBD restarts postseason week numbering at 1, so `betting-edge` labels bowl
  games separately rather than colliding with the season opener.
- `OL_POSITIONS` is a superset — CFBD only ever emits `"OL"`.
- Ruff's E501 is suppressed for the generated `_catalog_data.py`.
- A fresh `httpx.Client` per request means no connection pooling. A deliberate
  trade for the injectable-transport design that keeps the suite network-free.

## Next cycle

All four recipes are built. What remains is the MCP server: a thin adapter
over the same `cfbd_core`, exposing a handful of tools (roughly
`list_endpoints` / `query` / `usage` plus the recipes) rather than one per
endpoint — 71 tool definitions would swamp any client's context.
