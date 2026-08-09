from pathlib import Path

import pytest

from cfbd_core.config import resolve_api_key, resolve_cache_path, resolve_max_calls
from cfbd_core.errors import CFBDError, MissingCredentialError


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


# -- cache location ---------------------------------------------------------


def test_default_cache_path_is_absolute():
    # The whole point: the location must not depend on the working directory.
    assert resolve_cache_path(env={}, dotenv_path=None).is_absolute()


def test_default_cache_path_is_stable_across_working_directories(tmp_path, monkeypatch):
    first = resolve_cache_path(env={}, dotenv_path=None)
    monkeypatch.chdir(tmp_path)
    assert resolve_cache_path(env={}, dotenv_path=None) == first


def test_default_cache_path_lands_in_the_package_data_dir():
    path = resolve_cache_path(env={}, dotenv_path=None)
    assert path.name == "cfbd.sqlite"
    assert path.parent.name == "data"


def test_cache_dir_from_environment(tmp_path):
    path = resolve_cache_path(env={"CFBD_CACHE_DIR": str(tmp_path)}, dotenv_path=None)
    assert path == tmp_path / "cfbd.sqlite"


def test_cache_dir_from_dotenv(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text(f"CFBD_CACHE_DIR={tmp_path / 'cache'}\n")
    path = resolve_cache_path(env={}, dotenv_path=dotenv)
    assert path == tmp_path / "cache" / "cfbd.sqlite"


def test_environment_cache_dir_wins_over_dotenv(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text(f"CFBD_CACHE_DIR={tmp_path / 'from-dotenv'}\n")
    path = resolve_cache_path(
        env={"CFBD_CACHE_DIR": str(tmp_path / "from-env")}, dotenv_path=dotenv
    )
    assert path == tmp_path / "from-env" / "cfbd.sqlite"


def test_cache_dir_expands_a_tilde():
    path = resolve_cache_path(env={"CFBD_CACHE_DIR": "~/cfbd-cache"}, dotenv_path=None)
    assert "~" not in str(path)
    assert path == Path.home() / "cfbd-cache" / "cfbd.sqlite"


def test_cache_dir_expands_environment_variables(tmp_path, monkeypatch):
    monkeypatch.setenv("CFBD_TEST_ROOT", str(tmp_path))
    path = resolve_cache_path(
        env={"CFBD_CACHE_DIR": "$CFBD_TEST_ROOT/cache"}, dotenv_path=None
    )
    assert path == tmp_path / "cache" / "cfbd.sqlite"


def test_relative_cache_dir_is_resolved_to_an_absolute_path(tmp_path, monkeypatch):
    # A relative override is still anchored once, at resolution time, rather
    # than re-resolving against whatever directory the command later runs in.
    monkeypatch.chdir(tmp_path)
    path = resolve_cache_path(env={"CFBD_CACHE_DIR": "cache"}, dotenv_path=None)
    assert path.is_absolute()
    assert path == tmp_path.resolve() / "cache" / "cfbd.sqlite"


def test_blank_cache_dir_falls_back_to_the_default():
    assert resolve_cache_path(env={"CFBD_CACHE_DIR": "  "}, dotenv_path=None) == (
        resolve_cache_path(env={}, dotenv_path=None)
    )


# -- per-operation call budget ----------------------------------------------


def test_default_max_calls():
    assert resolve_max_calls(env={}, dotenv_path=None) == 25


def test_max_calls_from_environment():
    assert resolve_max_calls(env={"CFBD_MAX_CALLS": "5"}, dotenv_path=None) == 5


def test_max_calls_from_dotenv(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text("CFBD_MAX_CALLS=7\n")
    assert resolve_max_calls(env={}, dotenv_path=dotenv) == 7


def test_blank_max_calls_falls_back_to_default():
    assert resolve_max_calls(env={"CFBD_MAX_CALLS": "  "}, dotenv_path=None) == 25


def test_non_integer_max_calls_raises():
    with pytest.raises(CFBDError):
        resolve_max_calls(env={"CFBD_MAX_CALLS": "lots"}, dotenv_path=None)


def test_zero_or_negative_max_calls_raises():
    # Silently coercing to 1 would hide a typo that disables the guard.
    with pytest.raises(CFBDError):
        resolve_max_calls(env={"CFBD_MAX_CALLS": "0"}, dotenv_path=None)
