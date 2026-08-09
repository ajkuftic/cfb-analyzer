"""Live API tests. Opt-in: `pytest -m live`.

Restraint is deliberate — the free tier allows 1,000 calls per month, so the
suite verifies the contract rather than exercising breadth. /info is free, and
the /roster call is cached permanently after the first run.
"""

from datetime import UTC, datetime

import pytest

from cfbd_core.cache import Cache
from cfbd_core.client import Client
from cfbd_core.resolve import TeamResolver, current_season

pytestmark = pytest.mark.live


@pytest.fixture
def client(tmp_path):
    return Client(cache=Cache(tmp_path / "e2e.sqlite"))


def test_info_reports_a_real_tier(client):
    quota = client.info()
    assert quota.monthly_limit > 0
    assert 0 <= quota.used <= quota.monthly_limit
    assert quota.tier_name


def test_info_costs_nothing(client):
    before = client.info().used
    client.info()
    client.info()
    assert client.info().used == before


def test_roster_matches_the_documented_shape(client):
    roster = client.get("/roster", {"team": "Michigan", "year": 2024})
    assert len(roster) > 100
    assert {"id", "firstName", "lastName", "position", "weight"} <= set(roster[0])


def test_second_identical_request_spends_nothing(client):
    client.get("/roster", {"team": "Michigan", "year": 2024})
    before = client.info().used
    client.get("/roster", {"team": "Michigan", "year": 2024})
    assert client.info().used == before


def test_team_resolution_against_live_data(client):
    resolver = TeamResolver.from_client(client)
    assert resolver.canonical("MICH") == "Michigan"


def test_season_default_is_a_season_that_has_started(client):
    season = current_season(client, now=datetime.now(UTC))
    assert season <= datetime.now(UTC).year
    assert client.get("/games", {"year": season, "team": "Michigan"})
