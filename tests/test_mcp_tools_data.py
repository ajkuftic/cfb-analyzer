import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from cfb_mcp.tools import register_data_tools
from cfbd_core.cache import Cache
from cfbd_core.client import Client

INFO = json.loads((Path(__file__).parent / "fixtures" / "info.json").read_text())
NOW = datetime(2026, 8, 6, 12, 0, tzinfo=UTC)
TEAMS = [
    {"school": "Michigan", "mascot": "Wolverines", "abbreviation": "MICH",
     "alternateNames": ["U-M"], "conference": "Big Ten"},
]


def build(tmp_path, **payloads):
    def handler(request):
        path = request.url.path
        if path in payloads:
            body = payloads[path]
        elif path == "/info":
            body = INFO
        elif path == "/info/usage":
            # Default trailing-usage response for tests that call the `usage`
            # tool without caring about the breakdown itself.
            body = {"totals": {}, "topEndpoints": []}
        else:
            body = []
        return httpx.Response(200, json=body)

    def factory():
        return Client(api_key="k", cache=Cache(tmp_path / "c.sqlite"),
                      transport=httpx.MockTransport(handler), clock=lambda: NOW)

    server = MCPServer(name="test", version="0.0.0")
    register_data_tools(server, factory)
    return server


def payload(result):
    """CallToolResult carries JSON in its first TextContent block."""
    return json.loads(result.content[0].text)


@pytest.mark.anyio
async def test_registers_five_tools(tmp_path):
    names = {t.name for t in await build(tmp_path).list_tools()}
    assert names == {"query", "estimate", "usage", "list_endpoints", "resolve_team"}


@pytest.mark.anyio
async def test_query_returns_endpoint_data(tmp_path):
    server = build(tmp_path, **{"/games": [{"id": 7}]})
    assert payload(await server.call_tool("query", {"endpoint": "/games",
                                                    "params": {"year": 2019}})) == [{"id": 7}]


@pytest.mark.anyio
async def test_query_rejects_a_bad_parameter_before_spending(tmp_path):
    # server.call_tool() is a direct pass-through with no is_error conversion —
    # that conversion lives in the request handler above it, exercised by the
    # HTTP-level tests in Task 6/10. Here the handler's raised exception
    # propagates as ToolError, wrapping the original message.
    server = build(tmp_path, **{"/games": [{"id": 7}]})
    with pytest.raises(ToolError, match="does not accept"):
        await server.call_tool("query", {"endpoint": "/games", "params": {"yr": 2019}})


@pytest.mark.anyio
async def test_query_rejects_an_unknown_endpoint(tmp_path):
    with pytest.raises(ToolError):
        await build(tmp_path).call_tool("query", {"endpoint": "/nope"})


@pytest.mark.anyio
async def test_estimate_reports_cost_without_fetching(tmp_path):
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return httpx.Response(200, json=INFO if request.url.path == "/info" else [])

    def factory():
        return Client(api_key="k", cache=Cache(tmp_path / "c.sqlite"),
                      transport=httpx.MockTransport(handler), clock=lambda: NOW)

    server = MCPServer(name="t", version="0.0.0")
    register_data_tools(server, factory)
    out = payload(await server.call_tool(
        "estimate", {"calls": [{"endpoint": "/games", "params": {"year": 2019}}]}))
    assert out["to_fetch"] == 1
    assert "/games" not in seen


@pytest.mark.anyio
async def test_estimate_surfaces_gated_calls(tmp_path):
    out = payload(await build(tmp_path).call_tool(
        "estimate", {"calls": [{"endpoint": "/wepa/team/season", "params": {"year": 2019}}]}))
    assert out["gated"] == ["/wepa/team/season"]
    assert out["to_fetch"] == 0


@pytest.mark.anyio
async def test_usage_reports_quota(tmp_path):
    out = payload(await build(tmp_path).call_tool("usage", {}))
    assert out["remaining"] == 999
    assert out["tier"] == "Free"
    assert out["features"] == []


@pytest.mark.anyio
async def test_usage_accepts_a_days_parameter_and_returns_the_trailing_breakdown(tmp_path):
    usage_payload = {
        "window": {"start": "2026-01-01T00:00:00Z", "end": "2026-01-08T00:00:00Z"},
        "totals": {"requests": 12, "cfbRequests": 12, "cbbRequests": 0, "uniqueEndpoints": 3},
        "topEndpoints": [{"api": "cfb", "endpoint": "/games", "requests": 5}],
    }
    server = build(tmp_path, **{"/info/usage": usage_payload})
    out = payload(await server.call_tool("usage", {"days": 3}))
    assert out["trailing_days"] == 3
    assert out["trailing_requests"] == 12
    assert out["top_endpoints"] == [{"api": "cfb", "endpoint": "/games", "requests": 5}]


@pytest.mark.anyio
async def test_usage_default_days_is_seven(tmp_path):
    out = payload(await build(tmp_path).call_tool("usage", {}))
    assert out["trailing_days"] == 7


@pytest.mark.anyio
async def test_usage_never_leaks_the_api_key(tmp_path):
    text = (await build(tmp_path).call_tool("usage", {})).content[0].text
    assert "k" * 8 not in text


@pytest.mark.anyio
async def test_list_endpoints_returns_the_catalog(tmp_path):
    out = payload(await build(tmp_path).call_tool("list_endpoints", {}))
    assert len(out) == 71
    games = next(e for e in out if e["path"] == "/games")
    assert games["tag"] == "games"
    assert "year" in games["params"]


@pytest.mark.anyio
async def test_list_endpoints_filters_by_tag(tmp_path):
    out = payload(await build(tmp_path).call_tool("list_endpoints", {"tag": "ratings"}))
    assert out
    assert {e["tag"] for e in out} == {"ratings"}


@pytest.mark.anyio
async def test_resolve_team_canonicalizes_an_alias(tmp_path):
    out = payload(await build(tmp_path, **{"/teams": TEAMS}).call_tool(
        "resolve_team", {"name": "MICH"}))
    assert out["school"] == "Michigan"
    assert out["conference"] == "Big Ten"


@pytest.mark.anyio
async def test_resolve_team_returns_suggestions_on_a_miss(tmp_path):
    with pytest.raises(ToolError, match="Michgan"):
        await build(tmp_path, **{"/teams": TEAMS}).call_tool(
            "resolve_team", {"name": "Michgan"})
