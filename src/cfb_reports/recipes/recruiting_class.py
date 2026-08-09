"""Recruiting class, returning production, roster talent, and draft outcomes.

Ties incoming talent to what a program actually retains and eventually
produces. The recurring hazard is the same one this project keeps meeting:
recruit records with a null `stars` or `rating` would quietly shrink the
denominator of any average, so every aggregate carries its own count.

`/talent` is national — it returns every team for the season, so the team's
rank is derived locally rather than requested.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence, Set
from typing import Any

from cfb_reports.recipes.base import Bundle, Call, first_row
from cfb_reports.render.charts import bar_chart


def summarize_recruits(recruits: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Star and rating distribution, each reporting how many records it covers."""
    starred = [r for r in recruits if r.get("stars") is not None]
    rated = [float(r["rating"]) for r in recruits if r.get("rating") is not None]
    stars = Counter(int(r["stars"]) for r in starred)
    return {
        "count": len(recruits),
        "with_stars": len(starred),
        "missing_stars": len(recruits) - len(starred),
        "with_rating": len(rated),
        "missing_rating": len(recruits) - len(rated),
        "star_counts": {star: stars.get(star, 0) for star in (5, 4, 3, 2, 1)},
        "blue_chips": stars.get(5, 0) + stars.get(4, 0),
        "mean_rating": round(sum(rated) / len(rated), 4) if rated else None,
        "positions": dict(
            Counter(r["position"] for r in recruits if r.get("position")).most_common()
        ),
        "states": Counter(
            r["stateProvince"] for r in recruits if r.get("stateProvince")
        ).most_common(10),
    }


def talent_standing(rows: Sequence[Mapping[str, Any]], team: str) -> dict[str, Any]:
    """The team's talent score and its national rank among returned teams."""
    ranked = sorted(
        (r for r in rows if r.get("talent") is not None),
        key=lambda r: float(r["talent"]),
        reverse=True,
    )
    for position, row in enumerate(ranked, start=1):
        if row.get("team") == team:
            return {"talent": float(row["talent"]), "rank": position, "of": len(ranked)}
    return {"talent": None, "rank": None, "of": len(ranked)}


class RecruitingClass:
    name = "recruiting-class"
    requires: Set[str] = frozenset()
    enriches: Set[str] = frozenset()

    def declare(self, params: Mapping[str, Any], *, features: Set[str]) -> list[Call]:
        team, year = params["team"], params["year"]
        return [
            Call("class_rank", "/recruiting/teams", {"year": year, "team": team}),
            Call("recruits", "/recruiting/players", {"year": year, "team": team}),
            Call("returning", "/player/returning", {"year": year, "team": team}),
            Call("talent", "/talent", {"year": year}),
            # /draft/picks keys the college by `school`; `team` means the NFL club.
            Call("draft", "/draft/picks", {"year": year, "school": team}),
        ]

    def build(self, responses: Mapping[str, Any], *, omitted: Set[str]) -> Bundle:
        class_rank = first_row(responses.get("class_rank") or [])
        recruits = responses.get("recruits") or []
        returning = first_row(responses.get("returning") or [])
        picks = responses.get("draft") or []
        team = class_rank.get("team") or returning.get("team") or ""

        summary = summarize_recruits(recruits)
        talent = talent_standing(responses.get("talent") or [], team)

        notes: list[str] = []
        if summary["missing_stars"]:
            notes.append(
                f"{summary['missing_stars']} of {summary['count']} recruits have no star "
                "rating; the star distribution and blue-chip count cover only the "
                f"{summary['with_stars']} that do."
            )
        if summary["missing_rating"]:
            notes.append(
                f"{summary['missing_rating']} of {summary['count']} recruits have no "
                f"composite rating; the mean covers the {summary['with_rating']} that do."
            )
        if not recruits:
            notes.append(f"CFBD returned no recruits for {team or 'this team'} in this class.")
        if talent["rank"] is None:
            notes.append(
                "This team does not appear in the national talent table for the season, "
                "so no talent rank is available."
            )

        sections: dict[str, Any] = {
            "team": team,
            "class": {
                "rank": class_rank.get("rank"),
                "points": class_rank.get("points"),
                **summary,
            },
            "talent": talent,
            "returning_production": {
                "percent_ppa": returning.get("percentPPA"),
                "percent_passing_ppa": returning.get("percentPassingPPA"),
                "percent_rushing_ppa": returning.get("percentRushingPPA"),
                "percent_receiving_ppa": returning.get("percentReceivingPPA"),
                "usage": returning.get("usage"),
            },
            "draft": {
                "picks": len(picks),
                "by_round": dict(
                    Counter(p["round"] for p in picks if p.get("round") is not None).most_common()
                ),
                "selections": [
                    {
                        "name": p.get("name"),
                        "position": p.get("position"),
                        "round": p.get("round"),
                        "overall": p.get("overall"),
                        "nfl_team": p.get("nflTeam"),
                    }
                    for p in picks
                ],
            },
            "recruits": recruits,
        }
        charts = {
            "star_distribution": bar_chart(
                [(f"{star}★", count) for star, count in summary["star_counts"].items()],
                title=f"{team} recruiting class by star rating".strip(),
            ),
            "recruit_states": bar_chart(
                list(summary["states"]), title="Recruits by home state"
            ),
        }
        return Bundle(recipe=self.name, params={}, sections=sections, charts=charts, notes=notes)
