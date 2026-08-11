# CFB MCP Server Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Expose the CFBD client as an MCP server over Streamable HTTP, packaged as a multi-arch container published to Docker Hub, replacing the `cfb-report` skill.

**Architecture:** A fourth top-level package, `src/cfb_mcp/`, layered like `cfb_cli` — above both `cfbd_core` and `cfb_reports`, importing either, imported by neither. It owns transport, auth and tool schemas, and no domain logic: every tool routes through the existing `Client`, so caching, quota, feature gating and validation apply identically whether a call arrives over MCP or the CLI.

**Tech Stack:** Python 3.12+, `mcp` 2.x SDK (brings `starlette` and `uvicorn` transitively), existing `httpx`. Docker multi-stage build, GitHub Actions with buildx.

**Spec:** `docs/superpowers/specs/2026-08-09-cfb-mcp-server-design.md`

## Verified SDK facts — do not re-derive these

The MCP Python SDK reorganized at 2.0. These were confirmed by running against the installed package; several contradict older tutorials.

| Fact | Value |
|---|---|
| Installed version | `mcp` 2.0.0 |
| **`mcp.server.fastmcp` does not exist** | `FastMCP` was removed. The high-level class is `mcp.server.mcpserver.MCPServer`. |
| Constructor | `MCPServer(name=..., title=..., description=..., instructions=..., version=...)` — `instructions` is a first-class argument, readable back as `server.instructions` |
| Tool registration | `@server.tool(name=..., description=...)` decorator. **Both async and sync handlers work.** Type hints generate the JSON schema; parameters without defaults become `required`. |
| **Schema attribute is snake_case** | `Tool.input_schema`, **not** `inputSchema`. Using the wire-protocol spelling raises `AttributeError`. |
| Calling a tool | `await server.call_tool(name, args)` returns `CallToolResult` with `.content` (list of `TextContent`), `.structured_content`, `.is_error` |
| Bad arguments (schema validation) | raise `mcp.server.mcpserver.exceptions.ToolError` |
| **A handler's own raised exception, called via `server.call_tool()`** | **Propagates as `ToolError`, wrapping the original.** `.is_error` is never set by this path — `server.call_tool()` is a direct pass-through with no conversion. Unit tests that call a handler this way must use `pytest.raises(ToolError)`, not `result.is_error`. |
| **The same exception over a real request (HTTP, or any real MCP client)** | **Does become `CallToolResult(is_error=True, content=[TextContent(text=str(e))])`.** The conversion lives in `MCPServer._handle_call_tool`, the request handler wired to the transport — a layer above `server.call_tool()`. This is what a real client sees, and what `streamable_http_app()` + `TestClient`/live HTTP requests exercise correctly. |
| HTTP app | `server.streamable_http_app(streamable_http_path="/mcp", host=...)` returns a **Starlette** app whose only route is `/mcp` |
| Extra routes | `@server.custom_route(path, methods)` decorator |
| DNS-rebinding guard | `TransportSecuritySettings(enable_dns_rebinding_protection=..., allowed_hosts=[...], allowed_origins=[...])` from `mcp.server.transport_security` |

**Why we do not use the SDK's built-in auth.** `MCPServer` accepts a `token_verifier`, but it raises `ValueError` unless `auth: AuthSettings` is also supplied, and `AuthSettings` is OAuth-shaped — `issuer_url`, `resource_server_url`, `required_scopes`, client registration and revocation options. Wiring a static shared secret through it would mean fabricating an issuer URL and advertising OAuth metadata endpoints that do not exist. Plain Starlette middleware is the honest fit. Do not "fix" this by switching to `token_verifier`.

## Global Constraints

- **`cfbd_core` must never import `cfb_reports`; neither may import `cfb_mcp`.** `cfb_mcp` and `cfb_cli` sit above both. A test enforces this.
- **The server refuses to start without a valid token.** Unset, empty, or shorter than 32 characters → exit non-zero with a message naming the variable. Never boot unauthenticated.
- **Token comparison uses `secrets.compare_digest`**, never `==`.
- **The API key and the bearer token never appear** in a log line, an error body, an exception message, or the image.
- **Exactly one unauthenticated path: `GET /health`.** It returns bare liveness and reveals nothing — no version, no tier, no indication whether a token is configured.
- Errors crash loudly. No silent fallbacks, no partial results presented as complete.
- Tests assert through public APIs. The default suite never touches the network.
- Python 3.12+ (environment runs 3.14).
- Container listens on `0.0.0.0:8756` internally; documented publish is `-p 127.0.0.1:8756:8756`.
- Docker Hub repository is `ajkuftic/cfb-mcp`.

## File Structure

| File | Responsibility |
|---|---|
| `src/cfb_mcp/__init__.py` | Package marker |
| `src/cfb_mcp/settings.py` | Server settings from environment, with refuse-to-start validation |
| `src/cfb_mcp/auth.py` | Bearer-token Starlette middleware, `/health` exempt |
| `src/cfb_mcp/tools.py` | The eight tool handlers |
| `src/cfb_mcp/instructions.md` | Guidance delivered at connect (packaged data) |
| `src/cfb_mcp/server.py` | Builds the `MCPServer` and the Starlette app |
| `src/cfb_mcp/__main__.py` | `python -m cfb_mcp`, the container entrypoint |
| `Dockerfile` | Multi-stage, non-root, healthcheck |
| `.dockerignore` | Excludes `.env`, `data/`, `.venv`, tests |
| `docker-compose.yml` | Example invocation reading secrets from the environment |
| `.github/workflows/docker.yml` | Test, then build and push multi-arch images |
| `archive/cfb-report-skill/` | The retired skill and its installer |
| `scripts/uninstall-skill.sh` | Removes the two symlinks the old installer created |

---

### Task 1: Server settings with refuse-to-start validation

**Files:**
- Create: `src/cfb_mcp/__init__.py`, `src/cfb_mcp/settings.py`, `tests/test_mcp_settings.py`
- Modify: `pyproject.toml` (add the `mcp` dependency)

