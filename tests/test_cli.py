import json
from datetime import UTC, datetime
from pathlib import Path

import httpx

import cfb_cli.cli as cli_module
from cfb_cli.cli import main
from cfbd_core.cache import Cache
from cfbd_core.client import Client

INFO = json.loads((Path(__file__).parent / "fixtures" / "info.json").read_text())
NOW = datetime(2026, 8, 6, 12, 0, tzinfo=UTC)

# Shared /teams fixture for resolver-touching tests. Mirrors tests/test_resolve.py.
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

# 2026 season kicks off 2026-08-29, which is after NOW (2026-08-06) — the
# season exists on the calendar but has not started yet.
CALENDAR_2026 = [{"season": 2026, "week": 1, "startDate": "2026-08-29T00:00:00Z"}]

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
        if request.url.path == "/teams":
            return httpx.Response(200, json=TEAMS)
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
    captured = capsys.readouterr()
    # Resolved-team line is human context on stderr; the cost preview is the
    # command's actual output on stdout.
    assert "team-season · Michigan · 2024" in captured.err
    assert "8 calls" in captured.out
    # Resolving the team name costs a /teams lookup; the recipe's own calls
    # (declared, not fetched, in a dry run) must still not be spent.
    assert "/games" not in seen


def test_report_rejects_an_unknown_recipe(tmp_path, capsys):
    code = main(
        ["report", "not-a-recipe", "--team", "Michigan", "--year", "2024"],
        client_factory=client_factory(tmp_path),
    )
    assert code == 1
    assert "not-a-recipe" in capsys.readouterr().err


# -- Finding 1: the resolver is wired into `report`, not just implemented ----


def test_report_resolves_a_team_alias_before_fetching(tmp_path, capsys):
    """`--team MICH` must reach the recipe as canonical 'Michigan', not the
    alias — otherwise every declared call carries the wrong `team` param."""
    captured: dict[str, list[dict[str, str]]] = {}

    def handler(request):
        captured.setdefault(request.url.path, []).append(dict(request.url.params))
        if request.url.path == "/teams":
            return httpx.Response(200, json=TEAMS)
        if request.url.path == "/info":
            return httpx.Response(200, json=INFO)
        return httpx.Response(200, json=[])

    def factory():
        return Client(
            api_key="k",
            cache=Cache(tmp_path / "c.sqlite"),
            transport=httpx.MockTransport(handler),
            clock=lambda: NOW,
        )

    code = main(
        ["report", "team-season", "--team", "MICH", "--year", "2024"],
        client_factory=factory,
    )
    assert code == 0
    assert "team-season · Michigan · 2024" in capsys.readouterr().err
    assert captured["/games"][0]["team"] == "Michigan"


def test_report_unresolvable_team_exits_1_naming_the_bad_input(tmp_path, capsys):
    factory = client_factory(tmp_path, **{"/teams": TEAMS})
    code = main(
        ["report", "team-season", "--team", "Michgan", "--year", "2024", "--dry-run"],
        client_factory=factory,
    )
    assert code == 1
    assert "Michgan" in capsys.readouterr().err


def test_report_year_omitted_resolves_via_calendar_not_the_calendar_year(
    tmp_path, capsys, monkeypatch
):
    """In August the current calendar year has not kicked off yet. Omitting
    --year must fall back to last season via /calendar, not default to
    datetime.now().year and silently return empty results everywhere."""
    fixed_now = datetime(2026, 8, 6, 12, 0, tzinfo=UTC)

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed_now

    monkeypatch.setattr(cli_module, "datetime", FixedDateTime)

    factory = client_factory(tmp_path, **{"/teams": TEAMS, "/calendar": CALENDAR_2026})
    code = main(
        ["report", "team-season", "--team", "Michigan", "--dry-run"],
        client_factory=factory,
    )
    assert code == 0
    assert "team-season · Michigan · 2025" in capsys.readouterr().err


# -- the recipe registry and its new flags ----------------------------------


