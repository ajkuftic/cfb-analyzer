"""Response cache.

Freshness is TTL-driven only. Conditional revalidation is deliberately absent:
a 304 is billed at full price, so `If-None-Match` costs the same as a real
fetch while returning less. ETags are therefore not stored.

The store doubles as a raw-data archive — cached responses can be re-analyzed
without spending calls.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

_ET = ZoneInfo("America/New_York")

#: Near-static reference data. Cheap to refresh, rarely changes.
REFERENCE_ENDPOINTS = frozenset(
    {"/teams", "/teams/fbs", "/venues", "/conferences", "/plays/types",
     "/plays/stats/types", "/stats/categories", "/draft/positions", "/draft/teams"}
)

#: Data that changes faster than a weekly cadence.
LIVE_ENDPOINTS = frozenset({"/lines", "/scoreboard", "/live/plays"})

_SCHEMA = """
CREATE TABLE IF NOT EXISTS responses (
    key        TEXT PRIMARY KEY,
    endpoint   TEXT NOT NULL,
    params     TEXT NOT NULL,
    payload    TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    expires_at TEXT
);
CREATE INDEX IF NOT EXISTS responses_endpoint ON responses (endpoint);
"""


class Tier(StrEnum):
    IMMUTABLE = "immutable"
    REFERENCE = "reference"
    WEEKLY = "weekly"
    LIVE = "live"


def tier_for(endpoint: str, params: dict[str, Any], *, current_season: int) -> Tier:
    """Classify a request by how fast its data goes stale."""
    year = params.get("year")
    completed_season = isinstance(year, int) and year < current_season

    # A completed season is immutable even for an otherwise-live endpoint:
    # closing lines for games played two years ago will never change again.
    # Checking the endpoint first would re-fetch them on every single run.
    if completed_season:
        return Tier.IMMUTABLE
    if endpoint in LIVE_ENDPOINTS:
        return Tier.LIVE
    if endpoint in REFERENCE_ENDPOINTS:
        return Tier.REFERENCE
    return Tier.WEEKLY


def _next_tuesday_0600_et(now: datetime) -> datetime:
    local = now.astimezone(_ET)
    target = local.replace(hour=6, minute=0, second=0, microsecond=0)
    days_ahead = (1 - local.weekday()) % 7  # Monday is 0, Tuesday is 1
    if days_ahead == 0 and local >= target:
        days_ahead = 7
    return (target + timedelta(days=days_ahead)).astimezone(UTC)


def expires_at(tier: Tier, now: datetime) -> datetime | None:
    """Return the expiry instant, or None when the entry never expires."""
    match tier:
        case Tier.IMMUTABLE:
            return None
        case Tier.REFERENCE:
            return now + timedelta(days=30)
        case Tier.WEEKLY:
            return _next_tuesday_0600_et(now)
        case Tier.LIVE:
            return now  # already stale on write
    raise AssertionError(f"unhandled tier {tier!r}")


def _key(endpoint: str, params: dict[str, Any]) -> str:
    canonical = json.dumps({"e": endpoint, "p": params}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


class Cache:
    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self._path)
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def get(self, endpoint: str, params: dict[str, Any], *, now: datetime) -> Any | None:
        row = self._conn.execute(
            "SELECT payload, expires_at FROM responses WHERE key = ?",
            (_key(endpoint, params),),
        ).fetchone()
        if row is None:
            return None
        payload, expiry = row
        if expiry is not None and datetime.fromisoformat(expiry) <= now:
            return None
        return json.loads(payload)

    def put(
        self,
        endpoint: str,
        params: dict[str, Any],
        payload: Any,
        *,
        tier: Tier,
        now: datetime,
    ) -> None:
        expiry = expires_at(tier, now)
        self._conn.execute(
            "INSERT OR REPLACE INTO responses "
            "(key, endpoint, params, payload, fetched_at, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                _key(endpoint, params),
                endpoint,
                json.dumps(params, sort_keys=True),
                json.dumps(payload),
                now.isoformat(),
                None if expiry is None else expiry.isoformat(),
            ),
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()
