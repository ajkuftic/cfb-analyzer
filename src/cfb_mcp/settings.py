"""Server settings, resolved from the environment at startup.

Validation happens once, before the server binds a port. A misconfigured
server must fail to start rather than run in a degraded state — an
unauthenticated MCP server holding an API key is exactly the failure nobody
notices until the quota is gone.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from cfbd_core.errors import CFBDError

TOKEN_VAR = "CFB_MCP_TOKEN"

#: Long enough that a hand-typed placeholder cannot become production auth.
MIN_TOKEN_LENGTH = 32


class ConfigurationError(CFBDError):
    """The server is misconfigured and must not start."""


@dataclass(frozen=True, slots=True)
class Settings:
    token: str = field(repr=False)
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
