---
name: cfb-report
description: Use when the user asks for college football analysis — team season reviews, matchup previews, betting/ATS analysis, recruiting classes, roster questions, or anything answerable from CollegeFootballData. Produces a data bundle with charts to publish as an HTML artifact.
---

# CFB Report

Generate college football reports from CollegeFootballData, published as HTML artifacts.

`cfbd` is on PATH and works from any working directory, as does its cache. If
the command is not found, run `scripts/install-skill.sh` in the repo.

## Before anything else

Check the budget. It is free and costs no quota:

```bash
cfbd info
```

The free tier is 1,000 calls per month, **shared with CFBD's basketball API**.
If `features` shows `none`, opponent-adjusted metrics are unavailable and
reports will say so.

## Always dry-run first

```bash
cfbd report team-season --team Michigan --year 2024 --dry-run
```

The CLI first prints the team and year it resolved to — `team-season · Michigan
· 2024` — so check that matches what the user asked for. Then it prints
`N calls, N cached, N new · N remaining` without spending anything toward the
report. Show that preview before running anything needing more than a few new
calls. A cached report costs nothing; re-runs are free.

`--year` is optional. Omitted, it defaults to the most recent season that has
actually started, from the CFBD calendar — not the calendar year. In August the
upcoming season exists on the calendar with no games played, so defaulting to
the current year would silently return empty results.

## The four recipes

```bash
cfbd report team-season      --team Michigan --year 2024
cfbd report matchup          --team Michigan --vs "Ohio State" --year 2024
cfbd report betting-edge     --team Michigan --year 2024
cfbd report recruiting-class --team Michigan --year 2024
```

| Recipe | Answers | Calls |
|---|---|---|
| `team-season` | How good was this team, and who was on it? Record, advanced stats, PPA, ratings, full roster with geocoded hometowns. | 8 |
| `matchup` | Who wins the history, and who is better now? All-time series plus a side-by-side efficiency comparison. Needs `--vs`. | 9 |
| `betting-edge` | Did the market price this team correctly? Per-game cover margins, ATS record, efficiency context. | 4 |
| `recruiting-class` | What is coming in, what is staying, what came out? Class rank and star distribution, returning production, national talent rank, NFL draft picks. | 5 |

Only `matchup` takes `--vs`, and it requires it. The others reject it.

Each returns JSON with three keys:

- `sections` — computed data
- `charts` — pre-rendered SVG strings, ready to embed
- `notes` — **disclosures you must surface in the report**

## Your job versus the tool's

The tool fetches, computes, and renders charts. **You write the analysis.**
Read `sections`, decide what actually matters, and write it. Do not narrate the
numbers back — interpret them.

Assemble the page and publish with the Artifact tool. Embed the `charts` SVGs
inline; they are self-contained and theme-aware. Load the `artifact-design`
skill before writing the page, and `dataviz` if you add charts of your own.

## Notes are not optional

Anything in `notes` must appear in the report. They carry data-quality
disclosures: linemen with no listed weight, games with no betting line,
recruits with no star rating, an enrichment unavailable on this tier.

**A total without its denominator is how a plausible number turns out to be
wrong.** A cover rate over the games that happened to have lines, or an
average lineman weight over the players who happened to have weights, reads as
authoritative and is not.

## Budget guard

A run refuses if it would spend more than 25 new calls, so one careless
command cannot drain the month. Raise it deliberately:

```bash
cfbd report team-season --team Michigan --year 2024 --max-calls 50
```

Or set `CFBD_MAX_CALLS` in `.env`. Cached calls do not count toward it.

## Ad-hoc questions

For anything no recipe covers:

```bash
cfbd get /roster team=Michigan year=2024 --dry-run   # cost first
cfbd get /roster team=Michigan year=2024
```

`--dry-run` validates parameters and checks tier availability without
spending, so a typo or a gated endpoint fails before it costs anything.

**Budget discipline:** one team is one call. A conference-wide sweep is one
call per team — the Big Ten is 18. Dry-run first and tell the user the cost.

## Data quirks worth knowing

- `cfbd report` resolves `--team` against the real `/teams` list, so `Michgan`
  fails loudly with suggestions. **`cfbd get` does not** — it passes parameters
  straight through, and CFBD returns an empty array for an unknown name rather
  than an error. Validate names yourself when using `get`.
- Roster rows are occasionally near-empty, carrying only `id` and `recruitIds`.
  Check denominators before aggregating.
- Hometown lat/long is populated for ~96% of players — good enough to map.
  `recruitIds` covers ~65%; treat joins to recruiting data as optional.
- CFBD numbers postseason weeks from 1 again, so a bowl game collides with the
  season opener unless `seasonType` is considered.
- `/draft/picks` keys the college by `school`; its `team` parameter means the
  NFL club.
- `/teams/matchup` returns an object, not an array, and omits `startYear` /
  `endYear` despite the spec advertising them.
- CFBD misspells `totalOpportunies` in advanced stats. That is upstream.
