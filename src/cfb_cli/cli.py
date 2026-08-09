"""Command-line interface.

This package sits above both cfbd_core and cfb_reports and is the only place
allowed to import them together. Keeping it out of cfbd_core is what lets the
core stay reusable by a future MCP server without dragging in report rendering.

`client_factory` is injectable so tests can supply a mock transport without
touching the network or a real key.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from cfb_reports.recipes.base import run
from cfb_reports.recipes.betting_edge import BettingEdge
from cfb_reports.recipes.matchup import Matchup
from cfb_reports.recipes.recruiting_class import RecruitingClass
from cfb_reports.recipes.team_season import TeamSeason
from cfbd_core.client import Client
from cfbd_core.errors import CFBDError
from cfbd_core.resolve import TeamResolver, current_season

#: Recipes the `report` command can run. `needs_opponent` marks the ones whose
#: params are a pair of teams rather than a single team.
RECIPES = {
    TeamSeason.name: (TeamSeason, False),
    Matchup.name: (Matchup, True),
    BettingEdge.name: (BettingEdge, False),
    RecruitingClass.name: (RecruitingClass, False),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cfbd", description="CollegeFootballData API client")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("info", help="Show tier, quota, and available features")

    usage = sub.add_parser("usage", help="Show trailing per-endpoint usage")
    usage.add_argument("--days", type=int, default=7, help="Trailing days (max 31)")

    get = sub.add_parser("get", help="Fetch an endpoint")
    get.add_argument("endpoint", help="Endpoint path, e.g. /games")
    get.add_argument("params", nargs="*", help="key=value pairs")
    get.add_argument(
        "--dry-run", action="store_true", help="Show whether this is cached, without spending"
    )

    report = sub.add_parser("report", help="Run a report recipe")
    report.add_argument("recipe", help=f"One of: {', '.join(sorted(RECIPES))}")
    report.add_argument("--team", required=True)
    report.add_argument("--vs", default=None, help="Opponent, required by the matchup recipe")
    report.add_argument(
        "--year",
        type=int,
        default=None,
        help="Season year. Defaults to the most recent season with data.",
    )
    report.add_argument(
        "--dry-run", action="store_true", help="Show the call cost without spending any"
    )
    report.add_argument(
        "--max-calls",
        type=int,
        default=None,
        help="Refuse if the run would spend more than this. Defaults to CFBD_MAX_CALLS (25).",
    )

    return parser


def _parse_params(pairs: list[str]) -> dict[str, Any]:
    params: dict[str, Any] = {}
    for pair in pairs:
        if "=" not in pair:
            raise CFBDError(f"Parameter {pair!r} must be in key=value form.")
        key, _, value = pair.partition("=")
        params[key] = int(value) if value.lstrip("-").isdigit() else value
    return params


def _cmd_info(client: Client) -> int:
    quota = client.info()
    print(quota.describe())
    enabled = ", ".join(sorted(quota.features)) if quota.features else "none"
    print(f"features enabled: {enabled}")
    return 0


def _cmd_usage(client: Client, days: int) -> int:
    payload = client.usage(days)
    totals = payload.get("totals", {})
    print(f"requests logged over {days}d: {totals.get('requests', 0)}")
    print(f"  cfb: {totals.get('cfbRequests', 0)}   cbb: {totals.get('cbbRequests', 0)}")
    print("note: these totals include /info calls, which are NOT billed —")
    print("      use `cfbd info` for authoritative spend.")
    for entry in payload.get("topEndpoints", []):
        print(f"  {entry['requests']:>5}  {entry['endpoint']}")
    return 0


def _cmd_get(client: Client, endpoint: str, pairs: list[str], dry_run: bool = False) -> int:
    params = _parse_params(pairs)
    if dry_run:
        # Validates and feature-gates without fetching, so a typo or a gated
        # endpoint fails here rather than after a call is spent.
        print(client.estimate([(endpoint, params)]).describe())
        return 0
    print(json.dumps(client.get(endpoint, params), indent=2))
    return 0


def _cmd_report(
    client: Client,
    name: str,
    team: str,
    year: int | None,
    dry_run: bool,
    opponent: str | None = None,
    max_calls: int | None = None,
) -> int:
    if name not in RECIPES:
        raise CFBDError(f"Unknown recipe {name!r}. Available: {', '.join(sorted(RECIPES))}")
    recipe_cls, needs_opponent = RECIPES[name]
    if needs_opponent and not opponent:
        raise CFBDError(f"Recipe {name!r} needs an opponent. Pass --vs <team>.")
    if opponent and not needs_opponent:
        raise CFBDError(f"Recipe {name!r} does not take --vs.")

    # Resolve before spending any recipe calls: CFBD matches team names
    # literally and returns an empty array for an unknown one rather than an
    # error, so an unresolved name must fail here instead of surfacing as a
    # silently empty report. Same rationale for the year default: the
    # calendar year is not necessarily a season with data yet.
    resolver = TeamResolver.from_client(client)
    canonical_team = resolver.canonical(team)
    resolved_year = year if year is not None else current_season(client, now=datetime.now(UTC))

    if needs_opponent:
        canonical_opponent = resolver.canonical(opponent)
        params: dict[str, Any] = {
            "team1": canonical_team,
            "team2": canonical_opponent,
            "year": resolved_year,
        }
        print(f"{name} · {canonical_team} vs {canonical_opponent} · {resolved_year}",
              file=sys.stderr)
    else:
        params = {"team": canonical_team, "year": resolved_year}
        print(f"{name} · {canonical_team} · {resolved_year}", file=sys.stderr)

    result = run(recipe_cls(), client, params, dry_run=dry_run, max_calls=max_calls)
    if dry_run:
        print(result.describe())
        return 0
    print(json.dumps({"sections": result.sections, "charts": result.charts,
                      "notes": result.notes}, indent=2, default=str))
    return 0


def main(
    argv: list[str] | None = None,
    *,
    client_factory: Callable[[], Client] = Client,
) -> int:
    args = build_parser().parse_args(argv)
    try:
        client = client_factory()
        match args.command:
            case "info":
                return _cmd_info(client)
            case "usage":
                return _cmd_usage(client, args.days)
            case "get":
                return _cmd_get(client, args.endpoint, args.params, args.dry_run)
            case "report":
                return _cmd_report(
                    client,
                    args.recipe,
                    args.team,
                    args.year,
                    args.dry_run,
                    opponent=args.vs,
                    max_calls=args.max_calls,
                )
    except CFBDError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
