from datetime import UTC, datetime

import pytest

from cfbd_core.errors import UnknownTeamError
from cfbd_core.resolve import TeamResolver, current_season

TEAMS = [
    {
        "id": 130,
        "school": "Michigan",
        "mascot": "Wolverines",
        "abbreviation": "MICH",
        "alternateNames": ["U-M", "Michigan Wolverines"],
        "conference": "Big Ten",
    },
    {
        "id": 194,
        "school": "Ohio State",
        "mascot": "Buckeyes",
        "abbreviation": "OSU",
        "alternateNames": ["Ohio St"],
        "conference": "Big Ten",
    },
]


def test_exact_school_name():
    assert TeamResolver(TEAMS).canonical("Michigan") == "Michigan"


def test_is_case_insensitive():
    assert TeamResolver(TEAMS).canonical("michigan") == "Michigan"


def test_resolves_abbreviation():
    assert TeamResolver(TEAMS).canonical("MICH") == "Michigan"


def test_resolves_mascot():
    assert TeamResolver(TEAMS).canonical("Wolverines") == "Michigan"


def test_resolves_alternate_name():
    assert TeamResolver(TEAMS).canonical("U-M") == "Michigan"


def test_ignores_surrounding_whitespace():
    assert TeamResolver(TEAMS).canonical("  Ohio State  ") == "Ohio State"


def test_unknown_team_raises_with_suggestions():
    with pytest.raises(UnknownTeamError) as exc:
        TeamResolver(TEAMS).canonical("Michgan")
    assert "Michgan" in str(exc.value)


def test_record_returns_full_team_entry():
    assert TeamResolver(TEAMS).record("MICH")["conference"] == "Big Ten"


def test_school_name_wins_over_another_teams_alternate():
    # Guards against an alternate name shadowing a real school.
    teams = TEAMS + [{"school": "Buckeyes", "mascot": "", "abbreviation": "", "alternateNames": []}]
    assert TeamResolver(teams).canonical("Buckeyes") == "Buckeyes"


class FakeClient:
    def __init__(self, calendar_by_year, teams=TEAMS):
        self._calendar = calendar_by_year
        self._teams = teams
        self.calls = []

    def get(self, endpoint, params=None):
        self.calls.append((endpoint, params))
        if endpoint == "/teams":
            return self._teams
        if endpoint == "/calendar":
            return self._calendar.get(params["year"], [])
        raise AssertionError(endpoint)


def test_current_season_uses_this_year_when_it_has_started():
    now = datetime(2026, 10, 1, tzinfo=UTC)
    client = FakeClient({2026: [{"season": 2026, "week": 1, "startDate": "2026-08-29T00:00:00Z"}]})
    assert current_season(client, now=now) == 2026


def test_current_season_falls_back_when_season_has_not_kicked_off():
    # 2026-08-06: the 2026 season exists on the calendar but has not started.
    now = datetime(2026, 8, 6, tzinfo=UTC)
    client = FakeClient({2026: [{"season": 2026, "week": 1, "startDate": "2026-08-29T00:00:00Z"}]})
    assert current_season(client, now=now) == 2025


def test_current_season_falls_back_when_calendar_is_empty():
    now = datetime(2026, 8, 6, tzinfo=UTC)
    assert current_season(FakeClient({2026: []}), now=now) == 2025


def test_resolver_from_client_fetches_teams_once():
    client = FakeClient({})
    TeamResolver.from_client(client)
    assert client.calls == [("/teams", None)]
