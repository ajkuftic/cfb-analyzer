# College Football Data

Query and analyze college football data from CollegeFootballData (CFBD).

## Budget first — this is a metered API

The account has a monthly call limit shared with CFBD's basketball API. Call
`usage` to see tier, remaining calls and reset date. `usage` itself is free.

**Preview before you spend.** `estimate` reports what a set of calls would cost
without making any of them. Use it before anything that would fetch more than a
few new calls, and tell the user the cost before spending it.

**One team is one call.** A conference-wide sweep is one call per team — the Big
Ten is 18. A whole-FBS question is 130+, unless the endpoint accepts a
`classification` parameter that returns everything at once. Check for that
before looping over teams.

Cached calls cost nothing. A completed season never changes, so re-running a
report for a past year is free.

## Division of labor

The tools fetch, compute, and render charts. **You write the analysis.**

Read `sections`, decide what actually matters, and write it. Do not narrate the
numbers back — interpret them. The charts in `charts` are self-contained SVG
strings, already theme-aware; embed them directly.

## Notes are not optional

Every recipe returns `notes`. **Anything in `notes` must appear in your report.**
They are data-quality disclosures — linemen with no listed weight, recruits with
no star rating, an enrichment unavailable on this tier.

A total without its denominator is how a plausible number turns out to be wrong.
An average over only the players who happened to have data reads as
authoritative and is not.

## Resolve names before querying

CFBD matches team names literally and returns an empty array for an unknown
name rather than an error — so a typo yields an empty report that looks like a
data gap. The recipe tools resolve names for you. `query` does not: call
`resolve_team` first when you are unsure.

## Data quirks worth knowing

- Postseason weeks restart at 1, so a bowl game collides with the season opener
  unless you consider `seasonType`.
- `/draft/picks` keys the college by `school`; its `team` parameter means the
  NFL club.
- `/teams/matchup` returns an object rather than an array, and omits the
  `startYear`/`endYear` its schema advertises.
- CFBD misspells `totalOpportunies` in advanced season stats. That is upstream;
  match their spelling.
- Roster rows are occasionally near-empty, carrying only `id` and `recruitIds`.
  Check denominators before aggregating.