**Interfaces:**
- Consumes: `cfbd_core.errors.CFBDError`
- Produces: `Settings` frozen dataclass with `.token`, `.host`, `.port`, `.path`; `Settings.from_env(env=None) -> Settings`; `MIN_TOKEN_LENGTH: int`; `TOKEN_VAR: str`; `ConfigurationError` (subclass of `CFBDError`)

- [ ] **Step 1: Add the dependency to `pyproject.toml`**

Change the `dependencies` line to:

```toml
dependencies = ["httpx>=0.27", "mcp>=2.0,<3.0"]
```

Then install it:

```bash
.venv/bin/pip install -q -e ".[dev]"
```

- [ ] **Step 2: Write the failing test — `tests/test_mcp_settings.py`**

```python
import pytest

from cfb_mcp.settings import MIN_TOKEN_LENGTH, TOKEN_VAR, ConfigurationError, Settings

GOOD = "t" * MIN_TOKEN_LENGTH


def test_reads_a_valid_token():
    assert Settings.from_env({TOKEN_VAR: GOOD}).token == GOOD


def test_missing_token_refuses():
    # A server that boots unauthenticated is one nobody notices.
    with pytest.raises(ConfigurationError) as exc:
        Settings.from_env({})
    assert TOKEN_VAR in str(exc.value)


def test_empty_token_refuses():
    with pytest.raises(ConfigurationError):
        Settings.from_env({TOKEN_VAR: ""})


def test_whitespace_only_token_refuses():
    with pytest.raises(ConfigurationError):
        Settings.from_env({TOKEN_VAR: "   "})


def test_short_token_refuses_so_a_placeholder_cannot_become_auth():
    with pytest.raises(ConfigurationError) as exc:
        Settings.from_env({TOKEN_VAR: "changeme"})
    assert str(MIN_TOKEN_LENGTH) in str(exc.value)


def test_error_message_never_contains_the_token():
    secret = "s" * 8
    with pytest.raises(ConfigurationError) as exc:
        Settings.from_env({TOKEN_VAR: secret})
    assert secret not in str(exc.value)


def test_defaults():
    s = Settings.from_env({TOKEN_VAR: GOOD})
    assert s.host == "0.0.0.0"
    assert s.port == 8756
    assert s.path == "/mcp"


def test_port_override():
    assert Settings.from_env({TOKEN_VAR: GOOD, "CFB_MCP_PORT": "9000"}).port == 9000


def test_non_integer_port_refuses():
    with pytest.raises(ConfigurationError):
        Settings.from_env({TOKEN_VAR: GOOD, "CFB_MCP_PORT": "http"})


def test_out_of_range_port_refuses():
    with pytest.raises(ConfigurationError):
        Settings.from_env({TOKEN_VAR: GOOD, "CFB_MCP_PORT": "70000"})
```

- [ ] **Step 3: Run the test to verify it fails**

Run: `.venv/bin/pytest tests/test_mcp_settings.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'cfb_mcp'`

- [ ] **Step 4: Create the package marker**

```bash
mkdir -p src/cfb_mcp
touch src/cfb_mcp/__init__.py
```

- [ ] **Step 5: Write `src/cfb_mcp/settings.py`**

```python
"""Server settings, resolved from the environment at startup.

Validation happens once, before the server binds a port. A misconfigured
server must fail to start rather than run in a degraded state — an
unauthenticated MCP server holding an API key is exactly the failure nobody
notices until the quota is gone.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from cfbd_core.errors import CFBDError

TOKEN_VAR = "CFB_MCP_TOKEN"

#: Long enough that a hand-typed placeholder cannot become production auth.
MIN_TOKEN_LENGTH = 32


class ConfigurationError(CFBDError):
    """The server is misconfigured and must not start."""


@dataclass(frozen=True, slots=True)
class Settings:
    token: str
    host: str = "0.0.0.0"
    port: int = 8756
    path: str = "/mcp"

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Settings:
        environ = os.environ if env is None else env

        token = (environ.get(TOKEN_VAR) or "").strip()
        if not token:
            raise ConfigurationError(
                f"{TOKEN_VAR} is not set. The server will not start without a bearer "
                f"token. Generate one with: python -c "
                f"'import secrets; print(secrets.token_urlsafe(32))'"
            )
        if len(token) < MIN_TOKEN_LENGTH:
            # The length is reported; the value never is.
            raise ConfigurationError(
                f"{TOKEN_VAR} must be at least {MIN_TOKEN_LENGTH} characters "
                f"(got {len(token)})."
            )

        raw_port = (environ.get("CFB_MCP_PORT") or "8756").strip()
        try:
            port = int(raw_port)
        except ValueError as exc:
            raise ConfigurationError(f"CFB_MCP_PORT must be an integer, got {raw_port!r}.") from exc
        if not 1 <= port <= 65535:
            raise ConfigurationError(f"CFB_MCP_PORT must be 1-65535, got {port}.")

        return cls(token=token, host=environ.get("CFB_MCP_HOST") or "0.0.0.0", port=port)
```

- [ ] **Step 6: Run the test to verify it passes**

Run: `.venv/bin/pytest tests/test_mcp_settings.py -q`
Expected: PASS — 10 passed

- [ ] **Step 7: Run the full suite for regressions**

Run: `.venv/bin/pytest -q`
Expected: all previously passing tests still pass.

- [ ] **Step 8: Commit**

```bash
git add pyproject.toml src/cfb_mcp/ tests/test_mcp_settings.py
git commit -m "feat: MCP server settings with refuse-to-start validation"
```

---

### Task 2: Bearer-token middleware

**Files:**
- Create: `src/cfb_mcp/auth.py`, `tests/test_mcp_auth.py`

**Interfaces:**
- Consumes: `Settings` from Task 1
- Produces: `BearerAuthMiddleware(app, *, token: str, exempt_paths: frozenset[str] = EXEMPT_PATHS)`; `EXEMPT_PATHS: frozenset[str]`; `HEALTH_PATH: str`

