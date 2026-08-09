import json
from pathlib import Path

from cfb_reports.recipes.recruiting_class import (
    RecruitingClass,
    summarize_recruits,
    talent_standing,
)

FIXTURES = Path(__file__).parent / "fixtures" / "recruiting_class"


def responses():
    return {n: json.loads((FIXTURES / f"{n}.json").read_text())
            for n in ("class_rank", "recruits", "returning", "talent", "draft")}


def test_declares_five_calls():
    calls = RecruitingClass().declare({"team": "Michigan", "year": 2024}, features=frozenset())
    assert len(calls) == 5
    assert {c.endpoint for c in calls} == {
        "/recruiting/teams", "/recruiting/players", "/player/returning",
        "/talent", "/draft/picks",
    }


def test_draft_picks_are_keyed_by_school_not_team():
    # `team` on /draft/picks means the NFL club; `school` is the college.
    calls = RecruitingClass().declare({"team": "Michigan", "year": 2024}, features=frozenset())
    draft = next(c for c in calls if c.endpoint == "/draft/picks")
    assert draft.params == {"year": 2024, "school": "Michigan"}


def test_talent_is_requested_nationally_not_per_team():
    calls = RecruitingClass().declare({"team": "Michigan", "year": 2024}, features=frozenset())
    talent = next(c for c in calls if c.endpoint == "/talent")
    assert "team" not in talent.params


# -- denominator discipline -------------------------------------------------


def test_star_summary_reports_how_many_records_it_covers():
    recruits = [
        {"stars": 5, "rating": 0.99},
        {"stars": 4, "rating": 0.95},
        {"stars": None, "rating": None},
    ]
    summary = summarize_recruits(recruits)
    assert summary["count"] == 3
    assert summary["with_stars"] == 2
    assert summary["missing_stars"] == 1
    assert summary["blue_chips"] == 2
    assert summary["mean_rating"] == 0.97


def test_mean_rating_is_none_rather_than_zero_when_nothing_is_rated():
    assert summarize_recruits([{"stars": 3, "rating": None}])["mean_rating"] is None


def test_star_counts_cover_every_tier_even_when_empty():
    summary = summarize_recruits([{"stars": 4, "rating": 0.9}])
    assert summary["star_counts"] == {5: 0, 4: 1, 3: 0, 2: 0, 1: 0}


def test_empty_class_does_not_divide_by_zero():
    summary = summarize_recruits([])
    assert summary["count"] == 0
    assert summary["mean_rating"] is None
    assert summary["blue_chips"] == 0


def test_build_discloses_recruits_missing_a_star_rating():
    payloads = responses()
    payloads["recruits"] = [{"stars": 4, "rating": 0.9}, {"stars": None, "rating": 0.8}]
    notes = RecruitingClass().build(payloads, omitted=set()).notes
    assert any("no star rating" in n for n in notes)


def test_build_stays_quiet_when_the_class_is_complete():
    # The real Michigan 2024 class has stars and ratings on every recruit.
    notes = RecruitingClass().build(responses(), omitted=set()).notes
    assert not any("no star rating" in n for n in notes)
    assert not any("no composite rating" in n for n in notes)


def test_empty_class_is_disclosed():
    payloads = responses()
    payloads["recruits"] = []
    notes = RecruitingClass().build(payloads, omitted=set()).notes
    assert any("no recruits" in n for n in notes)


# -- national talent ranking ------------------------------------------------


def test_talent_rank_is_derived_locally_from_the_national_table():
    rows = [
        {"team": "A", "talent": 900.0},
        {"team": "B", "talent": 990.0},
        {"team": "C", "talent": 950.0},
    ]
    assert talent_standing(rows, "B") == {"talent": 990.0, "rank": 1, "of": 3}
    assert talent_standing(rows, "A") == {"talent": 900.0, "rank": 3, "of": 3}


def test_talent_rank_ignores_rows_without_a_score():
    rows = [{"team": "A", "talent": None}, {"team": "B", "talent": 10.0}]
    assert talent_standing(rows, "B")["of"] == 1


def test_absent_team_yields_no_rank_rather_than_a_wrong_one():
    standing = talent_standing([{"team": "A", "talent": 1.0}], "Nobody")
    assert standing["rank"] is None
    assert standing["talent"] is None


def test_missing_talent_rank_is_disclosed():
    payloads = responses()
    payloads["talent"] = [{"team": "Somebody Else", "talent": 500.0}]
    notes = RecruitingClass().build(payloads, omitted=set()).notes
    assert any("talent table" in n for n in notes)


# -- against real captured data ---------------------------------------------


def test_build_reads_the_real_class():
    sections = RecruitingClass().build(responses(), omitted=set()).sections
    assert sections["team"] == "Michigan"
    assert sections["class"]["rank"] > 0
    assert sections["class"]["count"] > 0
    assert sections["class"]["with_stars"] == sections["class"]["count"]


def test_build_ranks_the_team_nationally():
    talent = RecruitingClass().build(responses(), omitted=set()).sections["talent"]
    assert 1 <= talent["rank"] <= talent["of"]


def test_build_summarizes_draft_outcomes():
    draft = RecruitingClass().build(responses(), omitted=set()).sections["draft"]
    assert draft["picks"] == len(draft["selections"])
    assert sum(draft["by_round"].values()) == draft["picks"]


def test_build_renders_both_charts():
    charts = RecruitingClass().build(responses(), omitted=set()).charts
    assert charts["star_distribution"].startswith("<svg")
    assert charts["recruit_states"].startswith("<svg")
