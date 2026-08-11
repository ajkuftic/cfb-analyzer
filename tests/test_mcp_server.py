import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from cfb_mcp.auth import HEALTH_PATH
from cfb_mcp.server import build_app, build_server, main
from cfb_mcp.settings import TOKEN_VAR, Settings
from cfbd_core.cache import Cache
from cfbd_core.client import Client

INFO = json.loads((Path(__file__).parent / "fixtures" / "info.json").read_text())
NOW = datetime(2026, 8, 6, 12, 0, tzinfo=UTC)
TOKEN = "z" * 32


def factory_for(tmp_path):
    def handler(request):
        return httpx.Response(200, json=INFO if request.url.path == "/info" else [])

    def factory():
        return Client(api_key="k", cache=Cache(tmp_path / "c.sqlite"),
                      transport=httpx.MockTransport(handler), clock=lambda: NOW)

    return factory


@pytest.mark.anyio
async def test_server_registers_all_eight_tools(tmp_path):
    names = {t.name for t in await build_server(factory_for(tmp_path)).list_tools()}
    assert names == {"team_season", "matchup", "recruiting_class", "query",
                     "estimate", "usage", "list_endpoints", "resolve_team"}


@pytest.mark.anyio
async def test_tool_schemas_use_snake_case_input_schema(tmp_path):
    # The SDK exposes input_schema, not the wire protocol's inputSchema.
    tool = next(t for t in await build_server(factory_for(tmp_path)).list_tools()
                if t.name == "team_season")
    assert "team" in tool.input_schema["properties"]
    assert tool.input_schema["required"] == ["team"]


def test_instructions_reach_the_server(tmp_path):
    assert "you write the analysis" in build_server(factory_for(tmp_path)).instructions.lower()


def test_health_is_reachable_without_a_token(tmp_path):
    app = build_app(Settings(token=TOKEN), factory_for(tmp_path))
    r = TestClient(app).get(HEALTH_PATH)
    assert r.status_code == 200


def test_mcp_endpoint_requires_a_token(tmp_path):
    app = build_app(Settings(token=TOKEN), factory_for(tmp_path))
    assert TestClient(app).post("/mcp", json={}).status_code == 401


def test_main_refuses_to_start_without_a_token(capsys):
    code = main(env={})
    assert code != 0
    assert TOKEN_VAR in capsys.readouterr().err


def test_main_refuses_a_short_token(capsys):
    code = main(env={TOKEN_VAR: "short"})
    assert code != 0
    assert "32" in capsys.readouterr().err


def test_main_never_prints_the_token(capsys):
    main(env={TOKEN_VAR: "abc"})
    assert "abc" not in capsys.readouterr().err


def test_layering_nothing_below_imports_cfb_mcp():
    import pathlib

    for pkg in ("cfbd_core", "cfb_reports"):
        for path in pathlib.Path("src", pkg).rglob("*.py"):
            assert "cfb_mcp" not in path.read_text(), f"{path} imports cfb_mcp"