**Note:** the middleware is plain Starlette ASGI middleware, not the SDK's `token_verifier` — see the Verified SDK facts table for why.

- [ ] **Step 1: Write the failing test — `tests/test_mcp_auth.py`**

```python
import pytest
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from cfb_mcp.auth import HEALTH_PATH, BearerAuthMiddleware

TOKEN = "k" * 32


def build(token: str = TOKEN) -> TestClient:
    async def ok(request):
        return PlainTextResponse("protected")

    async def health(request):
        return PlainTextResponse("ok")

    app = Starlette(routes=[Route("/mcp", ok, methods=["GET", "POST"]),
                            Route(HEALTH_PATH, health, methods=["GET"])])
    app.add_middleware(BearerAuthMiddleware, token=token)
    return TestClient(app)


def test_correct_token_passes():
    r = build().get("/mcp", headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200
    assert r.text == "protected"


def test_missing_header_rejected():
    assert build().get("/mcp").status_code == 401


def test_wrong_token_rejected():
    r = build().get("/mcp", headers={"Authorization": "Bearer " + "x" * 32})
    assert r.status_code == 401


def test_wrong_scheme_rejected():
    r = build().get("/mcp", headers={"Authorization": f"Basic {TOKEN}"})
    assert r.status_code == 401


def test_bearer_scheme_is_case_insensitive():
    # RFC 7235 says the scheme is case-insensitive; clients vary.
    r = build().get("/mcp", headers={"Authorization": f"bearer {TOKEN}"})
    assert r.status_code == 200


def test_token_is_not_echoed_in_the_rejection():
    r = build().get("/mcp", headers={"Authorization": "Bearer hunter2hunter2hunter2hunter2hunt"})
    assert "hunter2" not in r.text


def test_configured_token_is_not_leaked_on_rejection():
    r = build().get("/mcp")
    assert TOKEN not in r.text


def test_health_is_reachable_without_a_token():
    # The container healthcheck must not need the secret; putting it in
    # HEALTHCHECK would expose it via `docker inspect`.
    r = build().get(HEALTH_PATH)
    assert r.status_code == 200


def test_health_reveals_nothing_beyond_liveness():
    body = build().get(HEALTH_PATH).text.lower()
    for leak in ("token", "version", "tier", "key", "cfbd"):
        assert leak not in body


def test_only_health_is_exempt():
    from cfb_mcp.auth import EXEMPT_PATHS

    assert EXEMPT_PATHS == frozenset({HEALTH_PATH})


def test_comparison_is_constant_time():
    import inspect

    from cfb_mcp import auth

    source = inspect.getsource(auth)
    assert "compare_digest" in source
    assert "token ==" not in source
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/bin/pytest tests/test_mcp_auth.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'cfb_mcp.auth'`

- [ ] **Step 3: Write `src/cfb_mcp/auth.py`**

```python
"""Bearer-token authentication.

Plain Starlette middleware rather than the SDK's `token_verifier`, which
requires OAuth `AuthSettings` — an issuer URL, a resource server URL, scopes —
and would mean advertising OAuth metadata endpoints this server does not have.

Exactly one path is exempt: the health endpoint, so the container healthcheck
does not need the secret. Anything in HEALTHCHECK is visible in
`docker inspect`.
"""

from __future__ import annotations

import secrets

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

HEALTH_PATH = "/health"
EXEMPT_PATHS = frozenset({HEALTH_PATH})


class BearerAuthMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, *, token: str, exempt_paths: frozenset[str] = EXEMPT_PATHS) -> None:
        super().__init__(app)
        self._token = token
        self._exempt = exempt_paths

    async def dispatch(self, request: Request, call_next):
        if request.url.path in self._exempt:
            return await call_next(request)

        header = request.headers.get("authorization", "")
        scheme, _, presented = header.partition(" ")
        # Constant-time: a plain == leaks the token a byte at a time to anyone
        # who can measure response latency.
        if scheme.lower() != "bearer" or not secrets.compare_digest(presented, self._token):
            # The response names neither the presented value nor the expected one.
            return JSONResponse({"error": "unauthorized"}, status_code=401,
                                headers={"WWW-Authenticate": "Bearer"})
        return await call_next(request)
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `.venv/bin/pytest tests/test_mcp_auth.py -q`
Expected: PASS — 11 passed

- [ ] **Step 5: Commit**

```bash
git add src/cfb_mcp/auth.py tests/test_mcp_auth.py
git commit -m "feat: bearer-token middleware with a single exempt health path"
```

---

### Task 3: Data and discovery tools

**Files:**
- Create: `src/cfb_mcp/tools.py`, `tests/test_mcp_tools_data.py`

**Interfaces:**
- Consumes: `cfbd_core.client.Client`, `cfbd_core.catalog`, `cfbd_core.resolve.TeamResolver`, `cfbd_core.errors`
- Produces: `register_data_tools(server, client_factory) -> None`; handler functions `query`, `estimate`, `usage`, `list_endpoints`, `resolve_team`

**Design note:** handlers take a `client_factory` callable rather than a `Client`, so tests inject a mock-transport client and production injects the real one. Same pattern as `cfb_cli`'s `client_factory`.

- [ ] **Step 1: Write the failing test — `tests/test_mcp_tools_data.py`**

```python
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
        body = payloads.get(request.url.path, INFO if request.url.path == "/info" else [])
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
```

- [ ] **Step 2: Add the anyio fixture to `tests/conftest.py`**

Create `tests/conftest.py` (it does not exist yet):

```python
import pytest


@pytest.fixture
def anyio_backend():
    """Run async tests on asyncio only; the SDK needs no trio coverage here."""
    return "asyncio"
