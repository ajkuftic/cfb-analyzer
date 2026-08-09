# CFB Report Skill — Design

**Date:** 2026-08-06
**Status:** Approved for planning
**Scope:** Core client library + report skill. The MCP server is a later cycle.

## Purpose

Generate college football analysis reports from a natural-language prompt, using
the CollegeFootballData (CFBD) API, published as HTML artifacts with charts.

Four report types are in scope, matching the intended use cases:

- **team-season** — season review, efficiency profile, strengths and weaknesses
- **matchup** — head-to-head preview with opponent-adjusted comparison
- **betting-edge** — lines and ATS records against efficiency metrics
- **recruiting-class** — class rankings, portal, returning production, talent

`team-season` is built end-to-end first. It touches the widest slice of the core
(games, records, advanced stats, PPA, ratings, roster), so it surfaces the most
defects before the other three copy its patterns.

### `team-season` data set

Games and records, season and advanced season stats, PPA, ratings (SP+, SRS,
Elo), and **the full roster from `/roster?team&year`**.

Roster is included deliberately. It costs one call, falls in the immutable
tier for completed seasons, and lands in the bundle — which means roster-driven
analysis costs zero additional API calls once cached. Verified field fill rates
on Michigan 2024 (139 players):

| Field | Populated |
|---|---|
| `height`, `weight`, `position` | 99% |
| `homeCity`, `homeState` | 97–99% |
| `homeLatitude`, `homeLongitude`, `homeCountyFIPS` | 96% |
| `recruitIds` | 65% |

Hometown geocoding at 96% makes geographic analysis viable — recruiting
footprint, distance-from-campus distributions, in-state versus national
composition. `recruitIds` joins roster players to recruiting records, enabling
recruit-rating-versus-outcome analysis, but at 65% coverage it is an optional
join that must degrade rather than fail.

**Sparse rows are real and must be tolerated.** A small number of players
(1–5 of 139 in the sample) carry only `id` and `recruitIds`, with every other
field null. Rendering and aggregation must handle nulls explicitly; computing a
mean weight without filtering will produce wrong answers silently.

## Constraints

- **Free tier is 1,000 API calls per month**, resetting at the calendar month
  boundary. Caching is a correctness requirement, not an optimization.
  Upgrading to a paid Patreon tier is acceptable but must never be *required*
  by wasteful design.
- **Tier limits are never hardcoded.** `GET /info` reports the tier name,
  monthly limit, used and remaining calls, and reset time. Published tier
  limits may change; nothing in the codebase may assume them.
- **Seven endpoints are feature-gated off the free tier.** See Feature gating.
- **The call pool is shared between CFBD's football and basketball APIs.**
  `/info` reports `sharedPool: true` and `products: ["cfb", "cbb"]`.

## API facts established during design

Verified against the live API and the OpenAPI specification on 2026-08-06.

| Fact | Value |
|---|---|
| Base URL | `https://api.collegefootballdata.com` |
| OpenAPI spec | `https://api.collegefootballdata.com/api/5.22.0/cfbd-openapi.json` (versioned path) |
| Auth | `Authorization: Bearer $CFBD_API_KEY`; unauthenticated requests return 401 |
| Endpoint count | 71 GET endpoints across 18 tags |
| Quota introspection | `GET /info`, `GET /info/usage?days=N&limit=N&api=all\|cfb\|cbb` |
| Caching headers | Responses carry weak `ETag` headers |
| Burst protection | Cloudflare fronts the API and blocks bursts for roughly 10 minutes |

### `/info` response shape

Recorded from a live free-tier key on 2026-08-06:

```json
{
  "patronLevel": 0,
  "tierName": "Free",
  "monthlyLimit": 1000,
  "remainingCalls": 1000,
  "usedCalls": 0,
  "resetAt": "2026-09-01T00:00:00.000Z",
  "sharedPool": true,
  "products": ["cfb", "cbb"],
  "features": {
    "adjustedMetrics": false,
    "weather": false,
    "scoreboard": false,
    "livePlayByPlay": false,
    "graphQl": false
  }
}
```

`/info/usage` returns `window`, `api`, `totals`
(`requests`, `cfbRequests`, `cbbRequests`, `uniqueEndpoints`), `topEndpoints`
(`api`, `endpoint`, `requests`, `lastUsedAt`), and `recentRequests`
(`api`, `endpoint`, `requestedAt`).

