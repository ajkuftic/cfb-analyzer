"""Quota accounting.

`/info` is free — measured — so it is polled directly rather than approximated
with a local counter. `/info.usedCalls` is the only authoritative spend figure;
`/info/usage.totals.requests` counts unbilled introspection calls and must not
be used as a measure of consumption.

Tier limits are never hardcoded. `monthlyLimit` arrives from the API.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

WARN_AT = 0.75
HIGH_AT = 0.90
CRITICAL_AT = 0.95


class Level(StrEnum):
    OK = "ok"
    WARN = "warn"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass(frozen=True, slots=True)
class Quota:
    tier_name: str
    monthly_limit: int
    used: int
    remaining: int
    reset_at: datetime
    shared_pool: bool
    features: frozenset[str]

    @classmethod
    def from_info(cls, payload: dict[str, Any]) -> Quota:
        raw_features = payload.get("features") or {}
        return cls(
            tier_name=payload["tierName"],
            monthly_limit=payload["monthlyLimit"],
            used=payload["usedCalls"],
            remaining=payload["remainingCalls"],
            reset_at=datetime.fromisoformat(payload["resetAt"].replace("Z", "+00:00")),
            shared_pool=bool(payload.get("sharedPool", False)),
            features=frozenset(name for name, on in raw_features.items() if on),
        )

    @property
    def fraction_used(self) -> float:
        if self.monthly_limit <= 0:
            return 1.0
        return self.used / self.monthly_limit

    @property
    def level(self) -> Level:
        used = self.fraction_used
        if used >= CRITICAL_AT:
            return Level.CRITICAL
        if used >= HIGH_AT:
            return Level.HIGH
        if used >= WARN_AT:
            return Level.WARN
        return Level.OK

    @property
    def can_spend(self) -> bool:
        """False once spending requires explicit user confirmation."""
        return self.level is not Level.CRITICAL

    def describe(self) -> str:
        pool = " (shared with basketball)" if self.shared_pool else ""
        return (
            f"{self.tier_name} tier: {self.remaining} of {self.monthly_limit} calls "
            f"remaining{pool}, resets {self.reset_at.date().isoformat()}"
        )