```

- [ ] **Step 3: Run the test to verify it fails**

Run: `.venv/bin/pytest tests/test_mcp_tools_data.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'cfb_mcp.tools'`

- [ ] **Step 4: Write `src/cfb_mcp/tools.py`**

```python
"""The eight tool handlers.

Every tool routes through the existing Client, so caching, quota accounting,
feature gating and parameter validation apply identically whether a call
arrives over MCP or through the CLI. This module owns no domain logic.

Handlers take a client_factory rather than a Client so tests can inject a
mock transport, mirroring how cfb_cli does it.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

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
        return client_factory().get(endpoint, params or {})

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
                    "and which paid features this key has.",
    )
    async def usage() -> dict[str, Any]:
        q = client_factory().info()
        return {"tier": q.tier_name, "limit": q.monthly_limit, "used": q.used,
                "remaining": q.remaining, "reset_at": q.reset_at.isoformat(),
                "shared_with_basketball": q.shared_pool, "features": sorted(q.features)}

    @server.tool(
        name="list_endpoints",
        description="The CFBD endpoint catalog: every path with its parameters and which "
                    "are required. Optionally filtered to one tag.",
    )
    async def list_endpoints(tag: str | None = None) -> list[dict[str, Any]]:
        return [
            {"path": e.path, "tag": e.tag, "params": e.params}
            for e in catalog.endpoints().values()
            if tag is None or e.tag == tag
        ]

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
```

- [ ] **Step 5: Run the test to verify it passes**

Run: `.venv/bin/pytest tests/test_mcp_tools_data.py -q`
Expected: PASS — 12 passed

- [ ] **Step 6: Run the full suite**

Run: `.venv/bin/pytest -q`
Expected: no regressions.

- [ ] **Step 7: Commit**

```bash
git add src/cfb_mcp/tools.py tests/test_mcp_tools_data.py tests/conftest.py
git commit -m "feat: MCP data and discovery tools"
```

---

### Task 4: Recipe tools

**Files:**
- Modify: `src/cfb_mcp/tools.py` (add `register_recipe_tools`)
- Create: `tests/test_mcp_tools_recipes.py`

**Interfaces:**
- Consumes: `resolve_params` and `ClientFactory` from Task 3; `cfb_reports.recipes.base.run`; `TeamSeason`, `Matchup`, `RecruitingClass`
- Produces: `register_recipe_tools(server, client_factory) -> None`

- [ ] **Step 1: Write the failing test — `tests/test_mcp_tools_recipes.py`**

```python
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
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/bin/pytest tests/test_mcp_tools_recipes.py -q`
Expected: FAIL — `ImportError: cannot import name 'register_recipe_tools'`

- [ ] **Step 3: Append to `src/cfb_mcp/tools.py`**

Add these imports at the top of the file, beside the existing ones:

```python
from cfb_reports.recipes.base import run
from cfb_reports.recipes.matchup import Matchup
from cfb_reports.recipes.recruiting_class import RecruitingClass
from cfb_reports.recipes.team_season import TeamSeason
```

Then append this function:

```python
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
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `.venv/bin/pytest tests/test_mcp_tools_recipes.py -q`
Expected: PASS — 8 passed

- [ ] **Step 5: Run the full suite**

Run: `.venv/bin/pytest -q`
Expected: no regressions.

- [ ] **Step 6: Commit**

```bash
git add src/cfb_mcp/tools.py tests/test_mcp_tools_recipes.py
git commit -m "feat: MCP recipe tools for team-season, matchup and recruiting-class"
```

---

### Task 5: Instructions delivered at connect

**Files:**
- Create: `src/cfb_mcp/instructions.md`, `tests/test_mcp_instructions.py`
- Modify: `pyproject.toml` (package the markdown file as data)

**Interfaces:**
- Produces: `cfb_mcp.instructions.load_instructions() -> str` in a new module `src/cfb_mcp/instructions.py`

**Why this matters:** the MCP server cannot assume the `cfb-report` skill is installed. This file *is* the guidance, and it is what makes the server able to replace the skill.

- [ ] **Step 1: Write `src/cfb_mcp/instructions.md`**

```markdown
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
```

- [ ] **Step 2: Write the failing test — `tests/test_mcp_instructions.py`**

```python
from cfb_mcp.instructions import load_instructions


def test_instructions_are_packaged_and_non_empty():
    # Shipping an empty string would silently strip the server's guidance.
    text = load_instructions()
    assert len(text) > 500


def test_instructions_carry_the_load_bearing_rules():
    text = load_instructions().lower()
    for rule in ("estimate", "notes", "resolve_team", "one team is one call"):
        assert rule in text


def test_instructions_state_the_division_of_labor():
    assert "you write the analysis" in load_instructions().lower()


def test_instructions_are_cached_after_first_read():
    assert load_instructions() is load_instructions()
```

- [ ] **Step 3: Run the test to verify it fails**

Run: `.venv/bin/pytest tests/test_mcp_instructions.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'cfb_mcp.instructions'`

- [ ] **Step 4: Write `src/cfb_mcp/instructions.py`**

```python
"""Guidance delivered to the model at connect.

The MCP server cannot assume the cfb-report skill is installed — in another
client, or on another machine, it will not be. This file is the guidance, and
carrying it here is what lets the server replace the skill rather than depend
on one sitting beside it.
"""

from __future__ import annotations

from functools import cache
from importlib.resources import files


@cache
def load_instructions() -> str:
    """Read the packaged instructions. Cached; the file never changes at runtime."""
    return files("cfb_mcp").joinpath("instructions.md").read_text(encoding="utf-8")
```

- [ ] **Step 5: Package the markdown as data in `pyproject.toml`**

Add this section after `[tool.setuptools.packages.find]`:

```toml
[tool.setuptools.package-data]
cfb_mcp = ["instructions.md"]
```

- [ ] **Step 6: Run the test to verify it passes**

Run: `.venv/bin/pytest tests/test_mcp_instructions.py -q`
Expected: PASS — 4 passed

- [ ] **Step 7: Commit**

```bash
git add src/cfb_mcp/instructions.md src/cfb_mcp/instructions.py \
        tests/test_mcp_instructions.py pyproject.toml
git commit -m "feat: server instructions delivered at connect"
```

---

### Task 6: Server assembly and entrypoint

**Files:**
- Create: `src/cfb_mcp/server.py`, `src/cfb_mcp/__main__.py`, `tests/test_mcp_server.py`

**Interfaces:**
- Consumes: `Settings` (Task 1), `BearerAuthMiddleware`, `HEALTH_PATH` (Task 2), `register_data_tools`, `register_recipe_tools` (Tasks 3-4), `load_instructions` (Task 5)
- Produces: `build_server(client_factory=None) -> MCPServer`; `build_app(settings, client_factory=None) -> Starlette`; `main(argv=None) -> int`

- [ ] **Step 1: Write the failing test — `tests/test_mcp_server.py`**

```python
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
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/bin/pytest tests/test_mcp_server.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'cfb_mcp.server'`

- [ ] **Step 3: Write `src/cfb_mcp/server.py`**

```python
"""Server construction.

