import pytest

from cfbd_core import catalog
from cfbd_core.errors import InvalidParameterError, UnknownEndpointError
from cfbd_core.features import gated_endpoints


def test_catalog_has_seventy_one_endpoints():
    assert len(catalog.endpoints()) == 71


def test_known_endpoint_carries_tag_and_params():
    games = catalog.get("/games")
    assert games.tag == "games"
    assert "year" in games.params
    assert "team" in games.params


def test_required_parameters_are_marked():
    assert catalog.get("/plays").params["year"] is True
    assert catalog.get("/games").params["year"] is False


def test_unknown_endpoint_raises():
    with pytest.raises(UnknownEndpointError):
        catalog.get("/not-a-real-endpoint")


def test_validate_accepts_known_parameters():
    catalog.validate_params("/games", {"year": 2024, "team": "Michigan"})


def test_validate_rejects_unknown_parameter():
    # CFBD silently ignores unrecognized parameters and returns an empty list,
    # so catching this locally is the difference between a clear error and a
    # confusing empty report.
    with pytest.raises(InvalidParameterError) as exc:
        catalog.validate_params("/games", {"yr": 2024})
    assert "yr" in str(exc.value)


def test_validate_rejects_missing_required_parameter():
    with pytest.raises(InvalidParameterError) as exc:
        catalog.validate_params("/plays", {"week": 1})
    assert "year" in str(exc.value)


def test_every_gated_endpoint_exists_in_the_catalog():
    # features.py is hand-maintained; this catches drift against the spec.
    missing = gated_endpoints() - set(catalog.endpoints())
    assert missing == set()


def test_spec_version_is_recorded():
    assert catalog.SPEC_VERSION == "5.22.0"
