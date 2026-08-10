import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from cfb_mcp.tools import register_recipe_tools
from cfbd_core.cache import Cache
from cfbd_core.client import Client

FIX = Path(__file__).parent / "fixtures"
INFO = json.loads((FIX / "info.json").read_text())
NOW = datetime(2026, 8, 6, 12, 0, tzinfo=UTC)
TEAMS = [
    {"school": "Michigan", "mascot": "Wolverines", "abbreviation": "MICH",
     "alternateNames": ["U-M"], "conference": "Big Ten"},
    {"school": "Ohio State", "mascot": "Buckeyes", "abbreviation": "OSU",
     "alternateNames": [], "conference": "Big Ten"},
]


def build(tmp_path, routes=None):
    routes = routes or {}

    def handler(request):
        p = request.url.path
        if p == "/info":
            return httpx.Response(200, json=INFO)
        if p == "/teams":
            return httpx.Response(200, json=TEAMS)
        return httpx.Response(200, json=routes.get(p, []))

    def factory():
        return Client(api_key="k", cache=Cache(tmp_path / "c.sqlite"),
                      transport=httpx.MockTransport(handler), clock=lambda: NOW)

    server = MCPServer(name="t", version="0.0.0")
    register_recipe_tools(server, factory)
    return server


def payload(result):
    return json.loads(result.content[0].text)


@pytest.mark.anyio
async def test_registers_three_recipe_tools(tmp_path):
    names = {t.name for t in await build(tmp_path).list_tools()}
    assert names == {"team_season", "matchup", "recruiting_class"}


@pytest.mark.anyio
async def test_team_season_returns_the_three_bundle_keys(tmp_path):
    out = payload(await build(tmp_path).call_tool(
        "team_season", {"team": "Michigan", "year": 2024}))
    assert set(out) == {"sections", "charts", "notes"}


@pytest.mark.anyio
async def test_team_season_resolves_an_alias_before_fetching(tmp_path):
    seen = {}

    def handler(request):
        p = request.url.path
        seen.setdefault(p, []).append(dict(request.url.params))
        if p == "/info":
            return httpx.Response(200, json=INFO)
        if p == "/teams":
            return httpx.Response(200, json=TEAMS)
        return httpx.Response(200, json=[])

    def factory():
        return Client(api_key="k", cache=Cache(tmp_path / "c.sqlite"),
                      transport=httpx.MockTransport(handler), clock=lambda: NOW)

    server = MCPServer(name="t", version="0.0.0")
    register_recipe_tools(server, factory)
    await server.call_tool("team_season", {"team": "MICH", "year": 2024})
    assert seen["/games"][0]["team"] == "Michigan"


@pytest.mark.anyio
async def test_unresolvable_team_is_an_error_not_an_empty_report(tmp_path):
    # See the Verified SDK facts table: server.call_tool() propagates a
    # handler's raised exception as ToolError rather than setting is_error.
    with pytest.raises(ToolError, match="Michgan"):
        await build(tmp_path).call_tool("team_season", {"team": "Michgan", "year": 2024})


@pytest.mark.anyio
async def test_matchup_resolves_both_teams(tmp_path):
    out = payload(await build(tmp_path).call_tool(
        "matchup", {"team1": "MICH", "team2": "OSU", "year": 2024}))
    assert set(out) == {"sections", "charts", "notes"}


@pytest.mark.anyio
async def test_recruiting_class_runs(tmp_path):
    out = payload(await build(tmp_path).call_tool(
        "recruiting_class", {"team": "Michigan", "year": 2024}))
    assert set(out) == {"sections", "charts", "notes"}


@pytest.mark.anyio
async def test_notes_are_present_and_disclose_the_gated_enrichment(tmp_path):
    out = payload(await build(tmp_path).call_tool(
        "team_season", {"team": "Michigan", "year": 2024}))
    assert any("adjustedMetrics" in n for n in out["notes"])


@pytest.mark.anyio
async def test_over_budget_run_is_refused(tmp_path):
    # max_calls of 1 against a recipe that declares eight uncached calls.
    with pytest.raises(ToolError, match="(?i)budget"):
        await build(tmp_path).call_tool(
            "team_season", {"team": "Michigan", "year": 2024, "max_calls": 1})
