# Follow-ups

Known gaps and deferred findings from the initial build (2026-08-06), carried
out of the review process so they are not lost. None blocked merge.

## Worth fixing before heavy use

**Cache path is relative to the working directory.**
`src/cfbd_core/client.py` defaults to `Cache("data/cfbd.sqlite")`. Running
`cfbd` from any directory other than the repo root silently creates a fresh,
empty cache there and re-spends quota against a 1,000-call monthly budget.
This is a real trap for a tool meant to be driven by a skill from an arbitrary
working directory. Anchor it to the package root or an XDG data path.

**Ad-hoc cost preview and per-report call budget were never built.**
The design promises that off-recipe composition gets "the same cost preview,
cache, and feature checks" and "must ask before exceeding a configurable
per-report call budget." In practice `cfbd get` has no `--dry-run`, and no
budget mechanism exists. The skill instructs the model to dry-run recipes and
use judgment for ad-hoc calls, which covers the common case, but the promise
is unmet.

**`estimate()` and `is_cached()` skip validation and feature gating.**
A dry-run counts an invalid or feature-gated call as "to fetch" even though
`get()` would raise before spending anything. Recipe-driven paths are safe —
`declare()` only emits catalog-valid calls and required-feature gating runs
first — but an ad-hoc batch could show a misleading preview.

## Smaller

- The `usage` command's caveat names `/info` as unbilled but not `/info/usage`.
- `cfbd get` parameter edge cases (`key=`, negative integers, values containing
  `=`) are handled correctly but untested.
- Two `Call`s sharing a `name` would collide in a recipe's response dict.
  Recipe-authoring responsibility, currently untested.
- `default=str` in `_cmd_report`'s JSON dump is a defensive no-op today; a
  future `datetime` or `Decimal` field would be silently stringified rather
  than failing loudly.
- Chart tests assert `home_states` content but only presence for `hometowns`.
- `tests/test_quota.py`'s `_info()` uses a shallow `dict(FIXTURE)` copy. Safe
  for current tests, which only delete top-level keys, but a future test
  mutating a nested dict in place would corrupt the shared fixture.
- No test covers a `.env`-sourced `op://` secret reference; the code path is
  identical to the environment-sourced one, which is tested.
- `bar_chart` emits invalid SVG coordinates for negative, NaN, or infinite
  values rather than raising. Judged out-of-domain for CFB data.

## Deliberate non-issues

Recorded so they are not "fixed" by mistake:

- `summarize_weights` treats `weight: 0` as missing rather than as data. A
  0 lb lineman is an upstream artifact; routing it to `missing_weight` is more
  truthful than letting it drag the mean down while reporting full coverage.
- `totalOpportunies` is misspelled upstream by CFBD. Match their spelling.
- `OL_POSITIONS` is a superset — CFBD only ever emits `"OL"`, never
  `OT`/`OG`/`C`/`G`/`T`. The extra entries are harmless.
- Ruff's E501 is suppressed for `src/cfbd_core/_catalog_data.py`, which is
  generated. Hand-wrapping it would be reverted by the next generator run.
- A fresh `httpx.Client` per request means no connection pooling. A deliberate
  trade for the injectable-transport design that keeps the suite network-free.

## Next cycle

The three remaining recipes (`matchup`, `betting-edge`, `recruiting-class`)
follow `team-season`'s patterns. The MCP server is a separate cycle over the
same `cfbd_core`, and must expose a handful of tools rather than one per
endpoint.
