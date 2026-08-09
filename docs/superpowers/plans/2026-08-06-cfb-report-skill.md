# CFB Report Skill Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a CollegeFootballData-backed report generator — a reusable core client with caching, quota management and feature gating, plus a `team-season` report recipe that produces data and charts for Claude to publish as an HTML artifact.

**Architecture:** Two packages in one repo. `cfbd_core` owns all API interaction: credential resolution, a SQLite cache tiered by data volatility, quota accounting via the free `/info` endpoint, feature gating, and a generated endpoint catalog. `cfb_reports` sits on top and owns recipes — each declares what it would fetch before fetching (enabling cost preview) and transforms responses into a data bundle plus pre-rendered SVG charts. `cfbd_core` must never import `cfb_reports`; that one-way dependency lets a future MCP server reuse the core.

**Tech Stack:** Python 3.12+, `httpx` (injectable transport for tests), stdlib `sqlite3`, `pytest`, `ruff`. No pandas — datasets are small (a roster is ~139 rows) and stdlib is sufficient. No matplotlib — charts are hand-authored SVG strings, which keeps output dependency-free and theme-aware.

**Spec:** `docs/superpowers/specs/2026-08-06-cfb-report-skill-design.md`

## Global Constraints

- **Never send `If-None-Match`.** A 304 is billed at full price (measured), so conditional requests are strictly dominated. ETags are not stored.
- **Never hardcode tier limits.** `monthlyLimit` comes from `/info` at runtime.
- `/info` and `/info/usage` are free and must never be cached or counted as spend.
- **`/info/usage.totals.requests` is not a spend figure** — it counts unbilled introspection. Only `/info.usedCalls` is authoritative.
- Seven endpoints are feature-gated off the free tier; gating is absent from the OpenAPI spec and lives in a hand-maintained map.
- The API key is never logged, echoed, printed, or included in an exception message.
- **CFBD's field name `totalOpportunies` is misspelled upstream** (missing a `t`). Match their spelling exactly; do not "fix" it.
- Base URL: `https://api.collegefootballdata.com`. Spec URL: `https://api.collegefootballdata.com/api/5.22.0/cfbd-openapi.json`.
- **`cfbd_core` must never import `cfb_reports`, at module scope or inside a function.** The CLI lives in a third package, `cfb_cli`, which is the only layer permitted to import both.
- Tests assert through public APIs. Do not reach into private attributes (`_cache`, `_quota`, `_transport`); if a test needs visibility, the class gets a narrow public accessor.
- Errors crash loudly. No silent fallbacks, no default values substituted for failed fetches.
- Python 3.12+ (uses `StrEnum` and `type` statements).

## File Structure

| File | Responsibility |
|---|---|
| `pyproject.toml` | Package metadata, deps, pytest and ruff config |
| `src/cfbd_core/errors.py` | Exception hierarchy |
| `src/cfbd_core/config.py` | Credential resolution: `op://` → `.env` → env var |
| `src/cfbd_core/cache.py` | SQLite store, volatility tiers, expiry policy |
| `src/cfbd_core/quota.py` | `/info` parsing, threshold levels |
| `src/cfbd_core/features.py` | Hand-maintained feature → endpoint map |
| `src/cfbd_core/_catalog_data.py` | Generated endpoint catalog (committed) |
| `src/cfbd_core/catalog.py` | Catalog loader and parameter validation |
| `src/cfbd_core/client.py` | HTTP + orchestration of cache, quota, gating |
| `src/cfbd_core/resolve.py` | Team-name canonicalization, season defaulting |
| `src/cfb_cli/cli.py` | `cfbd` command — the only layer allowed to import both packages |
| `src/cfb_reports/recipes/base.py` | `Call`, `Bundle`, `Recipe`, cost estimation |
| `src/cfb_reports/recipes/team_season.py` | The first recipe |
| `src/cfb_reports/render/charts.py` | SVG chart components |
| `src/cfb_reports/render/page.py` | HTML shell and theme CSS |
| `scripts/generate_catalog.py` | Regenerates `_catalog_data.py` from the spec |
| `skills/cfb-report/SKILL.md` | The skill Claude reads |

---

### Task 1: Project bootstrap, errors, and credential resolution

**Files:**
- Create: `pyproject.toml`, `src/cfbd_core/__init__.py`, `src/cfbd_core/errors.py`, `src/cfbd_core/config.py`
- Create: `tests/__init__.py`, `tests/test_config.py`

**Interfaces:**
- Consumes: nothing
- Produces: `CFBDError` and subclasses; `resolve_api_key(*, env=None, dotenv_path=None) -> str`

- [ ] **Step 1: Create `pyproject.toml`**

```toml
[project]
name = "cfb-analyzer"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["httpx>=0.27"]

[project.optional-dependencies]
dev = ["pytest>=8.0", "ruff>=0.6"]

[project.scripts]
cfbd = "cfb_cli.cli:main"

[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
where = ["src"]

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-v"

[tool.ruff]
line-length = 100
target-version = "py312"

[tool.ruff.lint]
select = ["E", "F", "I", "UP", "B"]
```

- [ ] **Step 2: Create the package skeleton**

```bash
mkdir -p src/cfbd_core src/cfb_reports/recipes src/cfb_reports/render src/cfb_cli tests
touch src/cfbd_core/__init__.py src/cfb_reports/__init__.py \
      src/cfb_reports/recipes/__init__.py src/cfb_reports/render/__init__.py \
      src/cfb_cli/__init__.py tests/__init__.py
python3 -m venv .venv && .venv/bin/pip install -q -e ".[dev]"
```

- [ ] **Step 3: Write `src/cfbd_core/errors.py`**

```python
"""Exception hierarchy. Every failure mode is a distinct type so callers can
respond specifically. No error message ever contains the API key."""


class CFBDError(Exception):
    """Base for all errors raised by this package."""


class MissingCredentialError(CFBDError):
    """No API key could be resolved."""


class AuthenticationError(CFBDError):
    """The API rejected the key (HTTP 401). Not retryable."""


class RateLimitError(CFBDError):
    """HTTP 429 or a Cloudflare burst block. Retrying makes it worse."""


class QuotaExhaustedError(CFBDError):
    """Monthly call budget is spent or within the refusal threshold."""


class FeatureUnavailableError(CFBDError):
    """The endpoint requires a Patreon feature this key does not have."""


class UnknownEndpointError(CFBDError):
    """The endpoint is not in the generated catalog."""


class InvalidParameterError(CFBDError):
    """A parameter is not accepted by the endpoint, or a required one is absent."""


class UnknownTeamError(CFBDError):
    """A team name could not be resolved to a canonical school."""
```

- [ ] **Step 4: Write the failing test — `tests/test_config.py`**

```python
import pytest

from cfbd_core.config import resolve_api_key
from cfbd_core.errors import MissingCredentialError


def test_reads_key_from_environment():
    assert resolve_api_key(env={"CFBD_API_KEY": "abc123"}) == "abc123"


def test_reads_key_from_dotenv_when_env_absent(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text("CFBD_API_KEY=from-dotenv\n")
    assert resolve_api_key(env={}, dotenv_path=dotenv) == "from-dotenv"


def test_environment_wins_over_dotenv(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text("CFBD_API_KEY=from-dotenv\n")
    assert resolve_api_key(env={"CFBD_API_KEY": "from-env"}, dotenv_path=dotenv) == "from-env"


def test_dotenv_ignores_comments_and_blanks(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text("# a comment\n\nCFBD_API_KEY=quoted\n")
    assert resolve_api_key(env={}, dotenv_path=dotenv) == "quoted"


def test_dotenv_strips_surrounding_quotes(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text('CFBD_API_KEY="with-quotes"\n')
    assert resolve_api_key(env={}, dotenv_path=dotenv) == "with-quotes"


def test_missing_key_raises():
    with pytest.raises(MissingCredentialError) as exc:
        resolve_api_key(env={}, dotenv_path=None)
    assert "collegefootballdata.com/key" in str(exc.value)


def test_op_reference_is_resolved_via_cli(monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)

        class Result:
            returncode = 0
            stdout = "secret-from-1password\n"
            stderr = ""

        return Result()

    monkeypatch.setattr("cfbd_core.config.subprocess.run", fake_run)
    key = resolve_api_key(env={"CFBD_API_KEY": "op://Private/CFBD/credential"})
    assert key == "secret-from-1password"
    assert calls == [["op", "read", "op://Private/CFBD/credential"]]


def test_op_failure_raises_without_leaking_reference_contents(monkeypatch):
    def fake_run(cmd, **kwargs):
        class Result:
            returncode = 1
            stdout = ""
            stderr = "item not found"

        return Result()

    monkeypatch.setattr("cfbd_core.config.subprocess.run", fake_run)
    with pytest.raises(MissingCredentialError) as exc:
        resolve_api_key(env={"CFBD_API_KEY": "op://Private/CFBD/credential"})
    assert "item not found" in str(exc.value)
```

