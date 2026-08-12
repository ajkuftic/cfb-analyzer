# cfb-analyzer

A CollegeFootballData client, CLI, and report recipes, exposed to Claude Code
as the `cfb-report` skill.

## Install

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp .env.example .env   # then fill in CFBD_API_KEY
scripts/install-skill.sh
```

Get a free API key at [collegefootballdata.com/key](https://collegefootballdata.com/key).
The free tier is 1,000 calls/month, shared with CFBD's basketball API.

`install-skill.sh` symlinks `skills/cfb-report` into `~/.claude/skills/` and
the `cfbd` CLI into `~/.local/bin/`, both pointing back into this checkout so
edits take effect immediately. If `~/.local/bin` isn't on your `PATH`, the
script tells you what to add to your shell profile.

## Using it

Ask Claude Code for a college football report — team season reviews, matchup
previews, recruiting classes — and it invokes the `cfb-report` skill, which
uses the `cfbd` CLI to pull data and render an HTML artifact. See
[skills/cfb-report/SKILL.md](skills/cfb-report/SKILL.md) for what it covers
and how it manages your call budget.

The CLI also works standalone:

```bash
.venv/bin/cfbd info
.venv/bin/cfbd report team-season --team Michigan --year 2024 --dry-run
```

## Local development

```bash
.venv/bin/pytest              # network-free
.venv/bin/pytest -m live      # opt-in; spends a small amount of quota
.venv/bin/ruff check src tests scripts
```
