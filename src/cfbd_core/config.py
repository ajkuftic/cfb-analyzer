"""Credential and cache-location resolution.

Credentials resolve in order: environment variable, then a gitignored .env at
the repository root. Either source may hold an `op://` secret reference rather
than a literal key, which is resolved through the 1Password CLI at call time.
This keeps the switch between storage mechanisms a configuration change, not a
code change.

The cache location resolves the same way, via `CFBD_CACHE_DIR`. Its default is
anchored to the package rather than the working directory: a relative default
would give every invocation from a different directory its own empty cache,
silently re-spending a metered API budget. That matters here because the tool
is driven by a skill from wherever the conversation happens to be.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from cfbd_core.errors import CFBDError, MissingCredentialError

_KEY = "CFBD_API_KEY"
_SIGNUP = "https://collegefootballdata.com/key"
_CACHE_DIR = "CFBD_CACHE_DIR"
_CACHE_FILENAME = "cfbd.sqlite"
_MAX_CALLS = "CFBD_MAX_CALLS"
_DEFAULT_MAX_CALLS = 25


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


def _default_cache_dir() -> Path:
    """Anchor the cache beside the package, never to the working directory."""
    root = Path(__file__).resolve().parents[2]
    if "site-packages" in root.parts or "dist-packages" in root.parts:
        # Installed non-editable: writing a growing database into the install
        # tree would be wrong, so fall back to the user's data directory.
        share = os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")
        return Path(share) / "cfb-analyzer"
    return root / "data"


def resolve_cache_dir(*, env: dict[str, str] | None = None, dotenv_path: Path | None = ...) -> Path:
    """Return the directory holding the response cache, as an absolute path."""
    environ = os.environ if env is None else env
    path = _default_dotenv_path() if dotenv_path is ... else dotenv_path

    raw = environ.get(_CACHE_DIR) or _read_dotenv(path).get(_CACHE_DIR) or ""
    if not raw.strip():
        return _default_cache_dir()
    # Resolved once, here — so a relative override is pinned to the directory
    # in effect at resolution time rather than drifting per invocation.
    return Path(os.path.expandvars(raw.strip())).expanduser().resolve()


def resolve_cache_path(
    *, env: dict[str, str] | None = None, dotenv_path: Path | None = ...
) -> Path:
    """Return the full path to the cache database."""
    return resolve_cache_dir(env=env, dotenv_path=dotenv_path) / _CACHE_FILENAME


def resolve_max_calls(*, env: dict[str, str] | None = None, dotenv_path: Path | None = ...) -> int:
    """Calls a single operation may spend before it must ask.

    A guard against one careless command draining a metered monthly budget —
    a conference-wide sweep is one call per team, which adds up fast.
    """
    environ = os.environ if env is None else env
    path = _default_dotenv_path() if dotenv_path is ... else dotenv_path

    raw = (environ.get(_MAX_CALLS) or _read_dotenv(path).get(_MAX_CALLS) or "").strip()
    if not raw:
        return _DEFAULT_MAX_CALLS
    try:
        value = int(raw)
    except ValueError as exc:
        raise CFBDError(f"{_MAX_CALLS} must be an integer, got {raw!r}.") from exc
    if value < 1:
        raise CFBDError(f"{_MAX_CALLS} must be at least 1, got {value}.")
    return value