### Two traps in the quota data

**`/info` and `/info/usage` are logged but not billed.** After 14 calls to those
two endpoints, `/info/usage` reported `totals.requests: 14` while `/info`
reported `usedCalls: 0` and `remainingCalls: 1000`. They appear in usage
statistics but do not decrement the quota.

Confirmed with a positive control on the same key: a single `GET /teams` moved
`remainingCalls` from 1000 to 999, while repeated introspection calls moved it
not at all. Billing is therefore selective by endpoint, not absent.

**A `304 Not Modified` is billed at full price.** Measured on 2026-08-06 via
`scripts/probe-304.sh` against `/conferences`: an unconditional GET moved
`usedCalls` 1 → 2, and a follow-up `If-None-Match` request returning HTTP 304
moved it 2 → 3.

The consequence is stronger than "ETags do not help." A conditional request
costs exactly what an unconditional one costs, so it is strictly dominated —
same price, less information returned. **The client must never send
`If-None-Match`.** If a call is worth spending, it is worth spending on a
response that carries data. Cache freshness is therefore governed entirely by
the TTL tiers below, and ETags are not stored.

The consequence: **`/info/usage.totals.requests` is not a measure of billed
consumption and must never be used as one.** `/info.usedCalls` and
`/info.remainingCalls` are the only authoritative figures. Treating the usage
totals as spend would over-report consumption and trigger false quota alarms.

Because introspection is free, `/info` can be polled before and after every
operation rather than rationed behind a local counter.

## Feature gating

`/info.features` is the authoritative source of what a key may call. **The
OpenAPI spec does not describe gating** — of 71 endpoints only `/games/weather`
mentions "Requires Patreon" — so gating cannot be generated from the spec and
the map below is maintained by hand. It is small enough that this is safe.

| Feature flag | Gated endpoints | Free tier |
|---|---|---|
| `adjustedMetrics` | `/wepa/team/season`, `/wepa/players/passing`, `/wepa/players/rushing`, `/wepa/players/kicking` | No |
| `weather` | `/games/weather` | No |
| `scoreboard` | `/scoreboard` | No |
| `livePlayByPlay` | `/live/plays` | No |
| `graphQl` | GraphQL API (out of scope) | No |

Seven REST endpoints are unavailable on the free tier. This shapes the recipes:

**Recipes declare features as either required or optional.** A required feature
that is unavailable fails before any call is spent, with a message naming the
feature and the tier that provides it. An optional feature that is unavailable
is skipped, and the report states plainly which enrichment was omitted and why.

This distinction is load-bearing for `team-season`. `/wepa/team/season` is
CFBD's opponent-adjusted EPA and the single best team-quality metric it offers,
but it is gated. On the free tier `team-season` degrades to the ungated
`/ppa/teams` and says so in the report. It must not silently omit the section,
and it must not fail outright over an enrichment.

`betting-edge` is unaffected: `/lines` and `/teams/ats` are ungated.

## Architecture

Two packages and a skill in one repository. `cfbd_core` must not import
`cfb_reports`; that one-way dependency is what lets the future MCP server reuse
the core without pulling in HTML rendering.

```
cfb-analyzer/
├── src/cfbd_core/          # data layer — reusable by the MCP server later
│   ├── client.py           # HTTP, auth, retry, error mapping
│   ├── cache.py            # SQLite store + volatility tiers
│   ├── quota.py            # /info polling, thresholds, feature gating
│   ├── catalog.py          # endpoint catalog generated from the OpenAPI spec
│   ├── features.py         # hand-maintained feature → endpoint map
│   ├── resolve.py          # team-name and season-default resolution
│   └── cli.py              # the `cfbd` command
├── src/cfb_reports/        # report layer
│   ├── recipes/            # team_season, matchup, betting_edge, recruiting_class
│   └── render/             # SVG chart components only — assembling the page
│                           #   itself is the model's job, via the
│                           #   `artifact-design` skill (see Division of labor)
├── skills/cfb-report/SKILL.md
├── data/cfbd.sqlite        # cache and raw archive (gitignored)
└── tests/
```

