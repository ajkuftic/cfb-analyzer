"""Endpoint catalog.

Wraps the generated _catalog_data module with lookup and parameter validation.
Validation matters more than it looks: CFBD ignores unrecognized query
parameters and returns an empty array, so a typo produces a plausible-looking
empty report instead of an error.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from cfbd_core._catalog_data import ENDPOINTS, SPEC_URL, SPEC_VERSION
from cfbd_core.errors import InvalidParameterError, UnknownEndpointError

__all__ = ["Endpoint", "SPEC_URL", "SPEC_VERSION", "endpoints", "get", "validate_params"]


@dataclass(frozen=True, slots=True)
class Endpoint:
    path: str
    tag: str
    params: dict[str, bool]  # name -> required


_ENDPOINTS: dict[str, Endpoint] = {
    path: Endpoint(path=path, tag=entry["tag"], params=dict(entry["params"]))
    for path, entry in ENDPOINTS.items()
}


def endpoints() -> dict[str, Endpoint]:
    return dict(_ENDPOINTS)


def get(path: str) -> Endpoint:
    try:
        return _ENDPOINTS[path]
    except KeyError as exc:
        raise UnknownEndpointError(
            f"{path} is not in the CFBD catalog (spec {SPEC_VERSION})."
        ) from exc


def validate_params(path: str, params: dict[str, Any]) -> None:
    endpoint = get(path)
    unknown = set(params) - set(endpoint.params)
    if unknown:
        raise InvalidParameterError(
            f"{path} does not accept {sorted(unknown)}. "
            f"Accepted parameters: {sorted(endpoint.params)}"
        )
    missing = {name for name, required in endpoint.params.items() if required} - set(params)
    if missing:
        raise InvalidParameterError(f"{path} requires {sorted(missing)}.")
