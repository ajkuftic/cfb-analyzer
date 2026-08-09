import json
from pathlib import Path

from cfb_reports.recipes.betting_edge import BettingEdge, summarize_lines

FIXTURES = Path(__file__).parent / "fixtures" / "betting_edge"


def responses():
    return {n: json.loads((FIXTURES / f"{n}.json").read_text())
            for n in ("lines", "ats", "sp", "ppa")}


def game(**kw):
    base = {
        "week": 1, "seasonType": "regular", "homeTeam": "Michigan", "awayTeam": "Rival",
        "homeScore": 20, "awayScore": 10, "lines": [{"provider": "X", "spread": -7.0}],
    }
    return base | kw


# -- cover-margin arithmetic ------------------------------------------------


def test_home_favourite_covers_when_it_wins_by_more_than_the_number():
    # Favoured by 7, wins by 10 -> beat the number by 3.
    result = summarize_lines([game()], "Michigan")
    assert result["detail"][0]["cover_margin"] == 3.0
    assert result["covered"] == 1


def test_home_favourite_fails_when_it_wins_by_less_than_the_number():
    result = summarize_lines([game(homeScore=20, awayScore=17)], "Michigan")
    assert result["detail"][0]["cover_margin"] == -4.0
    assert result["covered"] == 0
    assert result["failed"] == 1


def test_away_underdog_covers_in_a_close_loss():
    # CFBD quotes the spread from the home side, so the away team's number is
    # the negation: +7 here. Losing by 3 still beats it.
    away = game(homeTeam="Rival", awayTeam="Michigan", homeScore=20, awayScore=17)
    result = summarize_lines([away], "Michigan")
    assert result["detail"][0]["spread"] == 7.0
    assert result["detail"][0]["cover_margin"] == 4.0
    assert result["covered"] == 1


def test_exact_number_is_a_push_not_a_cover():
    result = summarize_lines([game(homeScore=20, awayScore=13)], "Michigan")
    assert result["detail"][0]["cover_margin"] == 0.0
    assert result["pushes"] == 1
    assert result["covered"] == 0
    assert result["failed"] == 0


def test_consensus_uses_the_median_of_providers():
    multi = game(lines=[
        {"provider": "A", "spread": -6.0},
        {"provider": "B", "spread": -7.0},
        {"provider": "C", "spread": -10.0},
    ])
    assert summarize_lines([multi], "Michigan")["detail"][0]["spread"] == -7.0


def test_games_involving_other_teams_are_ignored():
    other = game(homeTeam="Rival", awayTeam="Someone Else")
    assert summarize_lines([other], "Michigan")["games"] == 0


# -- denominator discipline -------------------------------------------------


def test_unpriced_game_is_counted_but_not_scored():
    result = summarize_lines([game(), game(lines=[])], "Michigan")
    assert result["games"] == 2
    assert result["scored"] == 1
    assert result["unpriced"] == 1
    assert result["cover_rate"] == 1.0  # over the one game it could score


def test_unplayed_game_is_counted_but_not_scored():
    result = summarize_lines([game(), game(homeScore=None, awayScore=None)], "Michigan")
    assert result["scored"] == 1
    assert result["unplayed"] == 1


def test_no_scorable_games_yields_no_cover_rate_rather_than_zero():
    # A rate of 0.0 would read as "never covered" instead of "unknown".
    result = summarize_lines([game(lines=[])], "Michigan")
    assert result["cover_rate"] is None
    assert result["avg_cover_margin"] is None


def test_build_discloses_unpriced_games():
    payloads = responses()
    payloads["lines"] = [game(), game(lines=[])]
    notes = BettingEdge().build(payloads, omitted=set()).notes
    assert any("no betting line" in n for n in notes)


def test_build_discloses_unplayed_games():
    payloads = responses()
    payloads["lines"] = [game(), game(homeScore=None, awayScore=None)]
    notes = BettingEdge().build(payloads, omitted=set()).notes
    assert any("no final score yet" in n for n in notes)


# -- postseason labelling ---------------------------------------------------


def test_postseason_week_does_not_collide_with_the_regular_season_opener():
    # CFBD restarts week numbering at 1 in the postseason.
    games = [game(week=1), game(week=1, seasonType="postseason", awayTeam="Bowl Foe")]
    labels = [g["label"] for g in summarize_lines(games, "Michigan")["detail"]]
    assert labels == ["W1", "Bowl"]
    assert len(set(labels)) == 2


def test_detail_is_ordered_chronologically_with_the_bowl_last():
    games = [
        game(week=1, seasonType="postseason"),
        game(week=5),
        game(week=2),
    ]
    assert [g["label"] for g in summarize_lines(games, "Michigan")["detail"]] == [
        "W2", "W5", "Bowl",
    ]


# -- against real captured data ---------------------------------------------


def test_declares_four_calls():
    calls = BettingEdge().declare({"team": "Michigan", "year": 2024}, features=frozenset())
    assert len(calls) == 4
    assert {c.endpoint for c in calls} == {"/lines", "/teams/ats", "/ratings/sp", "/ppa/teams"}


def test_computed_record_matches_cfbds_own_ats_figures():
    # An independent check on the arithmetic: our per-game maths should agree
    # with CFBD's precomputed record on real data.
    bundle = BettingEdge().build(responses(), omitted=set())
    assert bundle.sections["lines"]["covered"] == bundle.sections["cfbd_ats"]["wins"]
    assert bundle.sections["lines"]["failed"] == bundle.sections["cfbd_ats"]["losses"]


def test_no_disagreement_note_when_the_two_sources_agree():
    notes = BettingEdge().build(responses(), omitted=set()).notes
    assert not any("CFBD reports" in n for n in notes)


def test_disagreement_with_cfbd_is_disclosed():
    payloads = responses()
    payloads["ats"] = [dict(payloads["ats"][0], atsWins=99)]
    notes = BettingEdge().build(payloads, omitted=set()).notes
    assert any("CFBD reports 99 ATS wins" in n for n in notes)


def test_build_renders_a_chart_that_survives_negative_margins():
    charts = BettingEdge().build(responses(), omitted=set()).charts
    assert charts["cover_margin_by_week"].startswith("<svg")
