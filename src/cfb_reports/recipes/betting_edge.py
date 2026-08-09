"""Betting lines and against-the-spread record set against efficiency metrics.

The question this answers is whether the market priced a team correctly, so
the honest failure mode to guard is a game with no line: silently dropping it
makes a cover rate look cleaner than the evidence supports. Every aggregate
here reports how many games it actually covered.

Ungated on the free tier — `/lines` and `/teams/ats` need no Patreon feature.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence, Set
from typing import Any

from cfb_reports.recipes.base import Bundle, Call, first_row
from cfb_reports.render.charts import bar_chart


def _consensus_spread(game: Mapping[str, Any]) -> float | None:
    """Median spread across providers, or None when nobody priced the game.

    Providers disagree by a half-point routinely; a median is more robust than
    trusting whichever provider happens to be listed first.
    """
    spreads = [
        float(line["spread"])
        for line in (game.get("lines") or [])
        if line.get("spread") is not None
    ]
    if not spreads:
        return None
    spreads.sort()
    middle = len(spreads) // 2
    if len(spreads) % 2:
        return spreads[middle]
    return (spreads[middle - 1] + spreads[middle]) / 2


def summarize_lines(games: Sequence[Mapping[str, Any]], team: str) -> dict[str, Any]:
    """Per-game cover margin from the team's perspective, with its denominator.

    A positive `cover_margin` means the team beat the number. Games without a
    spread, or without a final score, are counted but not scored — reporting a
    cover rate over a shrunken denominator is the bug this guards against.
    """
    priced: list[dict[str, Any]] = []
    unpriced = 0
    unplayed = 0

    for game in games:
        home, away = game.get("homeTeam"), game.get("awayTeam")
        is_home = home == team
        if not is_home and away != team:
            continue

        spread = _consensus_spread(game)
        home_score, away_score = game.get("homeScore"), game.get("awayScore")
        if home_score is None or away_score is None:
            unplayed += 1
            continue
        if spread is None:
            unpriced += 1
            continue

        # CFBD quotes the spread from the home team's perspective.
        margin = (home_score - away_score) if is_home else (away_score - home_score)
        team_spread = spread if is_home else -spread
        # Postseason weeks restart at 1, so a bare week number collides with
        # the regular season — the ReliaQuest Bowl and the opener would both
        # render as "W1". Keep the season type alongside it.
        season_type = game.get("seasonType") or "regular"
        priced.append(
            {
                "week": game.get("week"),
                "season_type": season_type,
                "label": f"W{game.get('week')}" if season_type == "regular" else "Bowl",
                "opponent": away if is_home else home,
                "home": is_home,
                "spread": team_spread,
                "margin": margin,
                "cover_margin": round(margin + team_spread, 1),
            }
        )

    # Chronological, with the postseason last, so the chart reads left to right.
    priced.sort(key=lambda g: (g["season_type"] != "regular", g["week"] or 0))

    covered = sum(1 for g in priced if g["cover_margin"] > 0)
    pushes = sum(1 for g in priced if g["cover_margin"] == 0)
    return {
        "games": len(priced) + unpriced + unplayed,
        "scored": len(priced),
        "unpriced": unpriced,
        "unplayed": unplayed,
        "covered": covered,
        "failed": len(priced) - covered - pushes,
        "pushes": pushes,
        "cover_rate": round(covered / len(priced), 3) if priced else None,
        "avg_cover_margin": (
            round(sum(g["cover_margin"] for g in priced) / len(priced), 2) if priced else None
        ),
        "detail": priced,
    }


class BettingEdge:
    name = "betting-edge"
    requires: Set[str] = frozenset()
    enriches: Set[str] = frozenset()

    def declare(self, params: Mapping[str, Any], *, features: Set[str]) -> list[Call]:
        query = {"year": params["year"], "team": params["team"]}
        return [
            Call("lines", "/lines", dict(query)),
            Call("ats", "/teams/ats", dict(query)),
            Call("sp", "/ratings/sp", dict(query)),
            Call("ppa", "/ppa/teams", dict(query)),
        ]

    def build(self, responses: Mapping[str, Any], *, omitted: Set[str]) -> Bundle:
        ats = first_row(responses.get("ats") or [])
        sp = first_row(responses.get("sp") or [])
        ppa = first_row(responses.get("ppa") or [])
        team = ats.get("team") or ""
        games = responses.get("lines") or []

        lines = summarize_lines(games, team)
        notes: list[str] = []
        if lines["unpriced"]:
            notes.append(
                f"{lines['unpriced']} of {lines['games']} games had no betting line; "
                f"cover rate covers the {lines['scored']} games that were both priced "
                "and played."
            )
        if lines["unplayed"]:
            notes.append(
                f"{lines['unplayed']} of {lines['games']} games have no final score yet "
                "and are excluded from the cover rate."
            )
        if not lines["scored"]:
            notes.append(
                "No games were both priced and played, so no cover rate can be computed."
            )

        # CFBD's own ATS record is an independent check on our arithmetic.
        cfbd_ats = {
            "wins": ats.get("atsWins"),
            "losses": ats.get("atsLosses"),
            "pushes": ats.get("atsPushes"),
            "avg_cover_margin": ats.get("avgCoverMargin"),
        }
        if cfbd_ats["wins"] is not None and cfbd_ats["wins"] != lines["covered"]:
            notes.append(
                f"CFBD reports {cfbd_ats['wins']} ATS wins where this report counts "
                f"{lines['covered']} from per-game lines. The difference usually means "
                "provider disagreement on the closing number; both figures are shown."
            )

        sections: dict[str, Any] = {
            "team": team,
            "lines": lines,
            "cfbd_ats": cfbd_ats,
            "efficiency": {
                "sp_rating": sp.get("rating"),
                "sp_ranking": sp.get("ranking"),
                "ppa_offense": (ppa.get("offense") or {}).get("overall"),
                "ppa_defense": (ppa.get("defense") or {}).get("overall"),
            },
        }
        charts = {
            "cover_margin_by_week": bar_chart(
                [(g["label"], g["cover_margin"]) for g in lines["detail"]],
                title=f"{team} cover margin by week",
            ),
        }
        return Bundle(recipe=self.name, params={}, sections=sections, charts=charts, notes=notes)