def _report_factory(tmp_path, **extra):
    payloads = {"/info": INFO, "/teams": [
        {"school": "Michigan", "mascot": "Wolverines", "abbreviation": "MICH",
         "alternateNames": ["U-M"]},
        {"school": "Ohio State", "mascot": "Buckeyes", "abbreviation": "OSU",
         "alternateNames": []},
    ]}
    payloads.update(extra)

    def handler(request):
        return httpx.Response(200, json=payloads.get(request.url.path, []))

    def factory():
        return Client(
            api_key="k",
            cache=Cache(tmp_path / "c.sqlite"),
            transport=httpx.MockTransport(handler),
            clock=lambda: NOW,
        )

    return factory


def test_report_lists_all_four_recipes_when_the_name_is_unknown(tmp_path, capsys):
    assert main(["report", "nope", "--team", "Michigan", "--year", "2024"],
                client_factory=_report_factory(tmp_path)) == 1
    err = capsys.readouterr().err
    for name in ("team-season", "matchup", "betting-edge", "recruiting-class"):
        assert name in err


def test_matchup_requires_an_opponent(tmp_path, capsys):
    assert main(["report", "matchup", "--team", "Michigan", "--year", "2024"],
                client_factory=_report_factory(tmp_path)) == 1
    assert "--vs" in capsys.readouterr().err


def test_vs_is_rejected_by_single_team_recipes(tmp_path, capsys):
    assert main(["report", "team-season", "--team", "Michigan", "--vs", "Ohio State",
                 "--year", "2024"], client_factory=_report_factory(tmp_path)) == 1
    assert "does not take --vs" in capsys.readouterr().err


def test_matchup_resolves_both_team_aliases(tmp_path, capsys):
    assert main(["report", "matchup", "--team", "MICH", "--vs", "OSU", "--year", "2024",
                 "--dry-run"], client_factory=_report_factory(tmp_path)) == 0
    assert "Michigan vs Ohio State" in capsys.readouterr().err


def test_matchup_unresolvable_opponent_exits_1(tmp_path, capsys):
    assert main(["report", "matchup", "--team", "Michigan", "--vs", "Ohia State",
                 "--year", "2024"], client_factory=_report_factory(tmp_path)) == 1
    assert "Ohia State" in capsys.readouterr().err


def test_max_calls_refuses_an_over_budget_run(tmp_path, capsys):
    assert main(["report", "matchup", "--team", "Michigan", "--vs", "Ohio State",
                 "--year", "2024", "--max-calls", "2"],
                client_factory=_report_factory(tmp_path)) == 1
    assert "over the budget" in capsys.readouterr().err


def test_dry_run_is_not_blocked_by_max_calls(tmp_path, capsys):
    assert main(["report", "matchup", "--team", "Michigan", "--vs", "Ohio State",
                 "--year", "2024", "--max-calls", "1", "--dry-run"],
                client_factory=_report_factory(tmp_path)) == 0
    assert "9 calls" in capsys.readouterr().out


def test_get_dry_run_reports_cost_without_fetching(tmp_path, capsys):
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return httpx.Response(200, json=INFO if request.url.path == "/info" else [])

    def factory():
        return Client(api_key="k", cache=Cache(tmp_path / "c.sqlite"),
                      transport=httpx.MockTransport(handler), clock=lambda: NOW)

    assert main(["get", "/games", "year=2019", "--dry-run"], client_factory=factory) == 0
    assert "1 calls" in capsys.readouterr().out
    assert "/games" not in seen


def test_get_dry_run_catches_a_bad_parameter_before_spending(tmp_path, capsys):
    assert main(["get", "/games", "yr=2019", "--dry-run"],
                client_factory=_report_factory(tmp_path)) == 1
    assert "does not accept" in capsys.readouterr().err


def test_get_dry_run_flags_a_gated_endpoint(tmp_path, capsys):
    assert main(["get", "/wepa/team/season", "year=2024", "--dry-run"],
                client_factory=_report_factory(tmp_path)) == 0
    assert "unavailable on this tier" in capsys.readouterr().out


def test_report_stdout_is_pure_json_so_it_can_be_piped(tmp_path, capsys):
    # The resolved-team line is human context and belongs on stderr; mixing it
    # into stdout makes `cfbd report ... > out.json` unparseable.
    assert main(["report", "team-season", "--team", "MICH", "--year", "2024"],
                client_factory=_report_factory(tmp_path)) == 0
    captured = capsys.readouterr()
    json.loads(captured.out)
    assert "Michigan" in captured.err