- [ ] **Step 5: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_config.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'cfbd_core.config'`

- [ ] **Step 6: Write `src/cfbd_core/config.py`**

```python
"""Credential resolution.

Order: environment variable, then a gitignored .env at the repository root.
Either source may hold an `op://` secret reference rather than a literal key,
which is resolved through the 1Password CLI at call time. This keeps the
switch between storage mechanisms a configuration change, not a code change.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from cfbd_core.errors import MissingCredentialError

_KEY = "CFBD_API_KEY"
_SIGNUP = "https://collegefootballdata.com/key"


def _default_dotenv_path() -> Path:
    return Path(__file__).resolve().parents[2] / ".env"


def _read_dotenv(path: Path | None) -> dict[str, str]:
    if path is None or not path.is_file():
        return {}
    values: dict[str, str] = {}
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        values[name.strip()] = value.strip().strip('"').strip("'")
    return values


def _resolve_op_reference(reference: str) -> str:
    try:
        result = subprocess.run(
            ["op", "read", reference],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except FileNotFoundError as exc:
        raise MissingCredentialError(
            f"{_KEY} is a 1Password reference but the `op` CLI is not installed. "
            "Install it with `brew install 1password-cli`."
        ) from exc
    if result.returncode != 0:
        raise MissingCredentialError(
            f"1Password could not resolve the {_KEY} reference: {result.stderr.strip()}"
        )
    return result.stdout.strip()


def resolve_api_key(*, env: dict[str, str] | None = None, dotenv_path: Path | None = ...) -> str:
    """Return the CFBD API key. Never logs or echoes the value."""
    environ = os.environ if env is None else env
    path = _default_dotenv_path() if dotenv_path is ... else dotenv_path

    value = environ.get(_KEY) or _read_dotenv(path).get(_KEY)
    if not value:
        raise MissingCredentialError(
            f"{_KEY} is not set. Copy .env.example to .env and add your key, "
            f"or export it. Get a free key at {_SIGNUP}"
        )
    if value.startswith("op://"):
        value = _resolve_op_reference(value)
    if not value:
        raise MissingCredentialError(f"{_KEY} resolved to an empty value.")
    return value
```

- [ ] **Step 7: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_config.py -v`
Expected: PASS — 8 passed

- [ ] **Step 8: Commit**

```bash
git add pyproject.toml src/ tests/
git commit -m "feat: project bootstrap, error hierarchy, credential resolution"
```

---

### Task 2: SQLite cache with volatility tiers

**Files:**
- Create: `src/cfbd_core/cache.py`, `tests/test_cache.py`

**Interfaces:**
- Consumes: nothing
- Produces: `Tier` (StrEnum: `IMMUTABLE`, `REFERENCE`, `WEEKLY`, `LIVE`); `tier_for(endpoint, params, *, current_season) -> Tier`; `expires_at(tier, now) -> datetime | None`; `Cache(path)` with `.get(endpoint, params, *, now) -> Any | None`, `.put(endpoint, params, payload, *, tier, now) -> None`, `.close()`

- [ ] **Step 1: Write the failing test — `tests/test_cache.py`**

```python
from datetime import UTC, datetime, timedelta

from cfbd_core.cache import Cache, Tier, expires_at, tier_for

NOW = datetime(2026, 8, 6, 12, 0, tzinfo=UTC)


def test_completed_season_is_immutable():
    assert tier_for("/games", {"year": 2019, "team": "Michigan"}, current_season=2025) is Tier.IMMUTABLE


def test_current_season_is_weekly():
    assert tier_for("/games", {"year": 2025, "team": "Michigan"}, current_season=2025) is Tier.WEEKLY


def test_reference_endpoints_are_reference_tier_regardless_of_year():
    assert tier_for("/teams", {"year": 2019}, current_season=2025) is Tier.REFERENCE
    assert tier_for("/venues", {}, current_season=2025) is Tier.REFERENCE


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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_cache.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'cfbd_core.cache'`

- [ ] **Step 3: Write `src/cfbd_core/cache.py`**

```python
"""Response cache.

Freshness is TTL-driven only. Conditional revalidation is deliberately absent:
a 304 is billed at full price, so `If-None-Match` costs the same as a real
fetch while returning less. ETags are therefore not stored.

The store doubles as a raw-data archive — cached responses can be re-analyzed
without spending calls.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

_ET = ZoneInfo("America/New_York")

#: Near-static reference data. Cheap to refresh, rarely changes.
REFERENCE_ENDPOINTS = frozenset(
    {"/teams", "/teams/fbs", "/venues", "/conferences", "/plays/types",
     "/plays/stats/types", "/stats/categories", "/draft/positions", "/draft/teams"}
)

#: Data that changes faster than a weekly cadence.
LIVE_ENDPOINTS = frozenset({"/lines", "/scoreboard", "/live/plays"})

_SCHEMA = """
CREATE TABLE IF NOT EXISTS responses (
    key        TEXT PRIMARY KEY,
    endpoint   TEXT NOT NULL,
    params     TEXT NOT NULL,
    payload    TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    expires_at TEXT
);
CREATE INDEX IF NOT EXISTS responses_endpoint ON responses (endpoint);
"""


class Tier(StrEnum):
    IMMUTABLE = "immutable"
    REFERENCE = "reference"
    WEEKLY = "weekly"
    LIVE = "live"


def tier_for(endpoint: str, params: dict[str, Any], *, current_season: int) -> Tier:
    """Classify a request by how fast its data goes stale."""
    if endpoint in LIVE_ENDPOINTS:
        return Tier.LIVE
    if endpoint in REFERENCE_ENDPOINTS:
        return Tier.REFERENCE
    year = params.get("year")
    if isinstance(year, int) and year < current_season:
        return Tier.IMMUTABLE
    return Tier.WEEKLY


def _next_tuesday_0600_et(now: datetime) -> datetime:
    local = now.astimezone(_ET)
    target = local.replace(hour=6, minute=0, second=0, microsecond=0)
    days_ahead = (1 - local.weekday()) % 7  # Monday is 0, Tuesday is 1
    if days_ahead == 0 and local >= target:
        days_ahead = 7
    return (target + timedelta(days=days_ahead)).astimezone(UTC)


def expires_at(tier: Tier, now: datetime) -> datetime | None:
    """Return the expiry instant, or None when the entry never expires."""
    match tier:
        case Tier.IMMUTABLE:
            return None
        case Tier.REFERENCE:
            return now + timedelta(days=30)
        case Tier.WEEKLY:
            return _next_tuesday_0600_et(now)
        case Tier.LIVE:
            return now  # already stale on write
    raise AssertionError(f"unhandled tier {tier!r}")


def _key(endpoint: str, params: dict[str, Any]) -> str:
    canonical = json.dumps({"e": endpoint, "p": params}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


class Cache:
    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self._path)
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def get(self, endpoint: str, params: dict[str, Any], *, now: datetime) -> Any | None:
        row = self._conn.execute(
            "SELECT payload, expires_at FROM responses WHERE key = ?",
            (_key(endpoint, params),),
        ).fetchone()
        if row is None:
            return None
        payload, expiry = row
        if expiry is not None and datetime.fromisoformat(expiry) <= now:
            return None
        return json.loads(payload)

    def put(
        self,
        endpoint: str,
        params: dict[str, Any],
        payload: Any,
        *,
        tier: Tier,
        now: datetime,
    ) -> None:
        expiry = expires_at(tier, now)
        self._conn.execute(
            "INSERT OR REPLACE INTO responses "
            "(key, endpoint, params, payload, fetched_at, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                _key(endpoint, params),
                endpoint,
                json.dumps(params, sort_keys=True),
                json.dumps(payload),
                now.isoformat(),
                None if expiry is None else expiry.isoformat(),
            ),
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_cache.py -v`
Expected: PASS — 20 passed

- [ ] **Step 5: Commit**

```bash
git add src/cfbd_core/cache.py tests/test_cache.py
git commit -m "feat: SQLite cache with volatility tiers"
```

---

### Task 3: Quota parsing and thresholds

**Files:**
- Create: `src/cfbd_core/quota.py`, `tests/test_quota.py`, `tests/fixtures/info.json`

**Interfaces:**
- Consumes: nothing
- Produces: `Quota` frozen dataclass with `.tier_name`, `.monthly_limit`, `.used`, `.remaining`, `.reset_at`, `.shared_pool`, `.features` (frozenset of *enabled* names); `Quota.from_info(payload) -> Quota`; `.fraction_used -> float`; `.level -> Level`; `Level` StrEnum (`OK`, `WARN`, `HIGH`, `CRITICAL`); `.describe() -> str`

- [ ] **Step 1: Create the fixture — `tests/fixtures/info.json`**

Recorded verbatim from a live free-tier key on 2026-08-06.

```json
{
  "patronLevel": 0,
  "tierName": "Free",
  "monthlyLimit": 1000,
  "remainingCalls": 999,
  "usedCalls": 1,
  "resetAt": "2026-09-01T00:00:00.000Z",
  "sharedPool": true,
  "products": ["cfb", "cbb"],
  "features": {
    "adjustedMetrics": false,
    "weather": false,
    "scoreboard": false,
    "livePlayByPlay": false,
    "graphQl": false
  }
}
```

- [ ] **Step 2: Write the failing test — `tests/test_quota.py`**

```python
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
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_quota.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'cfbd_core.quota'`

- [ ] **Step 4: Write `src/cfbd_core/quota.py`**

```python
"""Quota accounting.

`/info` is free — measured — so it is polled directly rather than approximated
with a local counter. `/info.usedCalls` is the only authoritative spend figure;
`/info/usage.totals.requests` counts unbilled introspection calls and must not
be used as a measure of consumption.

Tier limits are never hardcoded. `monthlyLimit` arrives from the API.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

WARN_AT = 0.75
HIGH_AT = 0.90
CRITICAL_AT = 0.95


class Level(StrEnum):
    OK = "ok"
    WARN = "warn"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass(frozen=True, slots=True)
class Quota:
    tier_name: str
    monthly_limit: int
    used: int
    remaining: int
    reset_at: datetime
    shared_pool: bool
    features: frozenset[str]

    @classmethod
    def from_info(cls, payload: dict[str, Any]) -> Quota:
        raw_features = payload.get("features") or {}
        return cls(
            tier_name=payload["tierName"],
            monthly_limit=payload["monthlyLimit"],
            used=payload["usedCalls"],
            remaining=payload["remainingCalls"],
            reset_at=datetime.fromisoformat(payload["resetAt"].replace("Z", "+00:00")),
            shared_pool=bool(payload.get("sharedPool", False)),
            features=frozenset(name for name, on in raw_features.items() if on),
        )

    @property
    def fraction_used(self) -> float:
        if self.monthly_limit <= 0:
            return 1.0
        return self.used / self.monthly_limit

    @property
    def level(self) -> Level:
        used = self.fraction_used
        if used >= CRITICAL_AT:
            return Level.CRITICAL
        if used >= HIGH_AT:
            return Level.HIGH
        if used >= WARN_AT:
            return Level.WARN
        return Level.OK

    @property
    def can_spend(self) -> bool:
        """False once spending requires explicit user confirmation."""
        return self.level is not Level.CRITICAL

    def describe(self) -> str:
        pool = " (shared with basketball)" if self.shared_pool else ""
        return (
            f"{self.tier_name} tier: {self.remaining} of {self.monthly_limit} calls "
            f"remaining{pool}, resets {self.reset_at.date().isoformat()}"
        )
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_quota.py -v`
Expected: PASS — 17 passed

- [ ] **Step 6: Commit**

```bash
git add src/cfbd_core/quota.py tests/test_quota.py tests/fixtures/info.json
git commit -m "feat: quota parsing with threshold levels"
```

---

### Task 4: Feature gating

**Files:**
- Create: `src/cfbd_core/features.py`, `tests/test_features.py`

**Interfaces:**
- Consumes: nothing
- Produces: `FEATURE_ENDPOINTS: dict[str, frozenset[str]]`; `feature_for(endpoint) -> str | None`; `gated_endpoints() -> frozenset[str]`

- [ ] **Step 1: Write the failing test — `tests/test_features.py`**

```python
from cfbd_core.features import FEATURE_ENDPOINTS, feature_for, gated_endpoints


def test_wepa_endpoints_require_adjusted_metrics():
    assert feature_for("/wepa/team/season") == "adjustedMetrics"
    assert feature_for("/wepa/players/passing") == "adjustedMetrics"
    assert feature_for("/wepa/players/rushing") == "adjustedMetrics"
    assert feature_for("/wepa/players/kicking") == "adjustedMetrics"


def test_single_endpoint_features():
    assert feature_for("/games/weather") == "weather"
    assert feature_for("/scoreboard") == "scoreboard"
    assert feature_for("/live/plays") == "livePlayByPlay"


def test_ungated_endpoints_return_none():
    for endpoint in ("/games", "/teams", "/roster", "/lines", "/teams/ats", "/ppa/teams"):
        assert feature_for(endpoint) is None


def test_exactly_seven_rest_endpoints_are_gated():
    assert len(gated_endpoints()) == 7


def test_graphql_is_not_a_rest_endpoint():
    # The /info features block lists graphQl, but it gates a separate API, not
    # a REST path. Including it here would make gated_endpoints() wrong.
    assert "graphQl" not in FEATURE_ENDPOINTS
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_features.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'cfbd_core.features'`

- [ ] **Step 3: Write `src/cfbd_core/features.py`**

```python
"""Feature gating.