The skill is developed in-repo and symlinked to `~/.claude/skills/cfb-report`,
so edits take effect without a copy step.

### Endpoint catalog is generated, not hand-written

A build step downloads the versioned OpenAPI spec and emits a typed catalog.
Seventy-one endpoints averaging roughly eight parameters each is too much
surface to hand-maintain accurately, and hand-transcription produces silently
wrong parameter names — which CFBD returns as empty result sets rather than
errors. Regenerating after a CFBD version bump becomes a reviewable diff.

Feature gating is the deliberate exception: it is absent from the spec, so
`features.py` is hand-maintained and unit-tested against the endpoint list.

## Division of labor: code vs. model

Deterministic code owns fetching, caching, quota accounting, feature gating,
name resolution, metric computation, and chart rendering. The model owns recipe
selection, interpretation, narrative, and editorial judgment about what leads.

Concretely: **a recipe returns a data bundle plus pre-rendered chart SVGs, not a
finished page.** The model reads the bundle, writes the analysis, assembles the
page around the charts using the `artifact-design` skill, and publishes the
artifact. There is no `page_shell`-style helper in `render/` — page assembly
is the model's job end to end, not a function it calls.

Charts rendered by code are consistent, accessible, and correct on every run,
and the `dataviz` skill governs their palette and form. Prose generated by code
is filler. This split gives determinism to the parts that benefit from it and a
model to the part that is genuinely a judgment call. The rejected alternative —
a recipe that emits a complete page — leaves the model writing a paragraph atop
a report it had no hand in shaping.

## Data flow

```
prompt
  → model matches a recipe
  → cfbd report team-season --team Michigan --year 2024 --dry-run
  → feature check → cost preview: "9 calls, 6 cached, 3 new · 412 remaining"
  → execute → responses persist to SQLite
  → recipe.build() → bundle + SVGs
  → model writes analysis → Artifact publish
```

### Recipe protocol

```python
class Recipe(Protocol):
    name: str
    requires: frozenset[str]        # feature flags; absent → fail before spending
    enriches: frozenset[str]        # feature flags; absent → skip and disclose
    def declare(self, params) -> list[Call]: ...   # what it would fetch; no I/O
    def build(self, responses) -> Bundle: ...      # pure transform; no I/O
```

Separating `declare()` from `build()` buys three things at once: accurate cost
preview before spending a call, cache-hit prediction, and a `build()` that unit
tests against fixtures without a network.

### Off-recipe prompts

Prompts that match no recipe fall through to ad-hoc composition: the model
selects endpoints from the catalog directly, with the same cost preview, cache,
and feature checks. It must ask before exceeding a configurable per-report call
budget.

## Cache

Keyed on `(endpoint, normalized params)`, storing response body and fetch
timestamp. SQLite — one file, no server, and it doubles as a raw-data archive
that can be re-analyzed for zero API calls.

ETags are deliberately not stored, because conditional revalidation is billed
at full price (see above). Freshness is TTL-driven only.

A single global TTL is wrong for this API: it would either re-fetch immutable
2019 games or serve a stale live score. Tiers by volatility:

| Tier | Applies to | Policy |
|---|---|---|
| Immutable | Completed seasons — games, stats, drives, plays, past recruiting | Never expires |
| Reference | `/teams`, `/venues`, `/conferences`, `/plays/types`, `/stats/categories` | 30 days |
| Weekly | Current-season ratings, rankings, records, season stats | Until next Tuesday 06:00 ET |
| Live | `/lines` within 24h of kickoff | Bypass cache |

The live tier is nearly vacant on the free tier, since `/scoreboard` and
`/live/plays` are both gated. It exists for `/lines` and becomes meaningful on
a paid tier.

## Quota management

`GET /info` is the authoritative source and costs nothing, so it is polled
freely. Thresholds are computed from `usedCalls / monthlyLimit`:

- **75% consumed** — warn in output
- **90% consumed** — prominent warning
- **95% consumed** — refuse and ask for explicit confirmation

Warnings include `resetAt`, so "412 remaining, resets in 26 days" is expressible
rather than a bare count.

`cfbd usage` surfaces the `/info/usage` per-endpoint breakdown, so the question
"what burned my calls" is answerable — with the caveat above that those totals
include unbilled introspection calls and are not a spend figure.

