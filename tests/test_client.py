import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from cfbd_core.cache import Cache
from cfbd_core.client import Client
from cfbd_core.errors import (
    AuthenticationError,
    FeatureUnavailableError,
    InvalidParameterError,
    QuotaExhaustedError,
    RateLimitError,
    UnknownEndpointError,
)

NOW = datetime(2026, 8, 6, 12, 0, tzinfo=UTC)
INFO = json.loads((Path(__file__).parent / "fixtures" / "info.json").read_text())


def make_client(handler, tmp_path, **kwargs):
    return Client(
        api_key="test-key",
        cache=Cache(tmp_path / "c.sqlite"),
        transport=httpx.MockTransport(handler),
        clock=lambda: NOW,
        **kwargs,
    )


def route(**responses):
    """Build a handler mapping path -> (status, payload), recording call counts."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        status, payload = responses.get(request.url.path, (404, {"message": "not found"}))
        return httpx.Response(status, json=payload)

    handler.seen = seen
    return handler


def test_info_parses_quota(tmp_path):
    client = make_client(route(**{"/info": (200, INFO)}), tmp_path)
    quota = client.info()
    assert quota.remaining == 999
    assert quota.tier_name == "Free"


def test_sends_bearer_authorization(tmp_path):
    captured = {}

    def handler(request):
        captured["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json=INFO)

    make_client(handler, tmp_path).info()
    assert captured["auth"] == "Bearer test-key"


def test_never_sends_if_none_match(tmp_path):
    # A 304 is billed at full price, so conditional requests are strictly worse
    # than unconditional ones. This must never regress.
    captured = {}

    def handler(request):
        captured["headers"] = dict(request.headers)
        path = request.url.path
        return httpx.Response(200, json=INFO if path == "/info" else [{"id": 1}])

    client = make_client(handler, tmp_path)
    client.get("/games", {"year": 2019})
    assert "if-none-match" not in {k.lower() for k in captured["headers"]}


def test_get_returns_payload(tmp_path):
    handler = route(**{"/info": (200, INFO), "/games": (200, [{"id": 7}])})
    assert make_client(handler, tmp_path).get("/games", {"year": 2019}) == [{"id": 7}]


def test_second_get_is_served_from_cache(tmp_path):
    handler = route(**{"/info": (200, INFO), "/games": (200, [{"id": 7}])})
    client = make_client(handler, tmp_path)
    client.get("/games", {"year": 2019})
    client.get("/games", {"year": 2019})
    assert handler.seen.count("/games") == 1


def test_is_cached_reports_false_before_and_true_after_a_fetch(tmp_path):
    handler = route(**{"/info": (200, INFO), "/rankings": (200, [{"poll": "AP"}])})
    client = make_client(handler, tmp_path, current_season=2025)
    assert client.is_cached("/rankings", {"year": 2025}) is False
    client.get("/rankings", {"year": 2025})
    assert client.is_cached("/rankings", {"year": 2025}) is True


def test_live_tier_response_is_never_cached(tmp_path):
    handler = route(**{"/info": (200, INFO), "/lines": (200, [{"id": 1}])})
    client = make_client(handler, tmp_path, current_season=2025)
    client.get("/lines", {"year": 2025})
    assert client.is_cached("/lines", {"year": 2025}) is False


def test_info_is_never_cached(tmp_path):
    handler = route(**{"/info": (200, INFO)})
    client = make_client(handler, tmp_path)
    client.info()
    client.info()
    assert handler.seen.count("/info") == 2


def test_unknown_parameter_raises_before_any_request(tmp_path):
    handler = route(**{"/info": (200, INFO)})
    client = make_client(handler, tmp_path)
    with pytest.raises(InvalidParameterError):
        client.get("/games", {"yr": 2019})
    assert "/games" not in handler.seen


def test_gated_endpoint_raises_before_spending_a_call(tmp_path):
    handler = route(**{"/info": (200, INFO), "/wepa/team/season": (200, [])})
    client = make_client(handler, tmp_path)
    with pytest.raises(FeatureUnavailableError) as exc:
        client.get("/wepa/team/season", {"year": 2024})
    assert "adjustedMetrics" in str(exc.value)
    assert "/wepa/team/season" not in handler.seen


def test_gated_endpoint_allowed_when_feature_present(tmp_path):
    paid = dict(INFO, features=dict(INFO["features"], adjustedMetrics=True))
    handler = route(**{"/info": (200, paid), "/wepa/team/season": (200, [{"team": "Michigan"}])})
    client = make_client(handler, tmp_path)
    assert client.get("/wepa/team/season", {"year": 2024}) == [{"team": "Michigan"}]


def test_quota_at_critical_refuses_to_spend(tmp_path):
    spent = dict(INFO, usedCalls=990, remainingCalls=10)
    handler = route(**{"/info": (200, spent), "/games": (200, [])})
    client = make_client(handler, tmp_path)
    with pytest.raises(QuotaExhaustedError) as exc:
        client.get("/games", {"year": 2019})
    assert "10" in str(exc.value)
    assert "/games" not in handler.seen


def test_cached_read_succeeds_even_at_critical_quota(tmp_path):
    # Two clients sharing one cache: the first warms it, the second is starved.
    # A spent budget must not lock you out of data already paid for.
    cache = Cache(tmp_path / "shared.sqlite")
    warm = Client(
        api_key="test-key",
        cache=cache,
        transport=httpx.MockTransport(
            route(**{"/info": (200, INFO), "/games": (200, [{"id": 1}])})
        ),
        clock=lambda: NOW,
    )
    warm.get("/games", {"year": 2019})

    spent = dict(INFO, usedCalls=990, remainingCalls=10)
    starved = Client(
        api_key="test-key",
        cache=cache,
        transport=httpx.MockTransport(route(**{"/info": (200, spent)})),
        clock=lambda: NOW,
    )
    assert starved.get("/games", {"year": 2019}) == [{"id": 1}]


def test_401_raises_authentication_error(tmp_path):
    handler = route(**{"/info": (401, {"message": "Unauthorized"})})
    with pytest.raises(AuthenticationError):
        make_client(handler, tmp_path).info()


def test_429_raises_rate_limit_error(tmp_path):
    handler = route(**{"/info": (200, INFO), "/games": (429, {"message": "slow down"})})
    with pytest.raises(RateLimitError) as exc:
        make_client(handler, tmp_path).get("/games", {"year": 2019})
    assert "Cloudflare" in str(exc.value)


def test_errors_never_contain_the_api_key(tmp_path):
    handler = route(**{"/info": (401, {"message": "Unauthorized"})})
    with pytest.raises(AuthenticationError) as exc:
        make_client(handler, tmp_path).info()
    assert "test-key" not in str(exc.value)


def test_estimate_counts_cached_versus_new(tmp_path):
    handler = route(**{"/info": (200, INFO), "/games": (200, [{"id": 1}])})
    client = make_client(handler, tmp_path)
    client.get("/games", {"year": 2019})
    estimate = client.estimate(
        [("/games", {"year": 2019}), ("/records", {"year": 2019}), ("/roster", {"year": 2019})]
    )
    assert estimate.total == 3
    assert estimate.cached == 1
    assert estimate.to_fetch == 2
    assert "2 new" in estimate.describe()


def test_client_places_its_default_cache_where_config_resolves(tmp_path, monkeypatch):
    # Constructing a Client without an explicit cache must honour
    # CFBD_CACHE_DIR rather than writing relative to the working directory.
    monkeypatch.setenv("CFBD_CACHE_DIR", str(tmp_path / "elsewhere"))
    monkeypatch.chdir(tmp_path / "..")
    Client(api_key="test-key", transport=httpx.MockTransport(route(**{"/info": (200, INFO)})))
    assert (tmp_path / "elsewhere" / "cfbd.sqlite").exists()


def test_client_default_cache_is_independent_of_working_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("CFBD_CACHE_DIR", str(tmp_path / "fixed"))
    handler = route(**{"/info": (200, INFO)})

    Client(api_key="k", transport=httpx.MockTransport(handler))
    monkeypatch.chdir(tmp_path)
    Client(api_key="k", transport=httpx.MockTransport(handler))

    # One cache directory, not one per working directory.
    assert (tmp_path / "fixed" / "cfbd.sqlite").exists()
    assert not (tmp_path / "data").exists()


# -- estimate applies the same gates get() does ------------------------------


def test_estimate_rejects_an_invalid_parameter_rather_than_counting_it(tmp_path):
    # A preview that counts a call which would actually raise is a lie.
    client = make_client(route(**{"/info": (200, INFO)}), tmp_path)
    with pytest.raises(InvalidParameterError):
        client.estimate([("/games", {"yr": 2019})])


def test_estimate_rejects_an_unknown_endpoint(tmp_path):
    client = make_client(route(**{"/info": (200, INFO)}), tmp_path)
    with pytest.raises(UnknownEndpointError):
        client.estimate([("/not-real", {})])


def test_estimate_reports_gated_calls_separately_from_pending_ones(tmp_path):
    client = make_client(route(**{"/info": (200, INFO)}), tmp_path)
    estimate = client.estimate([("/games", {"year": 2019}), ("/wepa/team/season", {"year": 2019})])
    assert estimate.total == 2
    assert estimate.gated == ("/wepa/team/season",)
    assert estimate.to_fetch == 1  # the gated call will never be spent
    assert "unavailable on this tier" in estimate.describe()


def test_estimate_counts_a_gated_call_as_pending_when_the_feature_is_present(tmp_path):
    paid = dict(INFO, features=dict(INFO["features"], adjustedMetrics=True))
    client = make_client(route(**{"/info": (200, paid)}), tmp_path)
    estimate = client.estimate([("/wepa/team/season", {"year": 2019})])
    assert estimate.gated == ()
    assert estimate.to_fetch == 1


def test_estimate_treats_free_endpoints_as_costless(tmp_path):
    client = make_client(route(**{"/info": (200, INFO)}), tmp_path)
    estimate = client.estimate([("/info", {}), ("/games", {"year": 2019})])
    assert estimate.to_fetch == 1


def test_estimate_makes_no_network_calls_beyond_info(tmp_path):
    handler = route(**{"/info": (200, INFO), "/games": (200, [])})
    client = make_client(handler, tmp_path)
    client.estimate([("/games", {"year": 2019})])
    assert "/games" not in handler.seen
