---
name: cfb-report
description: Use when the user asks for college football analysis, team season reviews, matchup previews, roster or recruiting breakdowns, or any question answerable from CollegeFootballData — generates a data bundle with charts and publishes an HTML artifact.
---

# CFB Report

The CLI path below is absolute on purpose: it works from any working
directory, and so does its cache. Re-run `scripts/install-skill.sh` if the
repository ever moves.

Generate college football reports from CollegeFootballData, published as HTML artifacts.

## Before anything else

Check the budget. It is free and costs no quota:

```bash
/Users/ajkuftic/Claude/cfb-analyzer/.venv/bin/cfbd info
```

The free tier is 1,000 calls per month, **shared with CFBD's basketball API**.
If `features` shows `none`, opponent-adjusted metrics are unavailable and
reports will say so.

## Always dry-run first

```bash
/Users/ajkuftic/Claude/cfb-analyzer/.venv/bin/cfbd report team-season --team Michigan --year 2024 --dry-run
```

Before the cost preview, the CLI prints the team and year it actually
resolved to, e.g. `team-season · Michigan · 2024` — check this matches what
the user asked for. Then it prints `N calls, N cached, N new · N remaining`
without spending anything toward the report itself (resolving the team name
does spend one `/teams` call the first time; see below). Show the cost
preview to the user before running a report that needs more than a few new
calls. A cached report costs nothing — re-runs are free.

`--year` is optional. Omit it and the CLI defaults to the most recent season
that has actually started, using the CFBD calendar — not the calendar year.
In August, the upcoming season exists on the calendar but has no games yet,
so defaulting to `datetime.now().year` would silently return empty results;
the resolved-year line above is how you confirm which season you got.

## Run a report

```bash
/Users/ajkuftic/Claude/cfb-analyzer/.venv/bin/cfbd report team-season --team Michigan --year 2024
```

Returns JSON with three keys:

- `sections` — computed data (record, advanced stats, PPA, ratings, roster)
- `charts` — pre-rendered SVG strings, ready to embed
- `notes` — **disclosures you must surface in the report**

## Your job versus the tool's

The tool fetches, computes, and renders charts. **You write the analysis.**
Read `sections`, decide what actually matters for this team and season, and
write it. Do not just narrate the numbers back — interpret them.

Assemble the page and publish with the Artifact tool. Embed the `charts` SVGs
inline; they are self-contained and already theme-aware. Load the
`artifact-design` skill before writing the page, and `dataviz` if you add
charts of your own.

## Notes are not optional

Anything in `notes` must appear in the report. They cover omitted enrichments
and incomplete data — for example, that three offensive linemen have no listed
weight, so the line total covers only the players who do. **A total without its
denominator is how a plausible number turns out to be wrong.**

## Ad-hoc questions

For anything no recipe covers, query endpoints directly:

```bash
/Users/ajkuftic/Claude/cfb-analyzer/.venv/bin/cfbd get /roster team=Michigan year=2024
/Users/ajkuftic/Claude/cfb-analyzer/.venv/bin/cfbd get /games year=2024 team=Michigan
```

`cfbd get` validates parameters against the API's own catalog before spending a
call, so a typo fails loudly instead of returning an empty array.

**Budget discipline:** one team is one call. A conference-wide comparison is
one call per team — the Big Ten is 18. Dry-run first, and tell the user the
cost before spending it.

## Data quirks worth knowing

- Roster rows are occasionally near-empty, carrying only `id` and `recruitIds`.
  Always check denominators before aggregating.
- Hometown lat/long is populated for about 96% of players — good enough to map.
- `recruitIds` covers about 65% of a roster; treat joins to recruiting data as
  optional.
- CFBD misspells `totalOpportunies` in advanced stats. That is upstream.
- CFBD itself matches team names literally and returns an empty array for an
  unrecognized one, not an error. `cfbd report` resolves `--team` against the
  real `/teams` list before fetching anything else, so a typo like `Michgan`
  fails loudly with suggestions instead of silently producing an empty
  report. This does not apply to `cfbd get` — that command passes parameters
  straight through, so validate names yourself when using it directly.
