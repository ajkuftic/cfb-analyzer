"""Feature gating.

The OpenAPI spec does not describe gating — of 71 endpoints only /games/weather
mentions "Requires Patreon" — so this map cannot be generated and is maintained
by hand. It is small enough that this is safe, and a test asserts every path
here exists in the generated catalog.

`graphQl` appears in /info.features but gates a separate API rather than a REST
path, so it is deliberately absent.
"""

from __future__ import annotations

FEATURE_ENDPOINTS: dict[str, frozenset[str]] = {
    "adjustedMetrics": frozenset(
        {
            "/wepa/team/season",
            "/wepa/players/passing",
            "/wepa/players/rushing",
            "/wepa/players/kicking",
        }
    ),
    "weather": frozenset({"/games/weather"}),
    "scoreboard": frozenset({"/scoreboard"}),
    "livePlayByPlay": frozenset({"/live/plays"}),
}

_ENDPOINT_TO_FEATURE: dict[str, str] = {
    endpoint: feature
    for feature, endpoints in FEATURE_ENDPOINTS.items()
    for endpoint in endpoints
}


def feature_for(endpoint: str) -> str | None:
    """Return the feature flag gating this endpoint, or None if ungated."""
    return _ENDPOINT_TO_FEATURE.get(endpoint)


def gated_endpoints() -> frozenset[str]:
    return frozenset(_ENDPOINT_TO_FEATURE)
