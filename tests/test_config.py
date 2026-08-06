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
