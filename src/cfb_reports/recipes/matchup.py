"""Head-to-head preview for two teams in a given season.

Combines the all-time series record with a side-by-side efficiency comparison,
so "who has historically won" and "who is better right now" are answered from
different evidence rather than conflated.

`/teams/matchup` is the one endpoint in this project that returns a JSON object
rather than a one-element array — hence `first_row`'s Mapping branch.
"""

from __future__ import annotations

from collections.abc import Mapping, Set
from typing import Any

from cfb_reports.recipes.base import Bundle, Call, first_row
from cfb_reports.render.charts import bar_chart

#: Per-team calls, issued once for each side of the matchup.
_PER_TEAM = (
    ("records", "/records"),
    ("sp", "/ratings/sp"),
    ("ppa", "/ppa/teams"),
    ("advanced", "/stats/season/advanced"),
)


def _record(rows: Any) -> dict[str, Any]:
    total = (first_row(rows).get("total") or {}) if rows else {}
    return {
        "wins": total.get("wins", 0),
        "losses": total.get("losses", 0),
        "ties": total.get("ties", 0),
    }


def _side(responses: Mapping[str, Any], slot: str, team: str) -> dict[str, Any]:
    sp = first_row(responses.get(f"{slot}_sp") or [])
    ppa = first_row(responses.get(f"{slot}_ppa") or [])
    advanced = first_row(responses.get(f"{slot}_advanced") or [])
    wepa = responses.get(f"{slot}_wepa")
    return {
        "team": team,
        "record": _record(responses.get(f"{slot}_records") or []),
        "sp": {"rating": sp.get("rating"), "ranking": sp.get("ranking"), "sos": sp.get("sos")},
        "ppa": {
            "offense": (ppa.get("offense") or {}).get("overall"),
            "defense": (ppa.get("defense") or {}).get("overall"),
        },
        "advanced": {
            "offense_success": (advanced.get("offense") or {}).get("successRate"),
            "offense_explosiveness": (advanced.get("offense") or {}).get("explosiveness"),
            "defense_success": (advanced.get("defense") or {}).get("successRate"),
            "defense_explosiveness": (advanced.get("defense") or {}).get("explosiveness"),
        },
        "adjusted": first_row(wepa) if wepa else None,
    }


class Matchup:
    name = "matchup"
    requires: Set[str] = frozenset()
    enriches: Set[str] = frozenset({"adjustedMetrics"})

    def declare(self, params: Mapping[str, Any], *, features: Set[str]) -> list[Call]:
        team1, team2, year = params["team1"], params["team2"], params["year"]
        calls = [Call("history", "/teams/matchup", {"team1": team1, "team2": team2})]
        for slot, team in (("a", team1), ("b", team2)):
            query = {"year": year, "team": team}
            calls += [Call(f"{slot}_{name}", ep, dict(query)) for name, ep in _PER_TEAM]
            if "adjustedMetrics" in features:
                calls.append(Call(f"{slot}_wepa", "/wepa/team/season", dict(query)))
        return calls

    def build(self, responses: Mapping[str, Any], *, omitted: Set[str]) -> Bundle:
        history = first_row(responses.get("history") or {})
        team1 = history.get("team1") or "Team 1"
        team2 = history.get("team2") or "Team 2"
        notes: list[str] = []

        games = history.get("games") or []
        played = history.get("team1Wins", 0) + history.get("team2Wins", 0) + history.get("ties", 0)
        if played and len(games) != played:
            notes.append(
                f"The series record covers {played} meetings but only {len(games)} game "
                "records were returned; per-game detail is incomplete."
            )
        if not games:
            notes.append(f"{team1} and {team2} have no recorded meetings in CFBD.")

        if "adjustedMetrics" in omitted:
            notes.append(
                "Opponent-adjusted metrics (adjustedMetrics) are not available on this tier, "
                "so the comparison uses raw PPA rather than adjusted EPA. Neither team is "
                "adjusted, so the comparison stays like-for-like."
            )

        side_a = _side(responses, "a", team1)
        side_b = _side(responses, "b", team2)

        sp_pairs = [
            (side["team"], side["sp"]["rating"])
            for side in (side_a, side_b)
            if side["sp"]["rating"] is not None
        ]
        if len(sp_pairs) < 2:
            notes.append(
                "SP+ ratings are missing for at least one team, so the rating "
                "comparison chart covers only the teams that have one."
            )

        sections: dict[str, Any] = {
            "series": {
                "team1": team1,
                "team2": team2,
                "team1_wins": history.get("team1Wins", 0),
                "team2_wins": history.get("team2Wins", 0),
                "ties": history.get("ties", 0),
                # Derived from the games rather than read from startYear /
                # endYear: the spec advertises those fields but the live API
                # omits them, which would leave the span silently null.
                "start_year": min(seasons) if (seasons := [
                    g["season"] for g in games if g.get("season") is not None
                ]) else None,
                "end_year": max(seasons) if seasons else None,
                "games": games,
            },
            "teams": [side_a, side_b],
        }
        charts = {
            "series_record": bar_chart(
                [
                    (team1, history.get("team1Wins", 0)),
                    (team2, history.get("team2Wins", 0)),
                    ("Ties", history.get("ties", 0)),
                ],
                title=f"All-time series: {team1} vs {team2}",
            ),
            "sp_comparison": bar_chart(sp_pairs, title="SP+ rating"),
        }
        return Bundle(recipe=self.name, params={}, sections=sections, charts=charts, notes=notes)