No tier limit appears as a literal anywhere in the codebase.

## Name and season resolution

`/teams` carries alternate names and abbreviations. It is fetched once, cached
in the reference tier, and used to resolve inputs like "Michigan", "UM", or
"Wolverines" to a canonical school before any query is built. Unresolvable names
are an error, not an empty query.

**The default season is the most recent season with data, not the current
calendar year.** On 2026-08-06 the 2026 season has not kicked off; defaulting to
`year=2026` returns empty results that read as a bug.

Resolved concretely: query `/calendar?year=<current>` — a cheap, cacheable call
— and if it returns no weeks that have begun, fall back to `year - 1`. The
result is cached in the weekly tier. This is preferred over hardcoding a
season-start date, which would drift, and over probing `/games`, which is a
heavier response for the same answer.

## Error handling

Errors surface loudly and specifically. No silent fallbacks, no partial results
presented as complete.

| Condition | Behavior |
|---|---|
| `CFBD_API_KEY` unset | Message pointing to `collegefootballdata.com/key`; no traceback |
| 401 | Report invalid key; do not retry |
| 429 or Cloudflare block | Back off and report; never hammer — retrying converts a hiccup into a ~10-minute lockout |
| Required feature unavailable | Fail before spending any call; name the feature and the tier providing it |
| Optional feature unavailable | Proceed; disclose the omitted enrichment in the report |
| Empty result | Disambiguated by the resolver: "no data for Michigan in 2026" versus "no team named Michgan" |
| Quota exhausted | Refuse, report remaining and `resetAt`; never return partial data as if complete |

## Testing

`build()` is pure, so the majority of tests run against recorded fixtures with
no network. Because every response already persists to SQLite, **fixtures are a
byproduct of normal use** rather than hand-written files.

- Unit: each recipe's `build()` against fixtures
- Unit: cache expiry behavior per tier
- Unit: quota threshold transitions at 75 / 90 / 95%, computed from real
  `/info` field names
- Unit: feature gating — required-missing fails before any call, optional-
  missing proceeds and discloses
- Unit: `features.py` map references only endpoints that exist in the catalog
- Unit: resolver — aliases, unresolvable names, season defaulting
- End-to-end: exactly one test against the live API, appropriate restraint on a
  1,000-call budget

## Investigations

All design-time investigations are resolved and recorded above:

| Question | Resolution | Method |
|---|---|---|
| `/info` and `/info/usage` response shapes | Recorded verbatim | Live call, free-tier key |
| Is introspection billed? | No | Positive control: `GET /teams` decremented, `/info` did not |
| Is a 304 billed? | Yes, at full price | `scripts/probe-304.sh` against `/conferences` |

`scripts/probe-304.sh` is retained so the 304 finding can be re-tested cheaply
if CFBD's billing behavior changes.

## Credential handling

The client resolves `CFBD_API_KEY` in order: a `op://` secret reference
resolved via the 1Password CLI if one is configured, then a gitignored `.env`
at the repository root, then a plain environment variable. Switching between
them is configuration, not code.

`.env` is gitignored and `.env.example` documents the shape. The key is never
logged, echoed, or included in error messages.

## Risks

| Risk | Mitigation |
|---|---|
| Recipe layer over-designed before real use | Build `team-season` end-to-end and use it before writing the other three |
| CFBD starts billing introspection | Confirmed unbilled today via positive control, but not documented as a guarantee. Quota polling is behind one module; add local counting there if `usedCalls` stops tracking observed behavior |
| Feature map drifts as CFBD changes gating | Gating failures surface as API errors, not silence; a test asserts every mapped endpoint exists in the generated catalog |
| CFBD ships a breaking spec version | Catalog is generated from a versioned URL; a bump is a reviewable diff |
| Basketball usage silently drains budget | Documented in the skill; `/info.sharedPool` is surfaced by `cfbd usage` |

## Out of scope

- MCP server — later cycle, built as a thin adapter over `cfbd_core`. It must
  expose a small number of tools (roughly `list_endpoints` / `query` / `usage`
  plus the recipes), never one tool per endpoint.
- CFBD basketball endpoints
- The GraphQL API, which requires Patreon tier 3
- Any write or mutation operation; the API is read-only for our purposes
