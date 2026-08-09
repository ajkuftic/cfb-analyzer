import pytest

from cfb_reports.recipes.base import Bundle, Call, run
from cfbd_core.errors import CallBudgetExceededError, FeatureUnavailableError


class FakeQuota:
    def __init__(self, features=frozenset()):
        self.features = features
        self.remaining = 900
        self.tier_name = "Free"


class FakeClient:
    def __init__(self, payloads, features=frozenset(), cached=()):
        self._payloads = payloads
        self._features = features
        self._cached = set(cached)
        self.fetched = []

    def info(self):
        return FakeQuota(self._features)

    def get(self, endpoint, params=None):
        self.fetched.append(endpoint)
        return self._payloads[endpoint]

    def estimate(self, calls):
        from cfbd_core.client import CostEstimate

        cached = sum(1 for endpoint, _ in calls if endpoint in self._cached)
        return CostEstimate(
            total=len(calls), cached=cached, to_fetch=len(calls) - cached, remaining=900
        )


class ToyRecipe:
    name = "toy"
    requires = frozenset()
    enriches = frozenset({"adjustedMetrics"})

    def declare(self, params, *, features):
        calls = [Call("games", "/games", {"year": params["year"]})]
        if "adjustedMetrics" in features:
            calls.append(Call("wepa", "/wepa/team/season", {"year": params["year"]}))
        return calls

    def build(self, responses, *, omitted):
        return Bundle(
            recipe="toy",
            params={},
            sections={"games": responses["games"], "wepa": responses.get("wepa")},
            charts={},
            notes=[f"omitted: {sorted(omitted)}"] if omitted else [],
        )


class GatedRecipe(ToyRecipe):
    name = "gated"
    requires = frozenset({"scoreboard"})
    enriches = frozenset()

    def declare(self, params, *, features):
        return [Call("board", "/scoreboard", {})]


def test_runs_and_returns_bundle():
    client = FakeClient({"/games": [{"id": 1}]})
    bundle = run(ToyRecipe(), client, {"year": 2024})
    assert bundle.sections["games"] == [{"id": 1}]


def test_optional_enrichment_skipped_when_feature_absent():
    client = FakeClient({"/games": [{"id": 1}]})
    bundle = run(ToyRecipe(), client, {"year": 2024})
    assert "/wepa/team/season" not in client.fetched
    assert bundle.sections["wepa"] is None
    assert bundle.notes == ["omitted: ['adjustedMetrics']"]


def test_optional_enrichment_included_when_feature_present():
    client = FakeClient(
        {"/games": [{"id": 1}], "/wepa/team/season": [{"team": "Michigan"}]},
        features=frozenset({"adjustedMetrics"}),
    )
    bundle = run(ToyRecipe(), client, {"year": 2024})
    assert bundle.sections["wepa"] == [{"team": "Michigan"}]
    assert bundle.notes == []


def test_required_feature_missing_fails_before_any_fetch():
    client = FakeClient({"/scoreboard": []})
    with pytest.raises(FeatureUnavailableError) as exc:
        run(GatedRecipe(), client, {"year": 2024})
    assert "scoreboard" in str(exc.value)
    assert client.fetched == []


def test_dry_run_fetches_nothing_and_returns_estimate():
    client = FakeClient({"/games": [{"id": 1}]})
    estimate = run(ToyRecipe(), client, {"year": 2024}, dry_run=True)
    assert client.fetched == []
    assert estimate.total == 1
    assert estimate.to_fetch == 1


def test_dry_run_counts_cached_calls():
    client = FakeClient({"/games": [{"id": 1}]}, cached={"/games"})
    estimate = run(ToyRecipe(), client, {"year": 2024}, dry_run=True)
    assert estimate.cached == 1
    assert estimate.to_fetch == 0


def test_call_name_keys_the_response_map():
    client = FakeClient({"/games": [{"id": 9}]})
    assert run(ToyRecipe(), client, {"year": 2024}).sections["games"] == [{"id": 9}]


# -- per-operation call budget ----------------------------------------------


class WideRecipe(ToyRecipe):
    name = "wide"
    enriches = frozenset()

    def declare(self, params, *, features):
        return [Call(f"c{i}", "/games", {"year": 2000 + i}) for i in range(10)]

    def build(self, responses, *, omitted):
        return Bundle(recipe="wide", params={}, sections=responses, charts={}, notes=[])


def test_run_refuses_when_the_budget_would_be_exceeded():
    client = FakeClient({"/games": [{"id": 1}]})
    with pytest.raises(CallBudgetExceededError) as exc:
        run(WideRecipe(), client, {"year": 2024}, max_calls=3)
    assert "10 calls" in str(exc.value)
    assert client.fetched == []  # refused before spending anything


def test_run_proceeds_when_within_budget():
    client = FakeClient({"/games": [{"id": 1}]})
    bundle = run(WideRecipe(), client, {"year": 2024}, max_calls=10)
    assert len(client.fetched) == 10
    assert bundle.recipe == "wide"


def test_budget_counts_only_uncached_calls():
    # Re-running a cached report must not trip the budget.
    client = FakeClient({"/games": [{"id": 1}]}, cached={"/games"})
    bundle = run(WideRecipe(), client, {"year": 2024}, max_calls=1)
    assert bundle.recipe == "wide"


def test_dry_run_is_never_blocked_by_the_budget():
    client = FakeClient({"/games": [{"id": 1}]})
    estimate = run(WideRecipe(), client, {"year": 2024}, dry_run=True, max_calls=1)
    assert estimate.total == 10
    assert client.fetched == []