Owns transport, auth and tool registration — no domain logic. The MCP endpoint
and the health endpoint are the only two routes; everything else the server
does happens through tools.
"""

from __future__ import annotations

import sys
from collections.abc import Callable

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse

from cfb_mcp.auth import HEALTH_PATH, BearerAuthMiddleware
from cfb_mcp.instructions import load_instructions
from cfb_mcp.settings import ConfigurationError, Settings
from cfb_mcp.tools import register_data_tools, register_recipe_tools
from cfbd_core.client import Client

SERVER_NAME = "cfb-analyzer"
SERVER_VERSION = "0.2.0"


def build_server(client_factory: Callable[[], Client] | None = None) -> MCPServer:
    """Construct the MCP server with all eight tools and its instructions."""
    server = MCPServer(
        name=SERVER_NAME,
        version=SERVER_VERSION,
        instructions=load_instructions(),
    )
    factory = client_factory or Client
    register_recipe_tools(server, factory)
    register_data_tools(server, factory)
    return server


def build_app(settings: Settings, client_factory: Callable[[], Client] | None = None) -> Starlette:
    """Wrap the MCP app with auth and a health route."""
    server = build_server(client_factory)

    @server.custom_route(HEALTH_PATH, methods=["GET"])
    async def health(request):
        # Bare liveness. Nothing about version, tier, or whether auth is
        # configured — this is the one unauthenticated surface.
        return PlainTextResponse("ok")

    app = server.streamable_http_app(
        streamable_http_path=settings.path,
        host=settings.host,
        transport_security=TransportSecuritySettings(
            # A browser on this machine could otherwise be tricked into
            # reaching a localhost server via a rebound DNS name.
            enable_dns_rebinding_protection=True,
            allowed_hosts=["127.0.0.1", "localhost", f"127.0.0.1:{settings.port}",
                           f"localhost:{settings.port}"],
        ),
    )
    app.add_middleware(BearerAuthMiddleware, token=settings.token)
    return app


def main(argv: list[str] | None = None, *, env: dict[str, str] | None = None) -> int:
    """Entrypoint. Validates configuration before binding a port."""
    try:
        settings = Settings.from_env(env)
    except ConfigurationError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    import uvicorn

    uvicorn.run(build_app(settings), host=settings.host, port=settings.port,
                log_level="info", access_log=False)
    return 0
```

- [ ] **Step 4: Write `src/cfb_mcp/__main__.py`**

```python
"""`python -m cfb_mcp` — the container entrypoint."""

from cfb_mcp.server import main

if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 5: Run the test to verify it passes**

Run: `.venv/bin/pytest tests/test_mcp_server.py -q`
Expected: PASS — 9 passed

- [ ] **Step 6: Run the full suite and lint**

```bash
.venv/bin/pytest -q
.venv/bin/ruff check src tests scripts
```
Expected: all pass, lint clean.

- [ ] **Step 7: Verify it actually starts and serves**

```bash
CFB_MCP_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))') \
  .venv/bin/python -m cfb_mcp &
sleep 3
curl -s -o /dev/null -w 'health: %{http_code}\n' http://127.0.0.1:8756/health
curl -s -o /dev/null -w 'mcp unauthenticated: %{http_code}\n' -X POST http://127.0.0.1:8756/mcp
kill %1
```
Expected: `health: 200` and `mcp unauthenticated: 401`.

- [ ] **Step 8: Commit**

```bash
git add src/cfb_mcp/server.py src/cfb_mcp/__main__.py tests/test_mcp_server.py
git commit -m "feat: assemble the MCP server with auth, health and instructions"
```

---

### Task 7: Container image

**Files:**
- Create: `Dockerfile`, `.dockerignore`, `docker-compose.yml`

**Interfaces:**
- Consumes: `python -m cfb_mcp` from Task 6

- [ ] **Step 1: Write `.dockerignore`**

```
.git
.github
.venv
data
reports
archive
docs
tests
*.sqlite
.env
.env.*
!.env.example
__pycache__
*.py[cod]
.pytest_cache
.ruff_cache
.superpowers
```

- [ ] **Step 2: Write `Dockerfile`**

```dockerfile
# syntax=docker/dockerfile:1

FROM python:3.12-slim AS build
WORKDIR /app
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY pyproject.toml README.md* ./
COPY src ./src
RUN pip install --no-cache-dir .

FROM python:3.12-slim AS runtime
LABEL org.opencontainers.image.source="https://github.com/ajkuftic/cfb-analyzer" \
      org.opencontainers.image.description="MCP server for CollegeFootballData" \
      org.opencontainers.image.licenses="MIT"

# Non-root: the process needs no privileges beyond writing its cache volume.
RUN useradd --create-home --uid 10001 cfb
COPY --from=build /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    CFBD_CACHE_DIR=/data \
    CFB_MCP_HOST=0.0.0.0 \
    CFB_MCP_PORT=8756

RUN mkdir -p /data && chown cfb:cfb /data
VOLUME ["/data"]
USER cfb
EXPOSE 8756

# Polls the unauthenticated health route. It deliberately does not attempt an
# MCP handshake: that would require the bearer token here, and anything in
# HEALTHCHECK is visible in `docker inspect`.
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8756/health', timeout=2).status==200 else 1)"

ENTRYPOINT ["python", "-m", "cfb_mcp"]
```

- [ ] **Step 3: Write `docker-compose.yml`**

```yaml
# Example invocation. Secrets are read from the environment, never inlined —
# an inlined token would land in git and in shell history.
services:
  cfb-mcp:
    image: ajkuftic/cfb-mcp:stable
    container_name: cfb-mcp
    restart: unless-stopped
    # Loopback only. Publishing on 0.0.0.0 would expose an authenticated
    # CFBD client to the local network.
    ports:
      - "127.0.0.1:8756:8756"
    environment:
      CFBD_API_KEY: ${CFBD_API_KEY:?set CFBD_API_KEY}
      CFB_MCP_TOKEN: ${CFB_MCP_TOKEN:?set CFB_MCP_TOKEN}
      CFBD_CACHE_DIR: /data
    volumes:
      - cfb-cache:/data

volumes:
  cfb-cache:
```

- [ ] **Step 4: Build the image**

```bash
docker build -t cfb-mcp:local .
docker image inspect cfb-mcp:local --format 'size: {{.Size}} bytes, user: {{.Config.User}}'
```
Expected: builds successfully, `user: cfb`.

- [ ] **Step 5: Verify it refuses to start without a token**

```bash
docker run --rm cfb-mcp:local; echo "exit code: $?"
```
Expected: prints a message naming `CFB_MCP_TOKEN`, exit code 2. **The container must not start.**

- [ ] **Step 6: Verify it runs, serves, and rejects unauthenticated calls**

```bash
TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
docker run -d --name cfb-mcp-test -p 127.0.0.1:8756:8756 \
  -e CFB_MCP_TOKEN="$TOKEN" -e CFBD_API_KEY=dummy-key-for-startup-only \
  -v cfb-cache-test:/data cfb-mcp:local
sleep 5
curl -s -o /dev/null -w 'health: %{http_code}\n' http://127.0.0.1:8756/health
curl -s -o /dev/null -w 'unauthenticated: %{http_code}\n' -X POST http://127.0.0.1:8756/mcp
docker inspect --format 'health: {{.State.Health.Status}}' cfb-mcp-test
docker rm -f cfb-mcp-test && docker volume rm cfb-cache-test
```
Expected: `health: 200`, `unauthenticated: 401`, container health `healthy`.

- [ ] **Step 7: Confirm no secret is in the image**

```bash
docker run --rm cfb-mcp:local sh -c 'ls -la /app 2>/dev/null; find / -name ".env" -not -path "*/proc/*" 2>/dev/null | head'
```
Expected: no `.env` anywhere in the image.

- [ ] **Step 8: Commit**

```bash
git add Dockerfile .dockerignore docker-compose.yml
git commit -m "feat: multi-stage container image, non-root with a health route"
```

---

### Task 8: CI — build and publish to Docker Hub

**Files:**
- Create: `.github/workflows/docker.yml`

- [ ] **Step 1: Write `.github/workflows/docker.yml`**

```yaml
name: docker

on:
  push:
    branches: [main]
    tags: ["v*"]
  pull_request:
    branches: [main]

env:
  IMAGE: ajkuftic/cfb-mcp

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - name: Install
        run: pip install -e ".[dev]"
      - name: Lint
        run: ruff check src tests scripts
      - name: Test
        # The default suite is network-free; live tests stay deselected.
        run: pytest -q

  publish:
    # A failing suite must never reach Docker Hub.
    needs: test
    if: github.event_name == 'push'
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Derive tags
        id: meta
        uses: docker/metadata-action@v5
        with:
          images: ${{ env.IMAGE }}
          tags: |
            type=raw,value=dev,enable=${{ github.ref == 'refs/heads/main' }}
            type=raw,value=beta,enable=${{ contains(github.ref, '-beta.') }}
            type=raw,value=stable,enable=${{ startsWith(github.ref, 'refs/tags/v') && !contains(github.ref, '-') }}
            type=semver,pattern={{version}}
            type=sha,prefix=sha-,format=short

      - uses: docker/setup-qemu-action@v3
      - uses: docker/setup-buildx-action@v3

      - uses: docker/login-action@v3
        with:
          username: ${{ secrets.DOCKERHUB_USERNAME }}
          password: ${{ secrets.DOCKERHUB_TOKEN }}

      - name: Build and push
        uses: docker/build-push-action@v6
        with:
          context: .
          # arm64 matters: an amd64-only image runs under emulation on Apple silicon.
          platforms: linux/amd64,linux/arm64
          push: true
          tags: ${{ steps.meta.outputs.tags }}
          labels: ${{ steps.meta.outputs.labels }}
          cache-from: type=gha
          cache-to: type=gha,mode=max
```

- [ ] **Step 2: Validate the workflow parses**

```bash
python3 -c "import sys,yaml; yaml.safe_load(open('.github/workflows/docker.yml')); print('workflow YAML valid')"
```
Expected: `workflow YAML valid`. If `yaml` is missing, run `.venv/bin/pip install pyyaml` first.

- [ ] **Step 3: Confirm the tag logic covers every case**

Read the `Derive tags` step and confirm against this table. Do not skip — a wrong `enable` expression silently publishes the wrong tag.

| Ref | Tags produced |
|---|---|
| `refs/heads/main` | `dev`, `sha-<short>` |
| `refs/tags/v0.2.0-beta.1` | `beta`, `0.2.0-beta.1`, `sha-<short>` |
| `refs/tags/v0.2.0` | `stable`, `0.2.0`, `sha-<short>` |
| pull request | none — `publish` is skipped |

- [ ] **Step 4: Commit**

```bash
git add .github/workflows/docker.yml
git commit -m "ci: build and publish multi-arch images to Docker Hub"
```

- [ ] **Step 5: Tell the human partner what they must do**

CI cannot create its own credentials. Report that these two repository secrets are required before the workflow can push, and that the first push to `main` will fail at the login step until they exist:

- `DOCKERHUB_USERNAME`
- `DOCKERHUB_TOKEN` — a Docker Hub **access token**, not the account password

---

### Task 9: Archive the skill

**Files:**
- Move: `skills/cfb-report/` → `archive/cfb-report-skill/`
- Move: `scripts/install-skill.sh` → `archive/cfb-report-skill/install-skill.sh`
- Create: `archive/cfb-report-skill/README.md`, `scripts/uninstall-skill.sh`
- Modify: `docs/follow-ups.md`

- [ ] **Step 1: Move the skill and its installer**

```bash
mkdir -p archive/cfb-report-skill
git mv skills/cfb-report/SKILL.md archive/cfb-report-skill/SKILL.md
git mv scripts/install-skill.sh archive/cfb-report-skill/install-skill.sh
rmdir skills/cfb-report skills 2>/dev/null || true
```

- [ ] **Step 2: Write `archive/cfb-report-skill/README.md`**

```markdown
# cfb-report skill (retired 2026-08-10)

Superseded by the MCP server in `src/cfb_mcp/`.

The skill's real content was never the shell commands — it was the discipline:
dry-run before spending, surface every note, interpret rather than narrate, one
call per team. All of that now lives in `src/cfb_mcp/instructions.md`, which MCP
delivers to the model at connect, in any client, on any machine.

Kept rather than deleted so the guidance stays readable beside what replaced it.
It is not installed and not maintained. `install-skill.sh` is here for reference
only — running it would create symlinks into a path that no longer holds a live
skill.

To remove links a previous install created, run `scripts/uninstall-skill.sh`.
```

- [ ] **Step 3: Write `scripts/uninstall-skill.sh`**

```bash
#!/usr/bin/env bash
# Remove the symlinks the retired cfb-report installer created.
#
# The skill moved to archive/, so ~/.claude/skills/cfb-report now dangles.
# Removing it deliberately beats leaving a broken link to confuse a future
# reader. The `cfbd` CLI link is also removed; the CLI itself stays in the repo
# for local development.
set -euo pipefail

remove_link() {
  local target="$1"
  if [ -L "${target}" ]; then
    rm "${target}"
    echo "Removed symlink ${target}"
  elif [ -e "${target}" ]; then
    echo "Left ${target} alone: it exists and is not a symlink." >&2
  else
    echo "Nothing at ${target}"
  fi
}

remove_link "${HOME}/.claude/skills/cfb-report"
remove_link "${HOME}/.local/bin/cfbd"
echo
echo "The MCP server replaces the skill. See docker-compose.yml to run it."
```

- [ ] **Step 4: Make it executable and verify both scripts parse**

```bash
chmod +x scripts/uninstall-skill.sh
bash -n scripts/uninstall-skill.sh && echo "uninstall script syntax OK"
```
Expected: `uninstall script syntax OK`.

- [ ] **Step 5: Confirm nothing still references the moved paths**

```bash
grep -rn "skills/cfb-report\|install-skill.sh" --include="*.py" --include="*.toml" --include="*.yml" --include="*.md" . \
  | grep -v "^./archive/" | grep -v "^./docs/superpowers/" || echo "no live references remain"
```
Expected: `no live references remain`. Any hit outside `archive/` and the historical spec/plan documents must be updated.

- [ ] **Step 6: Record the retirement in `docs/follow-ups.md`**

Add this under the `## Resolved` heading:

```markdown
**The cfb-report skill is retired.** Its guidance moved into the MCP server's
`instructions`, which arrives at connect in any client rather than depending on
a skill installed on one machine. The skill is archived under
`archive/cfb-report-skill/`; `scripts/uninstall-skill.sh` removes the symlinks a
previous install created.
```

- [ ] **Step 7: Run the full suite**

Run: `.venv/bin/pytest -q`
Expected: no regressions — no test depends on the skill's location.

- [ ] **Step 8: Commit**

```bash
git add -A
git commit -m "chore: archive the cfb-report skill, superseded by the MCP server"
```

---

### Task 10: Live container verification and README

**Files:**
- Create: `tests/test_mcp_e2e.py`
- Modify: `README.md` (create it if absent)

**Note:** these tests are opt-in via the existing `live` marker and are excluded from the default suite.

- [ ] **Step 1: Write `tests/test_mcp_e2e.py`**

```python
"""Live container tests. Opt-in: `pytest -m live -k container`.