The OpenAPI spec does not describe gating — of 71 endpoints only /games/weather
mentions "Requires Patreon" — so this map cannot be generated and is maintained
by hand. It is small enough that this is safe, and a test asserts every path
here exists in the generated catalog.

`graphQl` appears in /info.features but gates a separate API rather than a REST
path, so it is deliberately absent.
"""

from __future__ import annotations

FEATURE_ENDPOINTS: dict[str, frozenset[str]] = {
    "adjustedMetrics": frozenset(
        {
            "/wepa/team/season",
            "/wepa/players/passing",
            "/wepa/players/rushing",
            "/wepa/players/kicking",
        }
    ),
    "weather": frozenset({"/games/weather"}),
    "scoreboard": frozenset({"/scoreboard"}),
    "livePlayByPlay": frozenset({"/live/plays"}),
}

_ENDPOINT_TO_FEATURE: dict[str, str] = {
    endpoint: feature
    for feature, endpoints in FEATURE_ENDPOINTS.items()
    for endpoint in endpoints
}


def feature_for(endpoint: str) -> str | None:
    """Return the feature flag gating this endpoint, or None if ungated."""
    return _ENDPOINT_TO_FEATURE.get(endpoint)


def gated_endpoints() -> frozenset[str]:
    return frozenset(_ENDPOINT_TO_FEATURE)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_features.py -v`
Expected: PASS — 5 passed

- [ ] **Step 5: Commit**

```bash
git add src/cfbd_core/features.py tests/test_features.py
git commit -m "feat: feature gating map for Patreon-restricted endpoints"
```

---

### Task 5: Endpoint catalog generation and validation

**Files:**
- Create: `scripts/generate_catalog.py`, `src/cfbd_core/_catalog_data.py` (generated, committed), `src/cfbd_core/catalog.py`, `tests/test_catalog.py`

**Interfaces:**
- Consumes: `UnknownEndpointError`, `InvalidParameterError` from Task 1; `gated_endpoints()` from Task 4
- Produces: `Endpoint` frozen dataclass with `.path`, `.tag`, `.params` (`dict[str, bool]` name → required); `endpoints() -> dict[str, Endpoint]`; `get(path) -> Endpoint`; `validate_params(path, params) -> None`; `SPEC_VERSION: str`

- [ ] **Step 1: Write `scripts/generate_catalog.py`**

```python
#!/usr/bin/env python3
"""Regenerate src/cfbd_core/_catalog_data.py from the CFBD OpenAPI spec.

Seventy-one endpoints averaging eight parameters each is too much surface to
hand-maintain. Hand-transcribed parameter names fail silently — CFBD returns an
empty result set rather than an error for an unrecognized parameter.

Run after a CFBD spec version bump; review the resulting diff.

Usage: python3 scripts/generate_catalog.py [spec-url]
"""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

DEFAULT_SPEC = "https://api.collegefootballdata.com/api/5.22.0/cfbd-openapi.json"
OUTPUT = Path(__file__).resolve().parents[1] / "src" / "cfbd_core" / "_catalog_data.py"


def main() -> int:
    url = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SPEC
    with urllib.request.urlopen(url, timeout=60) as response:
        spec = json.load(response)

    version = spec["info"]["version"]
    entries: dict[str, dict] = {}
    for path, operations in sorted(spec["paths"].items()):
        operation = operations.get("get")
        if operation is None:
            continue
        entries[path] = {
            "tag": (operation.get("tags") or ["untagged"])[0],
            "params": {
                parameter["name"]: bool(parameter.get("required", False))
                for parameter in operation.get("parameters", [])
            },
        }

    body = [
        '"""Generated by scripts/generate_catalog.py. Do not edit by hand."""',
        "",
        "from __future__ import annotations",
        "",
        f'SPEC_VERSION = "{version}"',
        f'SPEC_URL = "{url}"',
        "",
        "ENDPOINTS: dict[str, dict] = {",
    ]
    for path, entry in entries.items():
        body.append(f"    {path!r}: {entry!r},")
    body.append("}")
    OUTPUT.write_text("\n".join(body) + "\n")
    print(f"wrote {OUTPUT} — {len(entries)} endpoints from spec {version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 2: Generate the catalog**

```bash
python3 scripts/generate_catalog.py
```
Expected output: `wrote .../_catalog_data.py — 71 endpoints from spec 5.22.0`

- [ ] **Step 3: Write the failing test — `tests/test_catalog.py`**

```python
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
```

- [ ] **Step 4: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_catalog.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'cfbd_core.catalog'`

- [ ] **Step 5: Write `src/cfbd_core/catalog.py`**

```python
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
```

- [ ] **Step 6: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_catalog.py -v`
Expected: PASS — 9 passed

- [ ] **Step 7: Commit**

```bash
git add scripts/generate_catalog.py src/cfbd_core/_catalog_data.py \
        src/cfbd_core/catalog.py tests/test_catalog.py
git commit -m "feat: generated endpoint catalog with parameter validation"
```

---

### Task 6: HTTP client integrating cache, quota, and gating

**Files:**
- Create: `src/cfbd_core/client.py`, `tests/test_client.py`

**Interfaces:**
- Consumes: everything from Tasks 1–5
- Produces: `Client(*, api_key=None, cache=None, transport=None, clock=None, base_url=BASE_URL, current_season=None)`; `.info() -> Quota`; `.usage(days=7) -> dict`; `.get(endpoint, params=None) -> Any`; `.is_cached(endpoint, params=None) -> bool`; `.estimate(calls) -> CostEstimate`; `CostEstimate` frozen dataclass with `.total`, `.cached`, `.to_fetch`, `.remaining`, `.describe()`; `BASE_URL: str`; `FREE_ENDPOINTS: frozenset[str]`

- [ ] **Step 1: Write the failing test — `tests/test_client.py`**

```python
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from cfbd_core.cache import Cache
from cfbd_core.client import Client
from cfbd_core.errors import (
    AuthenticationError,
    FeatureUnavailableError,
    InvalidParameterError,
    QuotaExhaustedError,
    RateLimitError,
)

NOW = datetime(2026, 8, 6, 12, 0, tzinfo=UTC)
INFO = json.loads((Path(__file__).parent / "fixtures" / "info.json").read_text())


def make_client(handler, tmp_path, **kwargs):
    return Client(
        api_key="test-key",
        cache=Cache(tmp_path / "c.sqlite"),
        transport=httpx.MockTransport(handler),
        clock=lambda: NOW,
        **kwargs,
    )


def route(**responses):
    """Build a handler mapping path -> (status, payload), recording call counts."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        status, payload = responses.get(request.url.path, (404, {"message": "not found"}))
        return httpx.Response(status, json=payload)

    handler.seen = seen
    return handler


def test_info_parses_quota(tmp_path):
    client = make_client(route(**{"/info": (200, INFO)}), tmp_path)
    quota = client.info()
    assert quota.remaining == 999
    assert quota.tier_name == "Free"


