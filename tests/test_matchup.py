import json
from pathlib import Path

from cfb_reports.recipes.matchup import Matchup

FIXTURES = Path(__file__).parent / "fixtures" / "matchup"

_NAMES = (
    "history",
    "a_records", "a_sp", "a_ppa", "a_advanced",
    "b_records", "b_sp", "b_ppa", "b_advanced",
)


def responses():
    return {n: json.loads((FIXTURES / f"{n}.json").read_text()) for n in _NAMES}


def test_declares_nine_calls_on_the_free_tier():
    calls = Matchup().declare(
        {"team1": "Michigan", "team2": "Ohio State", "year": 2024}, features=frozenset()
    )
    assert len(calls) == 9  # one series lookup plus four per team


def test_declares_two_extra_calls_when_adjusted_metrics_available():
    calls = Matchup().declare(
        {"team1": "Michigan", "team2": "Ohio State", "year": 2024},
        features=frozenset({"adjustedMetrics"}),
    )
    assert len(calls) == 11
    assert sum(1 for c in calls if c.endpoint == "/wepa/team/season") == 2


def test_call_names_are_unique():
    # Colliding names would silently overwrite each other in build()'s input.
    calls = Matchup().declare(
        {"team1": "Michigan", "team2": "Ohio State", "year": 2024},
        features=frozenset({"adjustedMetrics"}),
    )
    assert len({c.name for c in calls}) == len(calls)


def test_each_team_gets_its_own_query():
    calls = Matchup().declare(
        {"team1": "Michigan", "team2": "Ohio State", "year": 2024}, features=frozenset()
    )
    per_team = [c for c in calls if c.endpoint == "/records"]
    assert {c.params["team"] for c in per_team} == {"Michigan", "Ohio State"}


def test_build_reads_the_real_series_record():
    bundle = Matchup().build(responses(), omitted=set())
    series = bundle.sections["series"]
    assert series["team1"] == "Michigan"
    assert series["team2"] == "Ohio State"
    assert series["team1_wins"] + series["team2_wins"] + series["ties"] == len(series["games"])


def test_build_derives_the_span_from_the_games():
    # The API omits startYear/endYear even though the spec advertises them.
    series = Matchup().build(responses(), omitted=set()).sections["series"]
    assert series["start_year"] < series["end_year"]
    assert series["start_year"] == min(g["season"] for g in series["games"])


def test_build_produces_a_side_for_each_team():
    teams = Matchup().build(responses(), omitted=set()).sections["teams"]
    assert [side["team"] for side in teams] == ["Michigan", "Ohio State"]
    assert all(side["sp"]["rating"] is not None for side in teams)


def test_build_renders_both_charts():
    charts = Matchup().build(responses(), omitted=set()).charts
    assert charts["series_record"].startswith("<svg")
    assert charts["sp_comparison"].startswith("<svg")


def test_complete_data_produces_no_notes():
    assert Matchup().build(responses(), omitted=set()).notes == []


def test_omitted_enrichment_is_disclosed():
    notes = Matchup().build(responses(), omitted={"adjustedMetrics"}).notes
    assert any("adjustedMetrics" in n for n in notes)
    # And it must say the comparison stays fair, not just that data is missing.
    assert any("like-for-like" in n for n in notes)


def test_missing_per_game_detail_is_disclosed():
    payloads = responses()
    payloads["history"] = {
        "team1": "A", "team2": "B", "team1Wins": 10, "team2Wins": 5, "ties": 0, "games": [],
    }
    notes = Matchup().build(payloads, omitted=set()).notes
    assert any("15 meetings but only 0 game records" in n for n in notes)


def test_teams_that_have_never_met_are_disclosed():
    payloads = responses()
    payloads["history"] = {
        "team1": "A", "team2": "B", "team1Wins": 0, "team2Wins": 0, "ties": 0, "games": [],
    }
    notes = Matchup().build(payloads, omitted=set()).notes
    assert any("no recorded meetings" in n for n in notes)


def test_missing_sp_rating_is_disclosed_rather_than_charted_silently():
    payloads = responses()
    payloads["b_sp"] = []
    bundle = Matchup().build(payloads, omitted=set())
    assert any("SP+ ratings are missing" in n for n in bundle.notes)
    assert bundle.charts["sp_comparison"].startswith("<svg")
