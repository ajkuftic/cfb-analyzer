import json
from pathlib import Path

from cfb_reports.recipes.team_season import OL_POSITIONS, TeamSeason, summarize_weights

FIXTURES = Path(__file__).parent / "fixtures" / "team_season"


def load(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def responses():
    return {n: load(n) for n in
            ("games", "records", "advanced", "ppa", "sp", "srs", "elo", "roster")}


def test_declares_eight_calls_on_free_tier():
    calls = TeamSeason().declare({"team": "Michigan", "year": 2024}, features=frozenset())
    assert len(calls) == 8
    assert {c.endpoint for c in calls} == {
        "/games", "/records", "/stats/season/advanced", "/ppa/teams",
        "/ratings/sp", "/ratings/srs", "/ratings/elo", "/roster",
    }


def test_declares_wepa_when_adjusted_metrics_available():
    calls = TeamSeason().declare(
        {"team": "Michigan", "year": 2024}, features=frozenset({"adjustedMetrics"})
    )
    assert len(calls) == 9
    assert any(c.endpoint == "/wepa/team/season" for c in calls)


def test_every_call_carries_team_and_year():
    for call in TeamSeason().declare({"team": "Michigan", "year": 2024}, features=frozenset()):
        assert call.params["year"] == 2024
        assert call.params["team"] == "Michigan"


def test_build_is_pure_and_needs_no_network():
    bundle = TeamSeason().build(responses(), omitted=set())
    assert bundle.recipe == "team-season"
    assert bundle.sections["record"]["wins"] > 0
    assert bundle.sections["roster"]["count"] > 100


def test_build_discloses_omitted_enrichment():
    bundle = TeamSeason().build(responses(), omitted={"adjustedMetrics"})
    assert any("adjustedMetrics" in note for note in bundle.notes)
    assert any("PPA" in note for note in bundle.notes)


def test_no_disclosure_when_nothing_omitted():
    bundle = TeamSeason().build(responses(), omitted=set())
    assert not any("adjustedMetrics" in note for note in bundle.notes)


# -- the null-handling requirement, which is where silent wrongness lives ----

def test_weight_summary_reports_its_denominator():
    roster = [
        {"position": "OT", "weight": 300},
        {"position": "OG", "weight": 310},
        {"position": "C", "weight": None},
        {"position": "QB", "weight": 210},
    ]
    result = summarize_weights(roster, OL_POSITIONS)
    assert result["count"] == 3          # three linemen
    assert result["weighed"] == 2        # only two have a weight
    assert result["missing_weight"] == 1
    assert result["total_weight"] == 610
    assert result["mean_weight"] == 305.0


def test_weight_summary_excludes_non_linemen():
    roster = [{"position": "QB", "weight": 210}, {"position": "OT", "weight": 300}]
    assert summarize_weights(roster, OL_POSITIONS)["total_weight"] == 300


def test_weight_summary_handles_all_weights_missing():
    roster = [{"position": "OT", "weight": None}]
    result = summarize_weights(roster, OL_POSITIONS)
    assert result["total_weight"] == 0
    assert result["mean_weight"] is None
    assert result["missing_weight"] == 1


def test_weight_summary_tolerates_absent_position_key():
    # Sparse roster rows carry only id and recruitIds.
    roster = [{"id": "1"}, {"position": "OT", "weight": 300}]
    assert summarize_weights(roster, OL_POSITIONS)["count"] == 1


def test_bundle_notes_flag_missing_offensive_line_weights():
    payloads = responses()
    payloads["roster"] = [
        {"position": "OT", "weight": 300},
        {"position": "OG", "weight": None},
    ]
    bundle = TeamSeason().build(payloads, omitted=set())
    assert any("missing a weight" in note for note in bundle.notes)


def test_bundle_omits_the_note_when_all_linemen_are_weighed():
    payloads = responses()
    payloads["roster"] = [{"position": "OT", "weight": 300}]
    bundle = TeamSeason().build(payloads, omitted=set())
    assert not any("missing a weight" in note for note in bundle.notes)


def test_hometown_geography_counts_only_geocoded_players():
    payloads = responses()
    payloads["roster"] = [
        {"homeState": "MI", "homeLatitude": 42.3, "homeLongitude": -83.0},
        {"homeState": "OH", "homeLatitude": None, "homeLongitude": None},
    ]
    geo = TeamSeason().build(payloads, omitted=set()).sections["roster"]["geography"]
    # geocoded counts players with map coordinates; state_known counts players
    # with a home state. These are different populations on purpose — a
    # consumer must not divide top_states by geocoded and get an inflated
    # fraction.
    assert geo["geocoded"] == 1
    assert geo["state_known"] == 2
    assert geo["top_states"][0] == ("MI", 1)


def test_bundle_notes_flag_geography_denominator_mismatch():
    payloads = responses()
    payloads["roster"] = [
        {"homeState": "MI", "homeLatitude": 42.3, "homeLongitude": -83.0},
        {"homeState": "OH", "homeLatitude": None, "homeLongitude": None},
    ]
    bundle = TeamSeason().build(payloads, omitted=set())
    assert any("map coordinates" in note for note in bundle.notes)


def test_bundle_omits_geography_note_when_denominators_match():
    payloads = responses()
    payloads["roster"] = [
        {"homeState": "MI", "homeLatitude": 42.3, "homeLongitude": -83.0},
    ]
    bundle = TeamSeason().build(payloads, omitted=set())
    assert not any("map coordinates" in note for note in bundle.notes)


def test_build_populates_charts():
    bundle = TeamSeason().build(responses(), omitted=set())
    assert "home_states" in bundle.charts
    assert bundle.charts["home_states"].startswith("<svg")
    assert "hometowns" in bundle.charts


def test_charts_render_even_with_an_empty_roster():
    payloads = responses()
    payloads["roster"] = []
    bundle = TeamSeason().build(payloads, omitted=set())
    assert bundle.charts["home_states"].startswith("<svg")
