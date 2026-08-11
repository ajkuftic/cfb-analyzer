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
            # reaching a localhost server via a rebound DNS name. The port is
            # wildcarded (not pinned to settings.port) because the Host
            # header reflects whatever port the client connected through —
            # e.g. Docker's `-p host:container` remapping — which can differ
            # from the port the process binds to inside the container.
            enable_dns_rebinding_protection=True,
            allowed_hosts=["127.0.0.1", "127.0.0.1:*", "localhost", "localhost:*"],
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
