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
from cfbd_core.errors import FeatureUnavailableError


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

    if dry_run:
        return client.estimate([(call.endpoint, call.params) for call in calls])

    responses = {call.name: client.get(call.endpoint, call.params) for call in calls}
    omitted = set(recipe.enriches) - set(features)
    return recipe.build(responses, omitted=omitted)
