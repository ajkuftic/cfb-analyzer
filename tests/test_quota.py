import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from cfbd_core.quota import Level, Quota

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "info.json").read_text())


def _info(**overrides):
    payload = dict(FIXTURE)
    payload.update(overrides)
    return payload


def test_parses_recorded_free_tier_payload():
    q = Quota.from_info(FIXTURE)
    assert q.tier_name == "Free"
    assert q.monthly_limit == 1000
    assert q.used == 1
    assert q.remaining == 999
    assert q.shared_pool is True
    assert q.reset_at == datetime(2026, 9, 1, tzinfo=UTC)


def test_features_contains_only_enabled_names():
    assert Quota.from_info(FIXTURE).features == frozenset()


def test_features_reflects_a_paid_tier():
    q = Quota.from_info(
        _info(features={"adjustedMetrics": True, "weather": True, "scoreboard": False})
    )
    assert q.features == frozenset({"adjustedMetrics", "weather"})


def test_fraction_used():
    assert Quota.from_info(_info(usedCalls=250, monthlyLimit=1000)).fraction_used == 0.25


def test_fraction_used_with_zero_limit_does_not_divide_by_zero():
    assert Quota.from_info(_info(usedCalls=0, monthlyLimit=0)).fraction_used == 1.0


@pytest.mark.parametrize(
    ("used", "expected"),
    [
        (0, Level.OK),
        (749, Level.OK),
        (750, Level.WARN),
        (899, Level.WARN),
        (900, Level.HIGH),
        (949, Level.HIGH),
        (950, Level.CRITICAL),
        (1000, Level.CRITICAL),
    ],
)
def test_threshold_boundaries(used, expected):
    assert Quota.from_info(_info(usedCalls=used, monthlyLimit=1000)).level is expected


def test_can_spend_is_false_only_at_critical():
    assert Quota.from_info(_info(usedCalls=900, monthlyLimit=1000)).can_spend is True
    assert Quota.from_info(_info(usedCalls=950, monthlyLimit=1000)).can_spend is False


def test_describe_mentions_remaining_and_reset():
    text = Quota.from_info(FIXTURE).describe()
    assert "999" in text
    assert "2026-09-01" in text


def test_describe_never_contains_a_key():
    # Guards against a future refactor folding credentials into the dataclass.
    assert "Bearer" not in Quota.from_info(FIXTURE).describe()


def test_missing_features_key_raises_rather_than_defaulting():
    payload = _info()
    del payload["features"]
    with pytest.raises(KeyError):
        Quota.from_info(payload)


def test_missing_shared_pool_key_raises_rather_than_defaulting():
    payload = _info()
    del payload["sharedPool"]
    with pytest.raises(KeyError):
        Quota.from_info(payload)
