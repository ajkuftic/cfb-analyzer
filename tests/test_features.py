from cfbd_core.features import FEATURE_ENDPOINTS, feature_for, gated_endpoints


def test_wepa_endpoints_require_adjusted_metrics():
    assert feature_for("/wepa/team/season") == "adjustedMetrics"
    assert feature_for("/wepa/players/passing") == "adjustedMetrics"
    assert feature_for("/wepa/players/rushing") == "adjustedMetrics"
    assert feature_for("/wepa/players/kicking") == "adjustedMetrics"


def test_single_endpoint_features():
    assert feature_for("/games/weather") == "weather"
    assert feature_for("/scoreboard") == "scoreboard"
    assert feature_for("/live/plays") == "livePlayByPlay"


def test_ungated_endpoints_return_none():
    for endpoint in ("/games", "/teams", "/roster", "/lines", "/teams/ats", "/ppa/teams"):
        assert feature_for(endpoint) is None


def test_exactly_seven_rest_endpoints_are_gated():
    assert len(gated_endpoints()) == 7


def test_graphql_is_not_a_rest_endpoint():
    # The /info features block lists graphQl, but it gates a separate API, not
    # a REST path. Including it here would make gated_endpoints() wrong.
    assert "graphQl" not in FEATURE_ENDPOINTS
