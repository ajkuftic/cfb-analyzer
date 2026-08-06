"""Name and season resolution.

CFBD matches team names literally. An unrecognized name returns an empty array
rather than an error, so "Michgan" produces an empty report that looks like a
data gap. Resolving names locally turns that into a clear failure.

The default season is the most recent season with data, not the calendar year.
In August the current year exists on the calendar but has not kicked off, and
defaulting to it would return empty results everywhere.
"""

from __future__ import annotations

import difflib
from datetime import datetime
from typing import Any, Protocol

from cfbd_core.errors import UnknownTeamError


class _Fetcher(Protocol):
    def get(self, endpoint: str, params: dict[str, Any] | None = None) -> Any: ...


class TeamResolver:
    def __init__(self, teams: list[dict[str, Any]]) -> None:
        self._teams = teams
        self._by_alias: dict[str, dict[str, Any]] = {}
        # Aliases first, school names second, so a real school always wins a
        # collision with another team's mascot or alternate name.
        for team in teams:
            aliases = (
                team.get("mascot"),
                team.get("abbreviation"),
                *(team.get("alternateNames") or []),
            )
            for alias in aliases:
                if alias:
                    self._by_alias.setdefault(alias.strip().lower(), team)
        for team in teams:
            self._by_alias[team["school"].strip().lower()] = team

    @classmethod
    def from_client(cls, client: _Fetcher) -> TeamResolver:
        return cls(client.get("/teams"))

    def record(self, name: str) -> dict[str, Any]:
        team = self._by_alias.get(name.strip().lower())
        if team is None:
            suggestions = difflib.get_close_matches(
                name.strip().lower(), self._by_alias, n=3, cutoff=0.6
            )
            hint = f" Did you mean: {', '.join(sorted(suggestions))}?" if suggestions else ""
            raise UnknownTeamError(f"No CFBD team matches {name!r}.{hint}")
        return team

    def canonical(self, name: str) -> str:
        return self.record(name)["school"]


def current_season(client: _Fetcher, *, now: datetime) -> int:
    """Return the most recent season that has actually begun."""
    year = now.year
    weeks = client.get("/calendar", {"year": year}) or []
    for week in weeks:
        start = week.get("startDate")
        if start and datetime.fromisoformat(start.replace("Z", "+00:00")) <= now:
            return year
    return year - 1