def test_sends_bearer_authorization(tmp_path):
    captured = {}

    def handler(request):
        captured["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json=INFO)

    make_client(handler, tmp_path).info()
    assert captured["auth"] == "Bearer test-key"


def test_never_sends_if_none_match(tmp_path):
    # A 304 is billed at full price, so conditional requests are strictly worse
    # than unconditional ones. This must never regress.
    captured = {}

    def handler(request):
        captured["headers"] = dict(request.headers)
        path = request.url.path
        return httpx.Response(200, json=INFO if path == "/info" else [{"id": 1}])

    client = make_client(handler, tmp_path)
    client.get("/games", {"year": 2019})
    assert "if-none-match" not in {k.lower() for k in captured["headers"]}


def test_get_returns_payload(tmp_path):
    handler = route(**{"/info": (200, INFO), "/games": (200, [{"id": 7}])})
    assert make_client(handler, tmp_path).get("/games", {"year": 2019}) == [{"id": 7}]


def test_second_get_is_served_from_cache(tmp_path):
    handler = route(**{"/info": (200, INFO), "/games": (200, [{"id": 7}])})
    client = make_client(handler, tmp_path)
    client.get("/games", {"year": 2019})
    client.get("/games", {"year": 2019})
    assert handler.seen.count("/games") == 1


def test_is_cached_reports_false_before_and_true_after_a_fetch(tmp_path):
    handler = route(**{"/info": (200, INFO), "/rankings": (200, [{"poll": "AP"}])})
    client = make_client(handler, tmp_path, current_season=2025)
    assert client.is_cached("/rankings", {"year": 2025}) is False
    client.get("/rankings", {"year": 2025})
    assert client.is_cached("/rankings", {"year": 2025}) is True


def test_live_tier_response_is_never_cached(tmp_path):
    handler = route(**{"/info": (200, INFO), "/lines": (200, [{"id": 1}])})
    client = make_client(handler, tmp_path, current_season=2025)
    client.get("/lines", {"year": 2025})
    assert client.is_cached("/lines", {"year": 2025}) is False


def test_info_is_never_cached(tmp_path):
    handler = route(**{"/info": (200, INFO)})
    client = make_client(handler, tmp_path)
    client.info()
    client.info()
    assert handler.seen.count("/info") == 2


def test_unknown_parameter_raises_before_any_request(tmp_path):
    handler = route(**{"/info": (200, INFO)})
    client = make_client(handler, tmp_path)
    with pytest.raises(InvalidParameterError):
        client.get("/games", {"yr": 2019})
    assert "/games" not in handler.seen


def test_gated_endpoint_raises_before_spending_a_call(tmp_path):
    handler = route(**{"/info": (200, INFO), "/wepa/team/season": (200, [])})
    client = make_client(handler, tmp_path)
    with pytest.raises(FeatureUnavailableError) as exc:
        client.get("/wepa/team/season", {"year": 2024})
    assert "adjustedMetrics" in str(exc.value)
    assert "/wepa/team/season" not in handler.seen


def test_gated_endpoint_allowed_when_feature_present(tmp_path):
    paid = dict(INFO, features=dict(INFO["features"], adjustedMetrics=True))
    handler = route(**{"/info": (200, paid), "/wepa/team/season": (200, [{"team": "Michigan"}])})
    client = make_client(handler, tmp_path)
    assert client.get("/wepa/team/season", {"year": 2024}) == [{"team": "Michigan"}]


def test_quota_at_critical_refuses_to_spend(tmp_path):
    spent = dict(INFO, usedCalls=990, remainingCalls=10)
    handler = route(**{"/info": (200, spent), "/games": (200, [])})
    client = make_client(handler, tmp_path)
    with pytest.raises(QuotaExhaustedError) as exc:
        client.get("/games", {"year": 2019})
    assert "10" in str(exc.value)
    assert "/games" not in handler.seen


def test_cached_read_succeeds_even_at_critical_quota(tmp_path):
    # Two clients sharing one cache: the first warms it, the second is starved.
    # A spent budget must not lock you out of data already paid for.
    cache = Cache(tmp_path / "shared.sqlite")
    warm = Client(
        api_key="test-key",
        cache=cache,
        transport=httpx.MockTransport(
            route(**{"/info": (200, INFO), "/games": (200, [{"id": 1}])})
        ),
        clock=lambda: NOW,
    )
    warm.get("/games", {"year": 2019})

    spent = dict(INFO, usedCalls=990, remainingCalls=10)
    starved = Client(
        api_key="test-key",
        cache=cache,
        transport=httpx.MockTransport(route(**{"/info": (200, spent)})),
        clock=lambda: NOW,
    )
    assert starved.get("/games", {"year": 2019}) == [{"id": 1}]


def test_401_raises_authentication_error(tmp_path):
    handler = route(**{"/info": (401, {"message": "Unauthorized"})})
    with pytest.raises(AuthenticationError):
        make_client(handler, tmp_path).info()


def test_429_raises_rate_limit_error(tmp_path):
    handler = route(**{"/info": (200, INFO), "/games": (429, {"message": "slow down"})})
    with pytest.raises(RateLimitError) as exc:
        make_client(handler, tmp_path).get("/games", {"year": 2019})
    assert "Cloudflare" in str(exc.value)


def test_errors_never_contain_the_api_key(tmp_path):
    handler = route(**{"/info": (401, {"message": "Unauthorized"})})
    with pytest.raises(AuthenticationError) as exc:
        make_client(handler, tmp_path).info()
    assert "test-key" not in str(exc.value)


def test_estimate_counts_cached_versus_new(tmp_path):
    handler = route(**{"/info": (200, INFO), "/games": (200, [{"id": 1}])})
    client = make_client(handler, tmp_path)
    client.get("/games", {"year": 2019})
    estimate = client.estimate(
        [("/games", {"year": 2019}), ("/records", {"year": 2019}), ("/roster", {"year": 2019})]
    )
    assert estimate.total == 3
    assert estimate.cached == 1
    assert estimate.to_fetch == 2
    assert "2 new" in estimate.describe()
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_client.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'cfbd_core.client'`

- [ ] **Step 3: Write `src/cfbd_core/client.py`**

```python
"""HTTP client.

Orchestrates, in this order for every request: parameter validation, feature
gating, cache lookup, quota check, network fetch. Validation and gating come
first because they cost nothing and prevent a wasted call. The cache is
consulted before quota so a cached read still works when the budget is spent.

Never sends If-None-Match. A 304 is billed at full price.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from cfbd_core import catalog
from cfbd_core.cache import Cache, Tier, tier_for
from cfbd_core.config import resolve_api_key
from cfbd_core.errors import (
    AuthenticationError,
    CFBDError,
    FeatureUnavailableError,
    QuotaExhaustedError,
    RateLimitError,
)
from cfbd_core.features import feature_for
from cfbd_core.quota import Quota

BASE_URL = "https://api.collegefootballdata.com"

#: Free to call and never cached — measured, not assumed.
FREE_ENDPOINTS = frozenset({"/info", "/info/usage"})


@dataclass(frozen=True, slots=True)
class CostEstimate:
    total: int
    cached: int
    to_fetch: int
    remaining: int

    def describe(self) -> str:
        return (
            f"{self.total} calls, {self.cached} cached, {self.to_fetch} new "
            f"· {self.remaining} remaining"
        )


class Client:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        cache: Cache | None = None,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], datetime] | None = None,
        base_url: str = BASE_URL,
        current_season: int | None = None,
    ) -> None:
        self._api_key = api_key or resolve_api_key()
        self._cache = cache if cache is not None else Cache("data/cfbd.sqlite")
        self._transport = transport
        self._clock = clock or (lambda: datetime.now(UTC))
        self._base_url = base_url
        self._current_season = current_season
        self._quota: Quota | None = None

    # -- plumbing ---------------------------------------------------------

    def _request(self, endpoint: str, params: dict[str, Any] | None = None) -> Any:
        with httpx.Client(transport=self._transport, timeout=30.0) as http:
            response = http.get(
                f"{self._base_url}{endpoint}",
                params=params or {},
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Accept": "application/json",
                },
            )
        if response.status_code == 401:
            raise AuthenticationError(
                "CFBD rejected the API key. Check it at https://collegefootballdata.com/key"
            )
        if response.status_code == 429:
            raise RateLimitError(
                "Rate limited. Cloudflare blocks bursts for roughly 10 minutes; "
                "retrying immediately extends the block."
            )
        if response.status_code >= 400:
            raise CFBDError(f"{endpoint} returned HTTP {response.status_code}.")
        return response.json()

    def _current_quota(self) -> Quota:
        if self._quota is None:
            self._quota = Quota.from_info(self._request("/info"))
        return self._quota

    def _season(self) -> int:
        if self._current_season is None:
            self._current_season = self._clock().year
        return self._current_season

    # -- public API -------------------------------------------------------

    def info(self) -> Quota:
        """Fetch quota state. Free and never cached, so always current."""
        self._quota = Quota.from_info(self._request("/info"))
        return self._quota

    def usage(self, days: int = 7) -> dict[str, Any]:
        """Trailing usage breakdown. Free.

        Note: totals here include unbilled introspection calls and are not a
        measure of spend. Use info().used for that.
        """
        return self._request("/info/usage", {"days": days})

    def is_cached(self, endpoint: str, params: dict[str, Any] | None = None) -> bool:
        """True when this exact request would be served without spending a call."""
        return self._cache.get(endpoint, dict(params or {}), now=self._clock()) is not None

    def get(self, endpoint: str, params: dict[str, Any] | None = None) -> Any:
        params = dict(params or {})

        if endpoint in FREE_ENDPOINTS:
            return self._request(endpoint, params)

        catalog.validate_params(endpoint, params)

        required_feature = feature_for(endpoint)
        if required_feature is not None:
            quota = self._current_quota()
            if required_feature not in quota.features:
                raise FeatureUnavailableError(
                    f"{endpoint} requires the '{required_feature}' feature, which the "
                    f"{quota.tier_name} tier does not include. "
                    "See https://collegefootballdata.com/api-tiers"
                )

        now = self._clock()
        tier = tier_for(endpoint, params, current_season=self._season())

        cached = self._cache.get(endpoint, params, now=now)
        if cached is not None:
            return cached

        quota = self._current_quota()
        if not quota.can_spend:
            raise QuotaExhaustedError(
                f"Refusing to spend: only {quota.remaining} of {quota.monthly_limit} "
                f"calls remain, resetting {quota.reset_at.date().isoformat()}. "
                "Re-run with an explicit override to proceed."
            )

        payload = self._request(endpoint, params)
        if tier is not Tier.LIVE:
            self._cache.put(endpoint, params, payload, tier=tier, now=now)
        self._quota = None  # a call was spent; re-read on next check
        return payload

    def estimate(self, calls: Sequence[tuple[str, dict[str, Any]]]) -> CostEstimate:
        """Predict the cost of a set of calls without making any of them."""
        cached = sum(1 for endpoint, params in calls if self.is_cached(endpoint, params))
        return CostEstimate(
            total=len(calls),
            cached=cached,
            to_fetch=len(calls) - cached,
            remaining=self._current_quota().remaining,
        )
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_client.py -v`
Expected: PASS — 16 passed

- [ ] **Step 5: Commit**

```bash
git add src/cfbd_core/client.py tests/test_client.py
git commit -m "feat: HTTP client integrating cache, quota, and feature gating"
```

---

### Task 7: Team-name and season resolution

**Files:**
- Create: `src/cfbd_core/resolve.py`, `tests/test_resolve.py`

**Interfaces:**
- Consumes: `Client` from Task 6, `UnknownTeamError` from Task 1
- Produces: `TeamResolver(teams)` with `.canonical(name) -> str`, `.record(name) -> dict`; `TeamResolver.from_client(client) -> TeamResolver`; `current_season(client, *, now) -> int`

- [ ] **Step 1: Write the failing test — `tests/test_resolve.py`**

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_resolve.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'cfbd_core.resolve'`

- [ ] **Step 3: Write `src/cfbd_core/resolve.py`**

```python
"""Name and season resolution.

CFBD matches team names literally. An unrecognized name returns an empty array
rather than an error, so "Michgan" produces an empty report that looks like a
data gap. Resolving names locally turns that into a clear failure.

The default season is the most recent season with data, not the calendar year.
In August the current year exists on the calendar but has not kicked off, and
defaulting to it would return empty results everywhere.
"""

from __future__ import annotations

import difflib
from datetime import datetime
from typing import Any, Protocol

from cfbd_core.errors import UnknownTeamError


class _Fetcher(Protocol):
    def get(self, endpoint: str, params: dict[str, Any] | None = None) -> Any: ...


class TeamResolver:
    def __init__(self, teams: list[dict[str, Any]]) -> None:
        self._teams = teams
        self._by_alias: dict[str, dict[str, Any]] = {}
        # Aliases first, school names second, so a real school always wins a
        # collision with another team's mascot or alternate name.
        for team in teams:
            for alias in (team.get("mascot"), team.get("abbreviation"), *(team.get("alternateNames") or [])):
                if alias:
                    self._by_alias.setdefault(alias.strip().lower(), team)
        for team in teams:
            self._by_alias[team["school"].strip().lower()] = team

    @classmethod
    def from_client(cls, client: _Fetcher) -> TeamResolver:
        return cls(client.get("/teams"))

    def record(self, name: str) -> dict[str, Any]:
        team = self._by_alias.get(name.strip().lower())
        if team is None:
            suggestions = difflib.get_close_matches(
                name.strip().lower(), self._by_alias, n=3, cutoff=0.6
            )
            hint = f" Did you mean: {', '.join(sorted(suggestions))}?" if suggestions else ""
            raise UnknownTeamError(f"No CFBD team matches {name!r}.{hint}")
        return team

    def canonical(self, name: str) -> str:
        return self.record(name)["school"]


def current_season(client: _Fetcher, *, now: datetime) -> int:
    """Return the most recent season that has actually begun."""
    year = now.year
    weeks = client.get("/calendar", {"year": year}) or []
    for week in weeks:
        start = week.get("startDate")
        if start and datetime.fromisoformat(start.replace("Z", "+00:00")) <= now:
            return year
    return year - 1
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_resolve.py -v`
Expected: PASS — 13 passed

- [ ] **Step 5: Commit**

```bash
git add src/cfbd_core/resolve.py tests/test_resolve.py
git commit -m "feat: team-name canonicalization and season defaulting"
```

---

### Task 8: CLI — info, usage, and get

**Layering note:** the CLI lives in its own top-level package, `cfb_cli`, not
inside `cfbd_core`. It is the only layer permitted to import both packages,
which is what keeps `cfbd_core` free of any dependency on `cfb_reports` when
Task 12 adds the `report` subcommand.

**Files:**
- Create: `src/cfb_cli/cli.py`, `tests/test_cli.py`

**Interfaces:**
- Consumes: `Client`, `Quota` from Tasks 3 and 6
- Produces: `main(argv=None) -> int`; `build_parser() -> argparse.ArgumentParser`

- [ ] **Step 1: Write the failing test — `tests/test_cli.py`**

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_cli.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'cfb_cli.cli'`

- [ ] **Step 3: Write `src/cfb_cli/cli.py`**

```python
"""Command-line interface.

This package sits above both cfbd_core and cfb_reports and is the only place
allowed to import them together. Keeping it out of cfbd_core is what lets the
core stay reusable by a future MCP server without dragging in report rendering.

`client_factory` is injectable so tests can supply a mock transport without
touching the network or a real key.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from typing import Any

from cfbd_core.client import Client
from cfbd_core.errors import CFBDError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cfbd", description="CollegeFootballData API client")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("info", help="Show tier, quota, and available features")

    usage = sub.add_parser("usage", help="Show trailing per-endpoint usage")
    usage.add_argument("--days", type=int, default=7, help="Trailing days (max 31)")

    get = sub.add_parser("get", help="Fetch an endpoint")
    get.add_argument("endpoint", help="Endpoint path, e.g. /games")
    get.add_argument("params", nargs="*", help="key=value pairs")

    return parser


def _parse_params(pairs: list[str]) -> dict[str, Any]:
    params: dict[str, Any] = {}
    for pair in pairs:
        if "=" not in pair:
            raise CFBDError(f"Parameter {pair!r} must be in key=value form.")
        key, _, value = pair.partition("=")
        params[key] = int(value) if value.lstrip("-").isdigit() else value
    return params


def _cmd_info(client: Client) -> int:
    quota = client.info()
    print(quota.describe())
    enabled = ", ".join(sorted(quota.features)) if quota.features else "none"
    print(f"features enabled: {enabled}")
    return 0


def _cmd_usage(client: Client, days: int) -> int:
    payload = client.usage(days)
    totals = payload.get("totals", {})
    print(f"requests logged over {days}d: {totals.get('requests', 0)}")
    print(f"  cfb: {totals.get('cfbRequests', 0)}   cbb: {totals.get('cbbRequests', 0)}")
    print("note: these totals include /info calls, which are NOT billed —")
    print("      use `cfbd info` for authoritative spend.")
    for entry in payload.get("topEndpoints", []):
        print(f"  {entry['requests']:>5}  {entry['endpoint']}")
    return 0


def _cmd_get(client: Client, endpoint: str, pairs: list[str]) -> int:
    print(json.dumps(client.get(endpoint, _parse_params(pairs)), indent=2))
    return 0


def main(
    argv: list[str] | None = None,
    *,
    client_factory: Callable[[], Client] = Client,
) -> int:
    args = build_parser().parse_args(argv)
    try:
        client = client_factory()
        match args.command:
            case "info":
                return _cmd_info(client)
            case "usage":
                return _cmd_usage(client, args.days)
            case "get":
                return _cmd_get(client, args.endpoint, args.params)
    except CFBDError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_cli.py -v`
Expected: PASS — 8 passed

- [ ] **Step 5: Verify against the live API**

Run: `.venv/bin/cfbd info`
Expected: prints the real tier and remaining calls. This is free — it costs no quota.

- [ ] **Step 6: Commit**

```bash
git add src/cfb_cli/ tests/test_cli.py
git commit -m "feat: cfbd CLI with info, usage, and get"
```

---

### Task 9: Recipe protocol and cost estimation

**Files:**
- Create: `src/cfb_reports/recipes/base.py`, `tests/test_recipe_base.py`

**Interfaces:**
- Consumes: `Client`, `CostEstimate` from Task 6
- Produces: `Call` frozen dataclass (`.name`, `.endpoint`, `.params`); `Bundle` dataclass (`.recipe`, `.params`, `.sections`, `.charts`, `.notes`); `Recipe` Protocol with `.name`, `.requires`, `.enriches`, `.declare(params, *, features) -> list[Call]`, `.build(responses, *, omitted) -> Bundle`; `run(recipe, client, params, *, dry_run=False) -> Bundle | CostEstimate`

- [ ] **Step 1: Write the failing test — `tests/test_recipe_base.py`**

```python
import pytest

from cfb_reports.recipes.base import Bundle, Call, run
from cfbd_core.errors import FeatureUnavailableError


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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_recipe_base.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'cfb_reports.recipes.base'`

- [ ] **Step 3: Write `src/cfb_reports/recipes/base.py`**

```python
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
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_recipe_base.py -v`
Expected: PASS — 7 passed

- [ ] **Step 5: Commit**

```bash
git add src/cfb_reports/recipes/base.py tests/test_recipe_base.py
git commit -m "feat: recipe protocol with dry-run cost estimation"
```

---

### Task 10: The team-season recipe

**Files:**
- Create: `src/cfb_reports/recipes/team_season.py`, `tests/test_team_season.py`, `tests/fixtures/team_season/*.json`

**Interfaces:**
- Consumes: `Call`, `Bundle` from Task 9
- Produces: `TeamSeason` class implementing `Recipe`; `OL_POSITIONS: frozenset[str]`; `summarize_weights(roster, positions) -> dict`

**Note:** CFBD misspells `totalOpportunies` (missing a `t`) in `/stats/season/advanced`. Match their spelling.

- [ ] **Step 1: Create fixtures**

Capture real responses once, then reuse them offline forever:

```bash
mkdir -p tests/fixtures/team_season
for pair in "games:/games" "records:/records" "advanced:/stats/season/advanced" \
            "ppa:/ppa/teams" "sp:/ratings/sp" "srs:/ratings/srs" "elo:/ratings/elo" \
            "roster:/roster"; do
  name="${pair%%:*}"; path="${pair##*:}"
  .venv/bin/cfbd get "$path" year=2024 team=Michigan > "tests/fixtures/team_season/${name}.json"
done
ls -la tests/fixtures/team_season/
```
Expected: 8 non-empty JSON files. Cost: 8 calls, cached permanently thereafter (2024 is a completed season).

- [ ] **Step 2: Write the failing test — `tests/test_team_season.py`**

```python
import json
from pathlib import Path

from cfb_reports.recipes.team_season import OL_POSITIONS, TeamSeason, summarize_weights

FIXTURES = Path(__file__).parent / "fixtures" / "team_season"


def load(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def responses():
    return {n: load(n) for n in
            ("games", "records", "advanced", "ppa", "sp", "srs", "elo", "roster")}


def test_declares_eight_calls_on_free_tier():
    calls = TeamSeason().declare({"team": "Michigan", "year": 2024}, features=frozenset())
    assert len(calls) == 8
    assert {c.endpoint for c in calls} == {
        "/games", "/records", "/stats/season/advanced", "/ppa/teams",
        "/ratings/sp", "/ratings/srs", "/ratings/elo", "/roster",
    }


def test_declares_wepa_when_adjusted_metrics_available():
    calls = TeamSeason().declare(
        {"team": "Michigan", "year": 2024}, features=frozenset({"adjustedMetrics"})
    )
    assert len(calls) == 9
    assert any(c.endpoint == "/wepa/team/season" for c in calls)


def test_every_call_carries_team_and_year():
    for call in TeamSeason().declare({"team": "Michigan", "year": 2024}, features=frozenset()):
        assert call.params["year"] == 2024
        assert call.params["team"] == "Michigan"


def test_build_is_pure_and_needs_no_network():
    bundle = TeamSeason().build(responses(), omitted=set())
    assert bundle.recipe == "team-season"
    assert bundle.sections["record"]["wins"] > 0
    assert bundle.sections["roster"]["count"] > 100


def test_build_discloses_omitted_enrichment():
    bundle = TeamSeason().build(responses(), omitted={"adjustedMetrics"})
    assert any("adjustedMetrics" in note for note in bundle.notes)
    assert any("PPA" in note for note in bundle.notes)


def test_no_disclosure_when_nothing_omitted():
    bundle = TeamSeason().build(responses(), omitted=set())
    assert not any("adjustedMetrics" in note for note in bundle.notes)


# -- the null-handling requirement, which is where silent wrongness lives ----

def test_weight_summary_reports_its_denominator():
    roster = [
        {"position": "OT", "weight": 300},
        {"position": "OG", "weight": 310},
        {"position": "C", "weight": None},
        {"position": "QB", "weight": 210},
    ]
    result = summarize_weights(roster, OL_POSITIONS)
    assert result["count"] == 3          # three linemen
    assert result["weighed"] == 2        # only two have a weight
    assert result["missing_weight"] == 1
    assert result["total_weight"] == 610
    assert result["mean_weight"] == 305.0


def test_weight_summary_excludes_non_linemen():
    roster = [{"position": "QB", "weight": 210}, {"position": "OT", "weight": 300}]
    assert summarize_weights(roster, OL_POSITIONS)["total_weight"] == 300


def test_weight_summary_handles_all_weights_missing():
    roster = [{"position": "OT", "weight": None}]
    result = summarize_weights(roster, OL_POSITIONS)
    assert result["total_weight"] == 0
    assert result["mean_weight"] is None
    assert result["missing_weight"] == 1


def test_weight_summary_tolerates_absent_position_key():
    # Sparse roster rows carry only id and recruitIds.
    roster = [{"id": "1"}, {"position": "OT", "weight": 300}]
    assert summarize_weights(roster, OL_POSITIONS)["count"] == 1


def test_bundle_notes_flag_missing_offensive_line_weights():
    payloads = responses()
    payloads["roster"] = [
        {"position": "OT", "weight": 300},
        {"position": "OG", "weight": None},
    ]
    bundle = TeamSeason().build(payloads, omitted=set())
    assert any("missing a weight" in note for note in bundle.notes)


def test_bundle_omits_the_note_when_all_linemen_are_weighed():
    payloads = responses()
    payloads["roster"] = [{"position": "OT", "weight": 300}]
    bundle = TeamSeason().build(payloads, omitted=set())
    assert not any("missing a weight" in note for note in bundle.notes)


def test_hometown_geography_counts_only_geocoded_players():
    payloads = responses()
    payloads["roster"] = [
        {"homeState": "MI", "homeLatitude": 42.3, "homeLongitude": -83.0},
        {"homeState": "OH", "homeLatitude": None, "homeLongitude": None},
    ]
    geo = TeamSeason().build(payloads, omitted=set()).sections["roster"]["geography"]
    assert geo["geocoded"] == 1
    assert geo["top_states"][0] == ("MI", 1)
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_team_season.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'cfb_reports.recipes.team_season'`

- [ ] **Step 4: Write `src/cfb_reports/recipes/team_season.py`**

```python
"""Season review for one team.

Roster is included deliberately. It costs one call, caches permanently for a
completed season, and lands in the bundle — so roster-driven analysis costs
nothing once fetched.

Null handling is load-bearing rather than defensive. A small number of roster
rows carry only `id` and `recruitIds`. Summing weights across them without
tracking the denominator produces a number that is wrong by a lineman and looks
entirely plausible.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence, Set
from typing import Any

from cfb_reports.recipes.base import Bundle, Call

OL_POSITIONS = frozenset({"OL", "OT", "OG", "C", "G", "T"})

_CALLS = (
    ("games", "/games"),
    ("records", "/records"),
    ("advanced", "/stats/season/advanced"),
    ("ppa", "/ppa/teams"),
    ("sp", "/ratings/sp"),
    ("srs", "/ratings/srs"),
    ("elo", "/ratings/elo"),
    ("roster", "/roster"),
)


def summarize_weights(roster: Sequence[Mapping[str, Any]], positions: Set[str]) -> dict[str, Any]:
    """Summarize weights for a position group, always reporting the denominator.

    `count` is how many players are in the group; `weighed` is how many of them
    actually have a weight. Reporting a total without the denominator is how a
    roster with one null weight yields a confidently wrong answer.
    """
    group = [p for p in roster if (p.get("position") or "") in positions]
    weighed = [p for p in group if p.get("weight")]
    total = sum(int(p["weight"]) for p in weighed)
    return {
        "count": len(group),
        "weighed": len(weighed),
        "missing_weight": len(group) - len(weighed),
        "total_weight": total,
        "mean_weight": round(total / len(weighed), 1) if weighed else None,
    }


def _first(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """CFBD returns single-team queries as one-element arrays."""
    return dict(rows[0]) if rows else {}


def _record(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    row = _first(rows)
    total = row.get("total") or {}
    return {
        "wins": total.get("wins", 0),
        "losses": total.get("losses", 0),
        "ties": total.get("ties", 0),
        "games": total.get("games", 0),
        "expected_wins": row.get("expectedWins"),
        "conference": row.get("conference"),
    }


def _geography(roster: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    geocoded = [
        p for p in roster if p.get("homeLatitude") is not None and p.get("homeLongitude") is not None
    ]
    states = Counter(p["homeState"] for p in roster if p.get("homeState"))
    return {
        "geocoded": len(geocoded),
        "top_states": states.most_common(10),
        "points": [
            {
                "lat": p["homeLatitude"],
                "lon": p["homeLongitude"],
                "city": p.get("homeCity"),
                "state": p.get("homeState"),
            }
            for p in geocoded
        ],
    }


class TeamSeason:
    name = "team-season"
    requires: Set[str] = frozenset()
    enriches: Set[str] = frozenset({"adjustedMetrics"})

    def declare(self, params: Mapping[str, Any], *, features: Set[str]) -> list[Call]:
        query = {"year": params["year"], "team": params["team"]}
        calls = [Call(name, endpoint, dict(query)) for name, endpoint in _CALLS]
        if "adjustedMetrics" in features:
            calls.append(Call("wepa", "/wepa/team/season", dict(query)))
        return calls

    def build(self, responses: Mapping[str, Any], *, omitted: Set[str]) -> Bundle:
        roster = responses.get("roster") or []
        notes: list[str] = []

        offensive_line = summarize_weights(roster, OL_POSITIONS)
        if offensive_line["missing_weight"]:
            notes.append(
                f"{offensive_line['missing_weight']} of {offensive_line['count']} offensive "
                "linemen are missing a weight; totals cover only the weighed players."
            )

        if "adjustedMetrics" in omitted:
            notes.append(
                "Opponent-adjusted metrics (adjustedMetrics) are not available on this tier, "
                "so team quality is reported from raw PPA instead of adjusted EPA."
            )

        sections: dict[str, Any] = {
            "games": responses.get("games") or [],
            "record": _record(responses.get("records") or []),
            "advanced": _first(responses.get("advanced") or []),
            "ppa": _first(responses.get("ppa") or []),
            "ratings": {
                "sp": _first(responses.get("sp") or []),
                "srs": _first(responses.get("srs") or []),
                "elo": _first(responses.get("elo") or []),
            },
            "adjusted": _first(responses.get("wepa") or []) if "wepa" in responses else None,
            "roster": {
                "count": len(roster),
                "offensive_line": offensive_line,
                "positions": Counter(p.get("position") for p in roster if p.get("position")),
                "geography": _geography(roster),
                "players": roster,
            },
        }
        return Bundle(recipe=self.name, params={}, sections=sections, charts={}, notes=notes)
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_team_season.py -v`
Expected: PASS — 14 passed

- [ ] **Step 6: Commit**

```bash
git add src/cfb_reports/recipes/team_season.py tests/test_team_season.py tests/fixtures/team_season/
git commit -m "feat: team-season recipe with disclosed null handling"
```

---

### Task 11: SVG chart components

**Files:**
- Create: `src/cfb_reports/render/charts.py`, `tests/test_charts.py`

**Interfaces:**
- Consumes: nothing
- Produces: `bar_chart(data, *, title, width=640, height=320) -> str`; `scatter_map(points, *, title, width=640, height=400) -> str`; `PALETTE: tuple[str, ...]`

- [ ] **Step 1: Write the failing test — `tests/test_charts.py`**

```python
import re
import xml.etree.ElementTree as ET

from cfb_reports.render.charts import PALETTE, bar_chart, scatter_map


def test_bar_chart_is_well_formed_svg():
    ET.fromstring(bar_chart([("MI", 33), ("CA", 10)], title="Home states"))


def test_bar_chart_renders_one_rect_per_datum():
    svg = bar_chart([("MI", 33), ("CA", 10), ("IL", 9)], title="t")
    assert svg.count("<rect") >= 3


def test_bar_chart_includes_labels_and_title():
    svg = bar_chart([("MI", 33)], title="Home states")
    assert "Home states" in svg
    assert ">MI<" in svg


def test_bar_chart_escapes_markup_in_labels():
    svg = bar_chart([("<script>", 1)], title="t")
    assert "<script>" not in svg
    assert "&lt;script&gt;" in svg


def test_bar_chart_handles_empty_data():
    svg = bar_chart([], title="Nothing")
    ET.fromstring(svg)
    assert "No data" in svg


def test_bar_chart_handles_all_zero_values_without_dividing_by_zero():
    svg = bar_chart([("A", 0), ("B", 0)], title="t")
    ET.fromstring(svg)


def test_bar_chart_uses_currentcolor_so_it_themes():
    # Charts must read correctly in both light and dark artifact themes.
    assert "currentColor" in bar_chart([("A", 1)], title="t")


def test_scatter_map_is_well_formed_and_plots_points():
    svg = scatter_map(
        [{"lat": 42.3, "lon": -83.0, "city": "Detroit"}, {"lat": 34.0, "lon": -118.2}],
        title="Hometowns",
    )
    ET.fromstring(svg)
    assert len(re.findall(r"<circle", svg)) == 2


def test_scatter_map_skips_points_missing_coordinates():
    svg = scatter_map([{"lat": 42.3, "lon": -83.0}, {"lat": None, "lon": None}], title="t")
    assert len(re.findall(r"<circle", svg)) == 1


def test_scatter_map_handles_empty_input():
    ET.fromstring(scatter_map([], title="t"))


def test_scatter_map_handles_a_single_point_without_dividing_by_zero():
    ET.fromstring(scatter_map([{"lat": 42.3, "lon": -83.0}], title="t"))


def test_palette_has_distinct_colors():
    assert len(set(PALETTE)) == len(PALETTE)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_charts.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'cfb_reports.render.charts'`

- [ ] **Step 3: Write `src/cfb_reports/render/charts.py`**

```python
"""SVG chart components.

Charts are emitted as self-contained SVG strings so a published artifact needs
no external libraries. Text and axes use `currentColor` so charts invert
correctly with the viewer's light or dark theme; only data marks carry explicit
colors.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from html import escape

#: Colorblind-safe categorical palette.
PALETTE: tuple[str, ...] = (
    "#3b7dd8", "#e07a3f", "#3fa46a", "#c2504a",
    "#8a6bbf", "#b5793f", "#d06fa8", "#6f8fa8",
)


def _empty(width: int, height: int, title: str, message: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'role="img" aria-label="{escape(title)}">'
        f'<text x="{width // 2}" y="{height // 2}" text-anchor="middle" '
        f'fill="currentColor" font-size="14" opacity="0.6">{escape(message)}</text>'
        "</svg>"
    )


def bar_chart(
    data: Sequence[tuple[str, float]],
    *,
    title: str,
    width: int = 640,
    height: int = 320,
) -> str:
    if not data:
        return _empty(width, height, title, "No data")

    pad_left, pad_top, pad_bottom, pad_right = 48, 36, 40, 16
    plot_w = width - pad_left - pad_right
    plot_h = height - pad_top - pad_bottom
    peak = max((value for _, value in data), default=0) or 1
    slot = plot_w / len(data)
    bar_w = max(slot * 0.7, 1)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'role="img" aria-label="{escape(title)}">',
        f'<text x="{pad_left}" y="20" fill="currentColor" font-size="14" '
        f'font-weight="600">{escape(title)}</text>',
        f'<line x1="{pad_left}" y1="{pad_top + plot_h}" x2="{width - pad_right}" '
        f'y2="{pad_top + plot_h}" stroke="currentColor" opacity="0.3"/>',
    ]
    for index, (label, value) in enumerate(data):
        bar_h = (value / peak) * plot_h
        x = pad_left + index * slot + (slot - bar_w) / 2
        y = pad_top + plot_h - bar_h
        color = PALETTE[index % len(PALETTE)]
        parts.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{bar_h:.1f}" '
            f'fill="{color}" rx="2"><title>{escape(str(label))}: {value}</title></rect>'
        )
        parts.append(
            f'<text x="{x + bar_w / 2:.1f}" y="{pad_top + plot_h + 16}" text-anchor="middle" '
            f'fill="currentColor" font-size="11">{escape(str(label))}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def scatter_map(
    points: Sequence[Mapping[str, object]],
    *,
    title: str,
    width: int = 640,
    height: int = 400,
) -> str:
    usable = [
        p for p in points if p.get("lat") is not None and p.get("lon") is not None
    ]
    if not usable:
        return _empty(width, height, title, "No geocoded locations")

    lats = [float(p["lat"]) for p in usable]
    lons = [float(p["lon"]) for p in usable]
    # A single point, or a perfectly aligned set, would give a zero span.
    lat_span = (max(lats) - min(lats)) or 1.0
    lon_span = (max(lons) - min(lons)) or 1.0
    pad = 40

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'role="img" aria-label="{escape(title)}">',
        f'<text x="{pad}" y="20" fill="currentColor" font-size="14" '
        f'font-weight="600">{escape(title)}</text>',
    ]
    for point in usable:
        x = pad + (float(point["lon"]) - min(lons)) / lon_span * (width - 2 * pad)
        y = height - pad - (float(point["lat"]) - min(lats)) / lat_span * (height - 2 * pad)
        label = escape(str(point.get("city") or ""))
        parts.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{PALETTE[0]}" '
            f'opacity="0.75"><title>{label}</title></circle>'
        )
    parts.append("</svg>")
    return "".join(parts)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_charts.py -v`
Expected: PASS — 12 passed

- [ ] **Step 5: Commit**

```bash
git add src/cfb_reports/render/charts.py tests/test_charts.py
git commit -m "feat: theme-aware SVG chart components"
```

---

### Task 12: Wire charts into the recipe and add `cfbd report`

**Files:**
- Modify: `src/cfb_reports/recipes/team_season.py` (populate `Bundle.charts`)
- Modify: `src/cfb_cli/cli.py` (add the `report` subcommand)
- Create: `src/cfb_reports/render/page.py`
- Modify: `tests/test_team_season.py`, `tests/test_cli.py`

**Interfaces:**
- Consumes: `bar_chart`, `scatter_map` from Task 11; `run` from Task 9; `TeamSeason` from Task 10
- Produces: `page_shell(title, body, *, charts) -> str` in `render/page.py`; `cfbd report <recipe> --team --year [--dry-run]`

- [ ] **Step 1: Write the failing tests — append to `tests/test_team_season.py`**

```python
def test_build_populates_charts():
    bundle = TeamSeason().build(responses(), omitted=set())
    assert "home_states" in bundle.charts
    assert bundle.charts["home_states"].startswith("<svg")
    assert "hometowns" in bundle.charts


def test_charts_render_even_with_an_empty_roster():
    payloads = responses()
    payloads["roster"] = []
    bundle = TeamSeason().build(payloads, omitted=set())
    assert bundle.charts["home_states"].startswith("<svg")
```

- [ ] **Step 2: Write the failing tests — append to `tests/test_cli.py`**

```python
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
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_team_season.py tests/test_cli.py -v`
Expected: FAIL — `KeyError: 'home_states'` and `SystemExit: 2` (unknown `report` subcommand)

- [ ] **Step 4: Write `src/cfb_reports/render/page.py`**

```python
"""HTML shell.

Provides the page skeleton and theme CSS only. The narrative is written by the
model, which assembles it around these charts — code renders what benefits from
determinism, and prose is left to a writer.
"""

from __future__ import annotations

from collections.abc import Mapping

_CSS = """
:root { color-scheme: light dark; --fg: #16181d; --bg: #ffffff; --muted: #5b6470;
        --rule: #e3e6ea; --accent: #3b7dd8; }
@media (prefers-color-scheme: dark) {
  :root { --fg: #e8eaed; --bg: #14161a; --muted: #9aa4b2; --rule: #2a2e35; }
}
:root[data-theme="dark"] { --fg: #e8eaed; --bg: #14161a; --muted: #9aa4b2; --rule: #2a2e35; }
:root[data-theme="light"] { --fg: #16181d; --bg: #ffffff; --muted: #5b6470; --rule: #e3e6ea; }
body { margin: 0; padding: 2.5rem 1.25rem; background: var(--bg); color: var(--fg);
       font: 16px/1.65 ui-sans-serif, system-ui, -apple-system, sans-serif; }
main { max-width: 60rem; margin: 0 auto; }
h1 { font-size: 2rem; line-height: 1.2; margin: 0 0 .5rem; }
h2 { font-size: 1.25rem; margin: 2.5rem 0 .75rem; padding-bottom: .3rem;
     border-bottom: 1px solid var(--rule); }
figure { margin: 1.5rem 0; overflow-x: auto; }
figcaption { color: var(--muted); font-size: .875rem; margin-top: .5rem; }
table { border-collapse: collapse; width: 100%; font-size: .9375rem; }
th, td { text-align: left; padding: .5rem .75rem; border-bottom: 1px solid var(--rule); }
th { color: var(--muted); font-weight: 600; }
.note { border-left: 3px solid var(--accent); background: color-mix(in srgb, var(--accent) 8%, transparent);
        padding: .75rem 1rem; margin: 1rem 0; font-size: .9375rem; }
.wrap { overflow-x: auto; }
"""


def page_shell(title: str, body: str, *, charts: Mapping[str, str] | None = None) -> str:
    """Return page content for the Artifact tool.

    Emits no doctype, html, head, or body tags — the Artifact publisher wraps
    the content in its own skeleton.
    """
    rendered = "".join(
        f'<figure id="chart-{name}">{svg}</figure>' for name, svg in (charts or {}).items()
    )
    return f"<style>{_CSS}</style><main><h1>{title}</h1>{body}{rendered}</main>"
```

- [ ] **Step 5: Populate charts in `team_season.py`**

Add the import at the top of `src/cfb_reports/recipes/team_season.py`:

```python
from cfb_reports.render.charts import bar_chart, scatter_map
```

Then replace the `return Bundle(...)` statement at the end of `build()` with:

```python
        geography = sections["roster"]["geography"]
        charts = {
            "home_states": bar_chart(
                [(state, count) for state, count in geography["top_states"]],
                title="Roster home states",
            ),
            "hometowns": scatter_map(geography["points"], title="Player hometowns"),
        }
        return Bundle(recipe=self.name, params={}, sections=sections, charts=charts, notes=notes)
```

- [ ] **Step 6: Add the `report` subcommand to `src/cfb_cli/cli.py`**

Add to `build_parser()`, before `return parser`:

```python
    report = sub.add_parser("report", help="Run a report recipe")
    report.add_argument("recipe", help="Recipe name, e.g. team-season")
    report.add_argument("--team", required=True)
    report.add_argument("--year", type=int, required=True)
    report.add_argument(
        "--dry-run", action="store_true", help="Show the call cost without spending any"
    )
```

Add these to the module's existing imports at the top of the file. A normal
top-level import is correct here — `cfb_cli` sits above both packages, so it
may import either without violating the one-way `cfbd_core` → `cfb_reports`
constraint:

```python
from cfb_reports.recipes.base import run
from cfb_reports.recipes.team_season import TeamSeason
```

Add the command handler above `main()`:

```python
def _cmd_report(client: Client, name: str, team: str, year: int, dry_run: bool) -> int:
    recipes = {TeamSeason.name: TeamSeason}
    if name not in recipes:
        raise CFBDError(f"Unknown recipe {name!r}. Available: {', '.join(sorted(recipes))}")

    result = run(recipes[name](), client, {"team": team, "year": year}, dry_run=dry_run)
    if dry_run:
        print(result.describe())
        return 0
    print(json.dumps({"sections": result.sections, "charts": result.charts,
                      "notes": result.notes}, indent=2, default=str))
    return 0
```

Add the case to `main()`'s match block, after the `"get"` case:

```python
            case "report":
                return _cmd_report(client, args.recipe, args.team, args.year, args.dry_run)
```

- [ ] **Step 7: Run the full suite**

Run: `.venv/bin/pytest -v`
Expected: PASS — all tests, including the 4 new ones

- [ ] **Step 8: Verify the dry run against the live API**

Run: `.venv/bin/cfbd report team-season --team Michigan --year 2024 --dry-run`
Expected: `8 calls, 8 cached, 0 new · N remaining` — all eight were cached by the Task 10 fixture capture.

- [ ] **Step 9: Commit**

```bash
git add src/cfb_reports/ src/cfb_cli/cli.py tests/
git commit -m "feat: chart rendering in team-season and cfbd report command"
```

---

### Task 13: The skill

**Files:**
- Create: `skills/cfb-report/SKILL.md`
- Create: `scripts/install-skill.sh`

**Interfaces:**
- Consumes: the `cfbd` CLI from Tasks 8 and 12
- Produces: a skill Claude can invoke

- [ ] **Step 1: Write `skills/cfb-report/SKILL.md`**

````markdown
---
name: cfb-report
description: Use when the user asks for college football analysis, team season reviews, matchup previews, roster or recruiting breakdowns, or any question answerable from CollegeFootballData — generates a data bundle with charts and publishes an HTML artifact.
---

# CFB Report

Generate college football reports from CollegeFootballData, published as HTML artifacts.

## Before anything else

Check the budget. It is free and costs no quota:

```bash
.venv/bin/cfbd info
```

The free tier is 1,000 calls per month, **shared with CFBD's basketball API**.
If `features` shows `none`, opponent-adjusted metrics are unavailable and
reports will say so.

## Always dry-run first

```bash
.venv/bin/cfbd report team-season --team Michigan --year 2024 --dry-run
```

Prints `N calls, N cached, N new · N remaining` without spending anything.
Show this to the user before running a report that needs more than a few new
calls. A cached report costs nothing — re-runs are free.

## Run a report

```bash
.venv/bin/cfbd report team-season --team Michigan --year 2024
```

Returns JSON with three keys:

- `sections` — computed data (record, advanced stats, PPA, ratings, roster)
- `charts` — pre-rendered SVG strings, ready to embed
- `notes` — **disclosures you must surface in the report**

## Your job versus the tool's

The tool fetches, computes, and renders charts. **You write the analysis.**
Read `sections`, decide what actually matters for this team and season, and
write it. Do not just narrate the numbers back — interpret them.

Assemble the page and publish with the Artifact tool. Embed the `charts` SVGs
inline; they are self-contained and already theme-aware. Load the
`artifact-design` skill before writing the page, and `dataviz` if you add
charts of your own.

## Notes are not optional

Anything in `notes` must appear in the report. They cover omitted enrichments
and incomplete data — for example, that three offensive linemen have no listed
weight, so the line total covers only the players who do. **A total without its
denominator is how a plausible number turns out to be wrong.**

## Ad-hoc questions

For anything no recipe covers, query endpoints directly:

```bash
.venv/bin/cfbd get /roster team=Michigan year=2024
.venv/bin/cfbd get /games year=2024 team=Michigan
```

`cfbd get` validates parameters against the API's own catalog before spending a
call, so a typo fails loudly instead of returning an empty array.

**Budget discipline:** one team is one call. A conference-wide comparison is
one call per team — the Big Ten is 18. Dry-run first, and tell the user the
cost before spending it.

## Data quirks worth knowing

- Roster rows are occasionally near-empty, carrying only `id` and `recruitIds`.
  Always check denominators before aggregating.
- Hometown lat/long is populated for about 96% of players — good enough to map.
- `recruitIds` covers about 65% of a roster; treat joins to recruiting data as
  optional.
- CFBD misspells `totalOpportunies` in advanced stats. That is upstream.
- An unrecognized team name returns an empty array, not an error. The CLI
  resolves names first so this surfaces as a real error.
````

- [ ] **Step 2: Write `scripts/install-skill.sh`**

```bash
#!/usr/bin/env bash
# Symlink the skill into ~/.claude/skills so edits take effect without copying.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET="${HOME}/.claude/skills/cfb-report"

mkdir -p "${HOME}/.claude/skills"
if [ -L "${TARGET}" ] || [ -e "${TARGET}" ]; then
  echo "Removing existing ${TARGET}"
  rm -rf "${TARGET}"
fi
ln -s "${ROOT}/skills/cfb-report" "${TARGET}"
echo "Linked ${TARGET} -> ${ROOT}/skills/cfb-report"
```

- [ ] **Step 3: Install and verify the link**

```bash
chmod +x scripts/install-skill.sh && ./scripts/install-skill.sh
ls -la ~/.claude/skills/cfb-report && head -5 ~/.claude/skills/cfb-report/SKILL.md
```
Expected: a symlink resolving to the repo, and the frontmatter printing.

- [ ] **Step 4: Commit**

```bash
git add skills/ scripts/install-skill.sh
git commit -m "feat: cfb-report skill and installer"
```

---

### Task 14: Live end-to-end verification

**Files:**
- Create: `tests/test_e2e.py`
- Modify: `pyproject.toml` (register the `live` marker)

**Interfaces:**
- Consumes: everything

**Note:** Exactly one test spends real quota, and it is opt-in via `-m live`. The default suite never touches the network.

- [ ] **Step 1: Register the marker in `pyproject.toml`**

Add under `[tool.pytest.ini_options]`:

```toml
markers = ["live: hits the real CFBD API and spends quota (run with -m live)"]
addopts = "-v -m 'not live'"
```

Remove the previous `addopts` line so it is not defined twice.

- [ ] **Step 2: Write `tests/test_e2e.py`**

```python
"""Live API tests. Opt-in: `pytest -m live`.

Restraint is deliberate — the free tier allows 1,000 calls per month, so the
suite verifies the contract rather than exercising breadth. /info is free, and
the /roster call is cached permanently after the first run.
"""

from datetime import UTC, datetime

import pytest

from cfbd_core.cache import Cache
from cfbd_core.client import Client
from cfbd_core.resolve import TeamResolver, current_season

pytestmark = pytest.mark.live


@pytest.fixture
def client(tmp_path):
    return Client(cache=Cache(tmp_path / "e2e.sqlite"))


def test_info_reports_a_real_tier(client):
    quota = client.info()
    assert quota.monthly_limit > 0
    assert 0 <= quota.used <= quota.monthly_limit
    assert quota.tier_name


def test_info_costs_nothing(client):
    before = client.info().used
    client.info()
    client.info()
    assert client.info().used == before


def test_roster_matches_the_documented_shape(client):
    roster = client.get("/roster", {"team": "Michigan", "year": 2024})
    assert len(roster) > 100
    assert {"id", "firstName", "lastName", "position", "weight"} <= set(roster[0])


def test_second_identical_request_spends_nothing(client):
    client.get("/roster", {"team": "Michigan", "year": 2024})
    before = client.info().used
    client.get("/roster", {"team": "Michigan", "year": 2024})
    assert client.info().used == before


def test_team_resolution_against_live_data(client):
    resolver = TeamResolver.from_client(client)
    assert resolver.canonical("MICH") == "Michigan"


def test_season_default_is_a_season_that_has_started(client):
    season = current_season(client, now=datetime.now(UTC))
    assert season <= datetime.now(UTC).year
    assert client.get("/games", {"year": season, "team": "Michigan"})
```

- [ ] **Step 3: Confirm the default suite excludes live tests**

Run: `.venv/bin/pytest`
Expected: PASS, with the live tests deselected. Note the deselected count.

- [ ] **Step 4: Record the budget, then run the live suite**

```bash
.venv/bin/cfbd info
.venv/bin/pytest -m live -v
.venv/bin/cfbd info
```
Expected: PASS. Spend is a handful of calls at most — several are already cached from Task 10. Compare the before and after `usedCalls` and confirm the delta is what you expect.

- [ ] **Step 5: Run lint and the full suite**

```bash
.venv/bin/ruff check src tests scripts
.venv/bin/pytest
```
Expected: no lint errors, all tests pass.

- [ ] **Step 6: Generate the first real report**

```bash
.venv/bin/cfbd report team-season --team Michigan --year 2024 --dry-run
.venv/bin/cfbd report team-season --team Michigan --year 2024 > /tmp/michigan-2024.json
python3 -c "import json; d=json.load(open('/tmp/michigan-2024.json')); print(d['notes']); print(sorted(d['sections'])); print(d['sections']['roster']['offensive_line'])"
```
Expected: notes list any disclosures, sections are populated, and the offensive-line summary reports `count`, `weighed`, `missing_weight`, and `total_weight`.

- [ ] **Step 7: Commit**

```bash
git add tests/test_e2e.py pyproject.toml
git commit -m "test: opt-in live end-to-end verification"
```

---

## Self-Review

**Spec coverage:**

| Spec requirement | Task |
|---|---|
| Two packages, one-way dependency | 1, 8, 12 (CLI lives in a third package, `cfb_cli`, above both) |
| Generated endpoint catalog | 5 |
| Hand-maintained feature map | 4 |
| Cache tiers by volatility | 2 |
| Never send `If-None-Match`, no ETag storage | 2, 6 (explicit test) |
| Quota via `/info`, no hardcoded limits | 3, 6 |
| `/info/usage` totals are not spend | 3, 8 (CLI prints the caveat) |
| Thresholds at 75/90/95% | 3 |
| Credential order: `op://` → `.env` → env | 1 |
| Key never logged or in errors | 1, 3, 6, 8 (tests) |
| Team-name resolution | 7 |
| Season default ≠ calendar year, via `/calendar` | 7 |
| Error table behaviors | 1, 6 |
| Required vs optional features | 9, 10 |
| `team-season` includes roster | 10 |
| Null handling with disclosed denominators | 10 |
| Charts as SVG, model writes prose | 11, 12, 13 |
| Dry-run cost preview | 6, 9, 12 |
| One live e2e test | 14 |
| Skill symlinked into `~/.claude/skills` | 13 |

No gaps.

**Placeholder scan:** No TBDs. Every code step contains complete, runnable code. Task 12 modifies existing files with exact replacement text rather than a "similar to" reference.

**Type consistency:** `Call(name, endpoint, params)` — positional order is consistent across Tasks 9, 10 and their tests. `Bundle(recipe, params, sections, charts, notes)` consistent in 9, 10, 12. `Quota.features` is a frozenset of *enabled* names everywhere. `tier_for(endpoint, params, *, current_season)` and `expires_at(tier, now)` match between Tasks 2 and 6. `Client.get(endpoint, params)` matches the `_Fetcher` protocol in Task 7 and `FakeClient` in Tasks 7 and 9. `CostEstimate` gains a `remaining` field in Task 6 and is constructed with it in the Task 9 fake.

One fix applied during review: Task 9's `FakeClient.estimate` originally omitted `remaining`, which `CostEstimate` requires — corrected in the test above.
