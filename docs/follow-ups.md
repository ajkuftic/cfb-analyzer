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
- `docs/superpowers/specs/2026-08-09-cfb-mcp-server-design.md` and
  `docs/superpowers/plans/2026-08-10-cfb-mcp-server.md` describe a server that
  no longer exists in the tree (see Dropped, below). Kept as the historical
  record of what was built and why it didn't ship, not as current
  documentation.
- `skills/cfb-report/vendor/` is a copy of `src/{cfb_cli,cfb_reports,cfbd_core}`,
  kept in sync by hand via `scripts/sync-skill-vendor.sh`. Nothing enforces
  that it's run — a source change committed without a vendor refresh leaves
  the bundled skill silently stale until someone notices.

## Resolved

**The MCP `usage` tool was narrower than its own design spec.** The spec
documented `usage(days?)`; the shipped tool took no parameters and never
called the existing, tested `Client.usage(days)`. Caught by the MCP server's
final whole-branch review — no per-task review could see it, since each was
checking against the implementation plan, which had already baked in the
narrower behavior. Fixed additively: `days: int = 7` plus `trailing_days`,
`trailing_requests`, and `top_endpoints` fields, with every prior field
unchanged. A re-reviewer proved the new test meaningful by hardcoding `days`
in a scratch copy and watching the test fail.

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
out-of-domain. Any margin or differential is legitimately negative, so the
baseline now sits at zero and bars grow in both directions.

**Completed seasons were re-fetched for "live" endpoints.** `tier_for`
checked the endpoint list before the year, so historical `/lines` data was
re-fetched on every run. A completed season is now immutable regardless of
endpoint, so any recipe touching a finished season re-runs for free.

**`cfbd report` printed a human-readable line to stdout**, making the JSON
output unparseable when redirected. That line now goes to stderr.

**The skill couldn't install itself outside this checkout.** A Claude session
running in a different environment hit `cfbd` missing with no way to fix it —
`SKILL.md` pointed at `scripts/install-skill.sh`, which assumes the (private)
repo is already cloned and its venv already built. `skills/cfb-report/vendor/`
now carries its own copy of the CLI source, and `bootstrap.sh` installs from
it directly, so the skill is self-contained wherever it ends up.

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
- CFBD restarts postseason week numbering at 1, so anything keyed on week
  must consider `seasonType` or a bowl game collides with the opener.
- `OL_POSITIONS` is a superset — CFBD only ever emits `"OL"`.
- Ruff's E501 is suppressed for the generated `_catalog_data.py`.
- A fresh `httpx.Client` per request means no connection pooling. A deliberate
  trade for the injectable-transport design that keeps the suite network-free.

## Dropped

`betting-edge` was built and then removed at the owner's request. The code and
its fixtures are recoverable from git history if it is ever wanted back; the
chart and cache-tier fixes it motivated were kept, since both are correct
independently of it.

**The MCP server** was designed, built through a full TDD/subagent-review
cycle, and merged (PR #3) as a Streamable HTTP server exposing `cfb_mcp` tools
over Docker. Connecting it to Claude Desktop surfaced real client
incompatibilities rather than code defects: Desktop's native remote-MCP config
has no bearer-header support (only OAuth), forcing a fragile `mcp-remote`
stdio bridge, and its remote-connector flow separately requires a trusted
HTTPS certificate regardless of network topology. Each attempted fix added a
new layer of infrastructure rather than converging on something simple, so the
server was reverted in favor of the `cfb-report` Claude Code skill it had
replaced — no transport, no auth, no TLS, and it was already working. The
code is recoverable from git history if it is ever wanted back.

## Next cycle

The three recipes and the `cfb-report` skill are built and working. No
further work is planned.
