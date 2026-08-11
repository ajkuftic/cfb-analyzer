"""The eight tool handlers.

Every tool routes through the existing Client, so caching, quota accounting,
feature gating and parameter validation apply identically whether a call
arrives over MCP or through the CLI. This module owns no domain logic.

Handlers take a client_factory rather than a Client so tests can inject a
mock transport, mirroring how cfb_cli does it.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from cfb_reports.recipes.base import run
from cfb_reports.recipes.matchup import Matchup
from cfb_reports.recipes.recruiting_class import RecruitingClass
from cfb_reports.recipes.team_season import TeamSeason
from cfbd_core import catalog
from cfbd_core.client import Client
from cfbd_core.resolve import TeamResolver, current_season

ClientFactory = Callable[[], Client]


def register_data_tools(server: Any, client_factory: ClientFactory) -> None:
    """Register the five data and discovery tools."""

    @server.tool(
        name="query",
        description=(
            "Fetch any CFBD endpoint. Parameters are validated against the API's own "
            "catalog and feature-gated before a call is spent, so a typo fails here "
            "rather than returning a silently empty result."
        ),
    )
    async def query(endpoint: str, params: dict[str, Any] | None = None) -> Any:
        # A list return value gets split by the SDK into one content block per
        # element rather than one JSON blob for the whole array; pre-serializing
        # to a string keeps a list-shaped endpoint result intact as a single block.
        return json.dumps(client_factory().get(endpoint, params or {}))

    @server.tool(
        name="estimate",
        description=(
            "Preview what a set of calls would cost without spending anything. "
            "Returns total, cached, to_fetch, remaining, and any calls unavailable "
            "on this tier."
        ),
    )
    async def estimate(calls: list[dict[str, Any]]) -> dict[str, Any]:
        client = client_factory()
        pairs = [(c["endpoint"], c.get("params") or {}) for c in calls]
        e = client.estimate(pairs)
        return {"total": e.total, "cached": e.cached, "to_fetch": e.to_fetch,
                "remaining": e.remaining, "gated": list(e.gated)}

    @server.tool(
        name="usage",
        description="Current tier, monthly limit, calls used and remaining, reset date, "
                    "which paid features this key has, and (via `days`) a trailing "
                    "per-endpoint call breakdown. The breakdown includes unbilled "
                    "introspection calls and is not a spend figure by itself — "
                    "`used`/`remaining` above are authoritative for spend.",
    )
    async def usage(days: int = 7) -> dict[str, Any]:
        client = client_factory()
        q = client.info()
        trailing = client.usage(days)
        return {"tier": q.tier_name, "limit": q.monthly_limit, "used": q.used,
                "remaining": q.remaining, "reset_at": q.reset_at.isoformat(),
                "shared_with_basketball": q.shared_pool, "features": sorted(q.features),
                "trailing_days": days,
                "trailing_requests": trailing.get("totals", {}).get("requests"),
                "top_endpoints": trailing.get("topEndpoints", [])}

    @server.tool(
        name="list_endpoints",
        description="The CFBD endpoint catalog: every path with its parameters and which "
                    "are required. Optionally filtered to one tag.",
        # Force unstructured output: with structured output on, the SDK validates
        # the pre-serialized JSON string below against a `list[...]` output schema
        # derived from the return annotation and rejects it. Unstructured mode
        # skips that validation and emits our string as a single text block
        # instead of splitting a raw list into one block per element.
        structured_output=False,
    )
    async def list_endpoints(tag: str | None = None) -> list[dict[str, Any]]:
        # Same list-splitting concern as `query` above: serialize to one block.
        return json.dumps([
            {"path": e.path, "tag": e.tag, "params": e.params}
            for e in catalog.endpoints().values()
            if tag is None or e.tag == tag
        ])

    @server.tool(
        name="resolve_team",
        description=(
            "Canonicalize a team name. CFBD matches names literally and returns an "
            "empty array for an unknown one rather than an error, so resolve before "
            "querying. Raises with close matches when the name is unknown."
        ),
    )
    async def resolve_team(name: str) -> dict[str, Any]:
        record = TeamResolver.from_client(client_factory()).record(name)
        return {"school": record["school"], "conference": record.get("conference"),
                "mascot": record.get("mascot"), "abbreviation": record.get("abbreviation")}


def resolve_params(client: Client, team: str, year: int | None) -> tuple[str, int]:
    """Canonicalize a team and default the season, as `cfbd report` does."""
    canonical = TeamResolver.from_client(client).canonical(team)
    resolved = year if year is not None else current_season(client, now=datetime.now(UTC))
    return canonical, resolved


def register_recipe_tools(server: Any, client_factory: ClientFactory) -> None:
    """Register the three report recipes.

    Each resolves the team and defaults the season before declaring calls, so an
    unrecognized name fails loudly instead of producing an empty-looking report.
    The per-run budget applies here because this is where one invocation fans
    out across many endpoints.
    """

    def _bundle(bundle) -> dict[str, Any]:
        return {"sections": bundle.sections, "charts": bundle.charts, "notes": bundle.notes}

    @server.tool(
        name="team_season",
        description=(
            "Season review for one team: record, advanced stats, PPA, ratings, and the "
            "full roster with geocoded hometowns. Costs 8 calls uncached. Surface every "
            "entry in `notes` — they are data-quality disclosures."
        ),
    )
    async def team_season(team: str, year: int | None = None,
                          max_calls: int | None = None) -> dict[str, Any]:
        client = client_factory()
        canonical, season = resolve_params(client, team, year)
        bundle = run(TeamSeason(), client, {"team": canonical, "year": season},
                     max_calls=max_calls)
        return _bundle(bundle)

    @server.tool(
        name="matchup",
        description=(
            "Head-to-head preview: all-time series record plus a side-by-side efficiency "
            "comparison for the given season. Costs 9 calls uncached."
        ),
    )
    async def matchup(team1: str, team2: str, year: int | None = None,
                      max_calls: int | None = None) -> dict[str, Any]:
        client = client_factory()
        a, season = resolve_params(client, team1, year)
        b, _ = resolve_params(client, team2, season)
        bundle = run(Matchup(), client, {"team1": a, "team2": b, "year": season},
                     max_calls=max_calls)
        return _bundle(bundle)

    @server.tool(
        name="recruiting_class",
        description=(
            "Recruiting class rank and star distribution, returning production, national "
            "talent rank, and NFL draft outcomes. Costs 5 calls uncached."
        ),
    )
    async def recruiting_class(team: str, year: int | None = None,
                               max_calls: int | None = None) -> dict[str, Any]:
        client = client_factory()
        canonical, season = resolve_params(client, team, year)
        bundle = run(RecruitingClass(), client, {"team": canonical, "year": season},
                     max_calls=max_calls)
        return _bundle(bundle)
