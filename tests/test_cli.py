import json
from datetime import UTC, datetime
from pathlib import Path

import httpx

from cfb_cli.cli import main
from cfbd_core.cache import Cache
from cfbd_core.client import Client

INFO = json.loads((Path(__file__).parent / "fixtures" / "info.json").read_text())
NOW = datetime(2026, 8, 6, 12, 0, tzinfo=UTC)

USAGE = {
    "window": {"start": "2026-07-30T14:01:30.683Z", "end": "2026-08-06T14:01:30.683Z"},
    "totals": {"requests": 14, "cfbRequests": 14, "cbbRequests": 0, "uniqueEndpoints": 2},
    "topEndpoints": [{"api": "cfb", "endpoint": "/info", "requests": 9}],
}


def client_factory(tmp_path, **responses):
    def handler(request):
        payload = responses.get(request.url.path, INFO)
        return httpx.Response(200, json=payload)

    def factory():
        return Client(
            api_key="test-key",
            cache=Cache(tmp_path / "c.sqlite"),
            transport=httpx.MockTransport(handler),
            clock=lambda: NOW,
        )

    return factory


def test_info_prints_tier_and_remaining(tmp_path, capsys):
    assert main(["info"], client_factory=client_factory(tmp_path)) == 0
    out = capsys.readouterr().out
    assert "Free" in out
    assert "999" in out


def test_info_never_prints_the_key(tmp_path, capsys):
    main(["info"], client_factory=client_factory(tmp_path))
    assert "test-key" not in capsys.readouterr().out


def test_usage_warns_that_totals_are_not_spend(tmp_path, capsys):
    factory = client_factory(tmp_path, **{"/info/usage": USAGE})
    assert main(["usage"], client_factory=factory) == 0
    out = capsys.readouterr().out
    assert "14" in out
    assert "not billed" in out.lower()


def test_get_prints_json(tmp_path, capsys):
    factory = client_factory(tmp_path, **{"/teams": [{"school": "Michigan"}]})
    assert main(["get", "/teams"], client_factory=factory) == 0
    assert json.loads(capsys.readouterr().out) == [{"school": "Michigan"}]


def test_get_accepts_key_value_parameters(tmp_path, capsys):
    factory = client_factory(tmp_path, **{"/games": [{"id": 1}]})
    assert main(["get", "/games", "year=2019", "team=Michigan"], client_factory=factory) == 0
    assert json.loads(capsys.readouterr().out) == [{"id": 1}]


def test_get_coerces_integer_parameters(tmp_path, capsys):
    captured = {}

    def handler(request):
        captured["params"] = dict(request.url.params)
        return httpx.Response(200, json=INFO if request.url.path == "/info" else [])

    def factory():
        return Client(
            api_key="k",
            cache=Cache(tmp_path / "c.sqlite"),
            transport=httpx.MockTransport(handler),
            clock=lambda: NOW,
        )

    main(["get", "/games", "year=2019"], client_factory=factory)
    assert captured["params"]["year"] == "2019"


def test_unknown_endpoint_exits_nonzero_with_message(tmp_path, capsys):
    assert main(["get", "/nope"], client_factory=client_factory(tmp_path)) == 1
    assert "not in the CFBD catalog" in capsys.readouterr().err


def test_malformed_parameter_exits_nonzero(tmp_path, capsys):
    assert main(["get", "/teams", "bogus"], client_factory=client_factory(tmp_path)) == 1
    assert "key=value" in capsys.readouterr().err


def test_report_dry_run_prints_cost_and_fetches_nothing(tmp_path, capsys):
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return httpx.Response(200, json=INFO)

    def factory():
        return Client(
            api_key="k",
            cache=Cache(tmp_path / "c.sqlite"),
            transport=httpx.MockTransport(handler),
            clock=lambda: NOW,
        )

    code = main(
        ["report", "team-season", "--team", "Michigan", "--year", "2024", "--dry-run"],
        client_factory=factory,
    )
    assert code == 0
    assert "8 calls" in capsys.readouterr().out
    assert "/games" not in seen


def test_report_rejects_an_unknown_recipe(tmp_path, capsys):
    code = main(
        ["report", "not-a-recipe", "--team", "Michigan", "--year", "2024"],
        client_factory=client_factory(tmp_path),
    )
    assert code == 1
    assert "not-a-recipe" in capsys.readouterr().err
