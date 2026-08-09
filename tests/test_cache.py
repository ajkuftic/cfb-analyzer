from datetime import UTC, datetime, timedelta

from cfbd_core.cache import Cache, Tier, expires_at, tier_for

NOW = datetime(2026, 8, 6, 12, 0, tzinfo=UTC)


def test_completed_season_is_immutable():
    params = {"year": 2019, "team": "Michigan"}
    assert tier_for("/games", params, current_season=2025) is Tier.IMMUTABLE


def test_current_season_is_weekly():
    params = {"year": 2025, "team": "Michigan"}
    assert tier_for("/games", params, current_season=2025) is Tier.WEEKLY


def test_unscoped_reference_endpoints_are_reference_tier():
    # Without a year these describe the present, so they get a 30-day TTL
    # rather than caching forever.
    assert tier_for("/teams", {}, current_season=2025) is Tier.REFERENCE
    assert tier_for("/venues", {}, current_season=2025) is Tier.REFERENCE
    assert tier_for("/conferences", {}, current_season=2025) is Tier.REFERENCE


def test_live_endpoints_bypass():
    assert tier_for("/lines", {"year": 2025}, current_season=2025) is Tier.LIVE


def test_yearless_query_is_weekly_not_immutable():
    assert tier_for("/rankings", {}, current_season=2025) is Tier.WEEKLY


def test_immutable_never_expires():
    assert expires_at(Tier.IMMUTABLE, NOW) is None


def test_reference_expires_in_thirty_days():
    assert expires_at(Tier.REFERENCE, NOW) == NOW + timedelta(days=30)


def test_live_is_already_expired():
    assert expires_at(Tier.LIVE, NOW) == NOW


def test_weekly_expires_next_tuesday_six_am_eastern():
    # 2026-08-06 is a Thursday; the next Tuesday is 2026-08-11.
    result = expires_at(Tier.WEEKLY, NOW)
    assert result.astimezone(UTC).isoformat() == "2026-08-11T10:00:00+00:00"


def test_weekly_on_tuesday_before_six_expires_same_day():
    tuesday_5am_et = datetime(2026, 8, 11, 9, 0, tzinfo=UTC)  # 05:00 ET
    assert expires_at(Tier.WEEKLY, tuesday_5am_et).astimezone(UTC).isoformat() == (
        "2026-08-11T10:00:00+00:00"
    )


def test_weekly_on_tuesday_after_six_rolls_to_next_week():
    tuesday_7am_et = datetime(2026, 8, 11, 11, 0, tzinfo=UTC)  # 07:00 ET
    assert expires_at(Tier.WEEKLY, tuesday_7am_et).astimezone(UTC).isoformat() == (
        "2026-08-18T10:00:00+00:00"
    )


def test_roundtrip_returns_stored_payload(tmp_path):
    cache = Cache(tmp_path / "c.sqlite")
    cache.put("/games", {"year": 2019}, [{"id": 1}], tier=Tier.IMMUTABLE, now=NOW)
    assert cache.get("/games", {"year": 2019}, now=NOW) == [{"id": 1}]


def test_miss_returns_none(tmp_path):
    cache = Cache(tmp_path / "c.sqlite")
    assert cache.get("/games", {"year": 2019}, now=NOW) is None


def test_parameter_order_does_not_affect_key(tmp_path):
    cache = Cache(tmp_path / "c.sqlite")
    cache.put("/games", {"year": 2019, "team": "Michigan"}, ["x"], tier=Tier.IMMUTABLE, now=NOW)
    assert cache.get("/games", {"team": "Michigan", "year": 2019}, now=NOW) == ["x"]


def test_different_params_are_different_entries(tmp_path):
    cache = Cache(tmp_path / "c.sqlite")
    cache.put("/games", {"year": 2019}, ["a"], tier=Tier.IMMUTABLE, now=NOW)
    cache.put("/games", {"year": 2020}, ["b"], tier=Tier.IMMUTABLE, now=NOW)
    assert cache.get("/games", {"year": 2019}, now=NOW) == ["a"]
    assert cache.get("/games", {"year": 2020}, now=NOW) == ["b"]


def test_expired_entry_is_a_miss(tmp_path):
    cache = Cache(tmp_path / "c.sqlite")
    cache.put("/teams", {}, ["x"], tier=Tier.REFERENCE, now=NOW)
    assert cache.get("/teams", {}, now=NOW + timedelta(days=31)) is None


def test_unexpired_entry_is_a_hit(tmp_path):
    cache = Cache(tmp_path / "c.sqlite")
    cache.put("/teams", {}, ["x"], tier=Tier.REFERENCE, now=NOW)
    assert cache.get("/teams", {}, now=NOW + timedelta(days=29)) == ["x"]


def test_live_tier_is_never_a_hit(tmp_path):
    cache = Cache(tmp_path / "c.sqlite")
    cache.put("/lines", {"year": 2025}, ["x"], tier=Tier.LIVE, now=NOW)
    assert cache.get("/lines", {"year": 2025}, now=NOW) is None


def test_put_overwrites_existing_entry(tmp_path):
    cache = Cache(tmp_path / "c.sqlite")
    cache.put("/games", {"year": 2019}, ["old"], tier=Tier.IMMUTABLE, now=NOW)
    cache.put("/games", {"year": 2019}, ["new"], tier=Tier.IMMUTABLE, now=NOW)
    assert cache.get("/games", {"year": 2019}, now=NOW) == ["new"]


def test_cache_persists_across_instances(tmp_path):
    path = tmp_path / "c.sqlite"
    first = Cache(path)
    first.put("/games", {"year": 2019}, ["x"], tier=Tier.IMMUTABLE, now=NOW)
    first.close()
    assert Cache(path).get("/games", {"year": 2019}, now=NOW) == ["x"]


def test_completed_season_beats_the_live_endpoint_list():
    # Closing lines for a finished season never change again. Treating /lines
    # as live regardless of year re-fetches immutable data every single run.
    assert tier_for("/lines", {"year": 2024}, current_season=2025) is Tier.IMMUTABLE


def test_current_season_live_endpoint_is_still_live():
    assert tier_for("/lines", {"year": 2025}, current_season=2025) is Tier.LIVE


def test_yearless_live_endpoint_is_still_live():
    assert tier_for("/scoreboard", {}, current_season=2025) is Tier.LIVE
    assert tier_for("/live/plays", {"gameId": 1}, current_season=2025) is Tier.LIVE


def test_completed_season_beats_the_reference_list_too():
    # A year-scoped /teams query for a finished season is equally immutable.
    assert tier_for("/teams", {"year": 2019}, current_season=2025) is Tier.IMMUTABLE
