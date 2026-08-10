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