These build and run the real image. They spend no CFBD quota — the server is
started with a dummy API key and only its transport and auth are exercised.
"""

import json
import secrets
import subprocess
import time
import urllib.error
import urllib.request

import pytest

pytestmark = pytest.mark.live

IMAGE = "cfb-mcp:pytest"
PORT = 8757  # not 8756, so a running dev server does not collide


def sh(*args, **kw):
    return subprocess.run(args, capture_output=True, text=True, **kw)


@pytest.fixture(scope="module")
def image():
    build = sh("docker", "build", "-t", IMAGE, ".")
    assert build.returncode == 0, build.stderr[-2000:]
    return IMAGE


@pytest.fixture(scope="module")
def running(image):
    token = secrets.token_urlsafe(32)
    name = "cfb-mcp-pytest"
    sh("docker", "rm", "-f", name)
    run = sh("docker", "run", "-d", "--name", name,
             "-p", f"127.0.0.1:{PORT}:8756",
             "-e", f"CFB_MCP_TOKEN={token}",
             "-e", "CFBD_API_KEY=dummy-key-not-used-by-these-tests",
             image)
    assert run.returncode == 0, run.stderr
    for _ in range(30):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=1)
            break
        except Exception:
            time.sleep(1)
    else:
        logs = sh("docker", "logs", name).stdout
        sh("docker", "rm", "-f", name)
        pytest.fail(f"container never became healthy:\n{logs}")
    yield token
    sh("docker", "rm", "-f", name)


def test_container_refuses_to_start_without_a_token(image):
    # The most important container behavior: no token, no server.
    result = sh("docker", "run", "--rm", image)
    assert result.returncode != 0
    assert "CFB_MCP_TOKEN" in (result.stderr + result.stdout)


def test_health_is_reachable_without_auth(running):
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=5) as r:
        assert r.status == 200


def test_mcp_endpoint_rejects_an_unauthenticated_request(running):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/mcp", method="POST",
                                 data=b"{}", headers={"Content-Type": "application/json"})
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(req, timeout=5)
    assert exc.value.code == 401


def test_mcp_endpoint_accepts_the_configured_token(running):
    token = running
    body = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18",
                   "capabilities": {},
                   "clientInfo": {"name": "pytest", "version": "0"}},
    }).encode()
    req = urllib.request.Request(
        f"http://127.0.0.1:{PORT}/mcp", method="POST", data=body,
        headers={"Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream",
                 "Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=10) as r:
        assert r.status == 200
        payload = r.read().decode()
    # The handshake must carry the instructions — that is what replaces the skill.
    assert "instructions" in payload.lower()


def test_container_runs_as_a_non_root_user(running):
    out = sh("docker", "exec", "cfb-mcp-pytest", "id", "-u").stdout.strip()
    assert out == "10001"
```

- [ ] **Step 2: Verify the default suite still excludes them**

Run: `.venv/bin/pytest -q`
Expected: passes, with the live tests deselected. Note the deselected count.

- [ ] **Step 3: Run the live container tests**

Run: `.venv/bin/pytest -m live -k container_or_health_or_mcp -q`

If that selection is awkward, run the file directly:

Run: `.venv/bin/pytest tests/test_mcp_e2e.py -m live -q`
Expected: 5 passed. This builds the image, so allow a few minutes on the first run.

- [ ] **Step 4: Write `README.md`**

```markdown
# cfb-analyzer

A CollegeFootballData client, report recipes, and an MCP server that exposes
them to any MCP client.

## Running the MCP server

```bash
export CFBD_API_KEY=...                                    # collegefootballdata.com/key
export CFB_MCP_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
docker compose up -d
```

The server listens on `127.0.0.1:8756/mcp`. It binds to loopback deliberately:
it holds your API key and can spend your monthly quota, so it should not be
reachable from the network. Authentication is a bearer token, and **the server
refuses to start without one.**

Point your MCP client at `http://127.0.0.1:8756/mcp` with an
`Authorization: Bearer $CFB_MCP_TOKEN` header.

### Image tags

| Tag | What it is |
|---|---|
| `stable` | Latest release |
| `beta` | Latest prerelease |
| `dev` | Latest commit on `main` |
| `sha-<short>` | An exact commit, for pinning |

### Volumes

`/data` holds the response cache. Mount it — a completed season never changes,
so a persistent cache means re-running past reports costs nothing against a
metered API.

## Local development

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest              # network-free
.venv/bin/pytest -m live      # opt-in; spends a small amount of quota
```

The `cfbd` CLI remains the local interface:

```bash
.venv/bin/cfbd info
.venv/bin/cfbd report team-season --team Michigan --year 2024 --dry-run
```
```

- [ ] **Step 5: Run everything one last time**

```bash
.venv/bin/pytest -q
.venv/bin/ruff check src tests scripts
```
Expected: all pass, lint clean.

- [ ] **Step 6: Commit**

```bash
git add tests/test_mcp_e2e.py README.md
git commit -m "test: live container verification, and a README"
```

---

## Self-Review

**1. Spec coverage**

| Spec requirement | Task |
|---|---|
| `src/cfb_mcp/` layered above core and reports | 1, 6 (layering test) |
| Streamable HTTP transport | 6 |
| Bearer token + loopback bind | 2, 6, 7 |
| Refuse to start without a token | 1, 6, 7 (container), 10 (live) |
| Token ≥ 32 chars | 1 |
| `secrets.compare_digest` | 2 |
| Key and token never logged or in the image | 1, 2, 3, 7 |
| Exactly one unauthenticated path, `/health` | 2, 6 |
| Eight tools | 3, 4, 6 (asserts all eight) |
| Recipe tools resolve names and default the season | 4 |
| Call budget on recipe tools only | 4 |
| `instructions` at connect | 5, 6, 10 (asserts it survives the handshake) |
| Cache volume via `CFBD_CACHE_DIR` | 7 |
| Multi-stage, non-root, healthcheck | 7, 10 |
| Multi-arch `amd64,arm64` | 8 |
| Tag mapping dev/beta/stable/sha | 8 |
| Tests block a push to Docker Hub | 8 |
| Skill archived, not deleted | 9 |
| Uninstall step for the dangling symlinks | 9 |
| Live container smoke test | 10 |
| DNS-rebinding protection | 6 |

No gaps.

**2. Placeholder scan:** No TBDs. Every code step contains complete, runnable content. Task 4 and Task 9 modify existing files with exact text rather than a "similar to" reference.

**3. Type consistency:** `Settings(token, host, port, path)` is constructed the same way in Tasks 1 and 6. `BearerAuthMiddleware(app, *, token, exempt_paths)` matches between Task 2's definition and Task 6's `add_middleware` call. `register_data_tools(server, client_factory)` and `register_recipe_tools(server, client_factory)` share one signature shape across Tasks 3, 4 and 6. `load_instructions() -> str` is defined in Task 5 and consumed in Task 6. `Tool.input_schema` — snake_case — is used in Task 6's schema test, matching the verified SDK behavior rather than the wire-protocol spelling.

One correction applied during review: Task 6's `build_app` registers the health route via `@server.custom_route` **before** calling `streamable_http_app()`, since the route must exist on the server when the app is constructed. An earlier draft added it afterwards, which would have produced a 404 on `/health` and a permanently unhealthy container.
