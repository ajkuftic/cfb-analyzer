"""HTTP client.

Orchestrates, in this order for every request: parameter validation, feature
gating, cache lookup, quota check, network fetch. Validation and gating come
first because they cost nothing and prevent a wasted call. The cache is
consulted before quota so a cached read still works when the budget is spent.

Never sends If-None-Match. A 304 is billed at full price.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from cfbd_core import catalog
from cfbd_core.cache import Cache, Tier, tier_for
from cfbd_core.config import resolve_api_key, resolve_cache_path
from cfbd_core.errors import (
    AuthenticationError,
    CFBDError,
    FeatureUnavailableError,
    QuotaExhaustedError,
    RateLimitError,
)
from cfbd_core.features import feature_for
from cfbd_core.quota import Quota

BASE_URL = "https://api.collegefootballdata.com"

#: Free to call and never cached — measured, not assumed.
FREE_ENDPOINTS = frozenset({"/info", "/info/usage"})


@dataclass(frozen=True, slots=True)
class CostEstimate:
    total: int
    cached: int
    to_fetch: int
    remaining: int
    gated: tuple[str, ...] = ()

    def describe(self) -> str:
        text = (
            f"{self.total} calls, {self.cached} cached, {self.to_fetch} new "
            f"· {self.remaining} remaining"
        )
        if self.gated:
            # Surfaced rather than folded into to_fetch: these will never be
            # spent, so counting them as pending would overstate the cost.
            text += f" · {len(self.gated)} unavailable on this tier ({', '.join(self.gated)})"
        return text


class Client:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        cache: Cache | None = None,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], datetime] | None = None,
        base_url: str = BASE_URL,
        current_season: int | None = None,
    ) -> None:
        self._api_key = api_key or resolve_api_key()
        self._cache = cache if cache is not None else Cache(resolve_cache_path())
        self._transport = transport
        self._clock = clock or (lambda: datetime.now(UTC))
        self._base_url = base_url
        self._current_season = current_season
        self._quota: Quota | None = None

    # -- plumbing ---------------------------------------------------------

    def _request(self, endpoint: str, params: dict[str, Any] | None = None) -> Any:
        with httpx.Client(transport=self._transport, timeout=30.0) as http:
            response = http.get(
                f"{self._base_url}{endpoint}",
                params=params or {},
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Accept": "application/json",
                },
            )
        if response.status_code == 401:
            raise AuthenticationError(
                "CFBD rejected the API key. Check it at https://collegefootballdata.com/key"
            )
        if response.status_code == 429:
            raise RateLimitError(
                "Rate limited. Cloudflare blocks bursts for roughly 10 minutes; "
                "retrying immediately extends the block."
            )
        if response.status_code >= 400:
            raise CFBDError(f"{endpoint} returned HTTP {response.status_code}.")
        return response.json()

    def _current_quota(self) -> Quota:
        if self._quota is None:
            self._quota = Quota.from_info(self._request("/info"))
        return self._quota

    def _season(self) -> int:
        if self._current_season is None:
            self._current_season = self._clock().year
        return self._current_season

    # -- public API -------------------------------------------------------

    def info(self) -> Quota:
        """Fetch quota state. Free and never cached, so always current."""
        self._quota = Quota.from_info(self._request("/info"))
        return self._quota

    def usage(self, days: int = 7) -> dict[str, Any]:
        """Trailing usage breakdown. Free.

        Note: totals here include unbilled introspection calls and are not a
        measure of spend. Use info().used for that.
        """
        return self._request("/info/usage", {"days": days})

    def is_cached(self, endpoint: str, params: dict[str, Any] | None = None) -> bool:
        """True when this exact request would be served without spending a call."""
        return self._cache.get(endpoint, dict(params or {}), now=self._clock()) is not None

    def get(self, endpoint: str, params: dict[str, Any] | None = None) -> Any:
        params = dict(params or {})

        if endpoint in FREE_ENDPOINTS:
            return self._request(endpoint, params)

        catalog.validate_params(endpoint, params)

        required_feature = feature_for(endpoint)
        if required_feature is not None:
            quota = self._current_quota()
            if required_feature not in quota.features:
                raise FeatureUnavailableError(
                    f"{endpoint} requires the '{required_feature}' feature, which the "
                    f"{quota.tier_name} tier does not include. "
                    "See https://collegefootballdata.com/api-tiers"
                )

        now = self._clock()
        tier = tier_for(endpoint, params, current_season=self._season())

        cached = self._cache.get(endpoint, params, now=now)
        if cached is not None:
            return cached

        quota = self._current_quota()
        if not quota.can_spend:
            raise QuotaExhaustedError(
                f"Refusing to spend: only {quota.remaining} of {quota.monthly_limit} "
                f"calls remain, resetting {quota.reset_at.date().isoformat()}. "
                "Re-run with an explicit override to proceed."
            )

        payload = self._request(endpoint, params)
        if tier is not Tier.LIVE:
            self._cache.put(endpoint, params, payload, tier=tier, now=now)
        self._quota = None  # a call was spent; re-read on next check
        return payload

    def estimate(self, calls: Sequence[tuple[str, dict[str, Any]]]) -> CostEstimate:
        """Predict the cost of a set of calls without making any of them.

        Applies the same validation and feature gating `get()` would, so the
        preview cannot promise a call that would in fact raise. A bad
        parameter fails here, before anything is spent, rather than being
        counted as pending work.
        """
        quota = self._current_quota()
        cached = 0
        gated: list[str] = []
        for endpoint, params in calls:
            params = dict(params or {})
            if endpoint in FREE_ENDPOINTS:
                cached += 1  # free and never billed
                continue
            catalog.validate_params(endpoint, params)
            feature = feature_for(endpoint)
            if feature is not None and feature not in quota.features:
                gated.append(endpoint)
                continue
            if self.is_cached(endpoint, params):
                cached += 1
        return CostEstimate(
            total=len(calls),
            cached=cached,
            to_fetch=len(calls) - cached - len(gated),
            remaining=quota.remaining,
            gated=tuple(gated),
        )
