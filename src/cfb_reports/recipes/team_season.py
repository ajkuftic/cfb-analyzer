"""Season review for one team.

Roster is included deliberately. It costs one call, caches permanently for a
completed season, and lands in the bundle — so roster-driven analysis costs
nothing once fetched.

Null handling is load-bearing rather than defensive. A small number of roster
rows carry only `id` and `recruitIds`. Summing weights across them without
tracking the denominator produces a number that is wrong by a lineman and looks
entirely plausible.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence, Set
from typing import Any

from cfb_reports.recipes.base import Bundle, Call
from cfb_reports.render.charts import bar_chart, scatter_map

OL_POSITIONS = frozenset({"OL", "OT", "OG", "C", "G", "T"})

_CALLS = (
    ("games", "/games"),
    ("records", "/records"),
    ("advanced", "/stats/season/advanced"),
    ("ppa", "/ppa/teams"),
    ("sp", "/ratings/sp"),
    ("srs", "/ratings/srs"),
    ("elo", "/ratings/elo"),
    ("roster", "/roster"),
)


def summarize_weights(roster: Sequence[Mapping[str, Any]], positions: Set[str]) -> dict[str, Any]:
    """Summarize weights for a position group, always reporting the denominator.

    `count` is how many players are in the group; `weighed` is how many of them
    actually have a weight. Reporting a total without the denominator is how a
    roster with one null weight yields a confidently wrong answer.
    """
    group = [p for p in roster if (p.get("position") or "") in positions]
    weighed = [p for p in group if p.get("weight")]
    total = sum(int(p["weight"]) for p in weighed)
    return {
        "count": len(group),
        "weighed": len(weighed),
        "missing_weight": len(group) - len(weighed),
        "total_weight": total,
        "mean_weight": round(total / len(weighed), 1) if weighed else None,
    }


def _first(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """CFBD returns single-team queries as one-element arrays."""
    return dict(rows[0]) if rows else {}


def _record(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    row = _first(rows)
    total = row.get("total") or {}
    return {
        "wins": total.get("wins", 0),
        "losses": total.get("losses", 0),
        "ties": total.get("ties", 0),
        "games": total.get("games", 0),
        "expected_wins": row.get("expectedWins"),
        "conference": row.get("conference"),
    }


def _geography(roster: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Summarize hometown geography, always reporting both denominators.

    `geocoded` is how many players have map coordinates; `state_known` is how
    many have a home state. These are different populations — a player can
    carry `homeState` with a null lat/lon — so `top_states` sums to
    `state_known`, not `geocoded`. Collapsing them into one number is how a
    fraction like top_states[x] / geocoded quietly overstates itself.
    """
    geocoded = [
        p
        for p in roster
        if p.get("homeLatitude") is not None and p.get("homeLongitude") is not None
    ]
    state_known = [p for p in roster if p.get("homeState")]
    states = Counter(p["homeState"] for p in state_known)
    return {
        "geocoded": len(geocoded),
        "state_known": len(state_known),
        "top_states": states.most_common(10),
        "points": [
            {
                "lat": p["homeLatitude"],
                "lon": p["homeLongitude"],
                "city": p.get("homeCity"),
                "state": p.get("homeState"),
            }
            for p in geocoded
        ],
    }


class TeamSeason:
    name = "team-season"
    requires: Set[str] = frozenset()
    enriches: Set[str] = frozenset({"adjustedMetrics"})

    def declare(self, params: Mapping[str, Any], *, features: Set[str]) -> list[Call]:
        query = {"year": params["year"], "team": params["team"]}
        calls = [Call(name, endpoint, dict(query)) for name, endpoint in _CALLS]
        if "adjustedMetrics" in features:
            calls.append(Call("wepa", "/wepa/team/season", dict(query)))
        return calls

    def build(self, responses: Mapping[str, Any], *, omitted: Set[str]) -> Bundle:
        roster = responses.get("roster") or []
        notes: list[str] = []

        offensive_line = summarize_weights(roster, OL_POSITIONS)
        if offensive_line["missing_weight"]:
            notes.append(
                f"{offensive_line['missing_weight']} of {offensive_line['count']} offensive "
                "linemen are missing a weight; totals cover only the weighed players."
            )

        if "adjustedMetrics" in omitted:
            notes.append(
                "Opponent-adjusted metrics (adjustedMetrics) are not available on this tier, "
                "so team quality is reported from raw PPA instead of adjusted EPA."
            )

        geography = _geography(roster)
        if geography["state_known"] != geography["geocoded"]:
            notes.append(
                f"{geography['state_known']} players have a listed home state but only "
                f"{geography['geocoded']} have map coordinates; state totals and the "
                "hometown map cover different populations."
            )

        sections: dict[str, Any] = {
            "games": responses.get("games") or [],
            "record": _record(responses.get("records") or []),
            "advanced": _first(responses.get("advanced") or []),
            "ppa": _first(responses.get("ppa") or []),
            "ratings": {
                "sp": _first(responses.get("sp") or []),
                "srs": _first(responses.get("srs") or []),
                "elo": _first(responses.get("elo") or []),
            },
            "adjusted": _first(responses.get("wepa") or []) if "wepa" in responses else None,
            "roster": {
                "count": len(roster),
                "offensive_line": offensive_line,
                "positions": Counter(p.get("position") for p in roster if p.get("position")),
                "geography": geography,
                "players": roster,
            },
        }
        charts = {
            "home_states": bar_chart(
                [(state, count) for state, count in geography["top_states"]],
                title="Roster home states",
            ),
            "hometowns": scatter_map(geography["points"], title="Player hometowns"),
        }
        return Bundle(recipe=self.name, params={}, sections=sections, charts=charts, notes=notes)
