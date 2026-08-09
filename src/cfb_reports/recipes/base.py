"""Recipe protocol.

A recipe separates declaring what it would fetch from transforming what it
fetched. `declare()` performs no I/O, which is what makes an accurate cost
preview possible before any call is spent. `build()` is a pure function, which
is what makes it testable against fixtures without a network.

Features come in two flavours. A `requires` feature that is absent fails before
spending anything. An `enriches` feature that is absent is skipped, and the
omission is disclosed in the bundle rather than hidden.
"""

from __future__ import annotations

from collections.abc import Mapping, Set
from dataclasses import dataclass, field
from typing import Any, Protocol

from cfbd_core.client import Client, CostEstimate
from cfbd_core.config import resolve_max_calls
from cfbd_core.errors import CallBudgetExceededError, FeatureUnavailableError


@dataclass(frozen=True, slots=True)
class Call:
    name: str  # key under which the response appears in build()'s input
    endpoint: str
    params: dict[str, Any]


@dataclass(slots=True)
class Bundle:
    recipe: str
    params: dict[str, Any]
    sections: dict[str, Any]
    charts: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def first_row(rows: Any) -> dict[str, Any]:
    """CFBD returns single-team queries as a one-element array."""
    if isinstance(rows, Mapping):
        return dict(rows)
    return dict(rows[0]) if rows else {}


class Recipe(Protocol):
    name: str
    requires: Set[str]
    enriches: Set[str]

    def declare(self, params: Mapping[str, Any], *, features: Set[str]) -> list[Call]: ...

    def build(self, responses: Mapping[str, Any], *, omitted: Set[str]) -> Bundle: ...


def run(
    recipe: Recipe,
    client: Client,
    params: Mapping[str, Any],
    *,
    dry_run: bool = False,
    max_calls: int | None = None,
) -> Bundle | CostEstimate:
    """Execute a recipe, or estimate its cost without spending a call."""
    features = client.info().features

    missing_required = set(recipe.requires) - set(features)
    if missing_required:
        raise FeatureUnavailableError(
            f"Recipe '{recipe.name}' requires {sorted(missing_required)}, which this tier "
            "does not include. See https://collegefootballdata.com/api-tiers"
        )

    calls = recipe.declare(params, features=features)
    estimate = client.estimate([(call.endpoint, call.params) for call in calls])

    if dry_run:
        return estimate

    # The budget check runs on every real execution, not just dry runs — the
    # estimate is free, and a run that would blow the budget should refuse
    # before spending the first call rather than partway through.
    budget = resolve_max_calls() if max_calls is None else max_calls
    if estimate.to_fetch > budget:
        raise CallBudgetExceededError(
            f"Recipe '{recipe.name}' would spend {estimate.to_fetch} calls, over the "
            f"budget of {budget}. Re-run with --max-calls to raise it, or set "
            f"CFBD_MAX_CALLS. {estimate.describe()}"
        )

    responses = {call.name: client.get(call.endpoint, call.params) for call in calls}
    omitted = set(recipe.enriches) - set(features)
    return recipe.build(responses, omitted=omitted)
