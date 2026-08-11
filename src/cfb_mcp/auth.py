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
