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
