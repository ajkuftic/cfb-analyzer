import pytest

from cfb_mcp.settings import MIN_TOKEN_LENGTH, TOKEN_VAR, ConfigurationError, Settings

GOOD = "t" * MIN_TOKEN_LENGTH


def test_reads_a_valid_token():
    assert Settings.from_env({TOKEN_VAR: GOOD}).token == GOOD


def test_missing_token_refuses():
    # A server that boots unauthenticated is one nobody notices.
    with pytest.raises(ConfigurationError) as exc:
        Settings.from_env({})
    assert TOKEN_VAR in str(exc.value)


def test_empty_token_refuses():
    with pytest.raises(ConfigurationError):
        Settings.from_env({TOKEN_VAR: ""})


def test_whitespace_only_token_refuses():
    with pytest.raises(ConfigurationError):
        Settings.from_env({TOKEN_VAR: "   "})


def test_short_token_refuses_so_a_placeholder_cannot_become_auth():
    with pytest.raises(ConfigurationError) as exc:
        Settings.from_env({TOKEN_VAR: "changeme"})
    assert str(MIN_TOKEN_LENGTH) in str(exc.value)


def test_error_message_never_contains_the_token():
    secret = "s" * 8
    with pytest.raises(ConfigurationError) as exc:
        Settings.from_env({TOKEN_VAR: secret})
    assert secret not in str(exc.value)


def test_repr_never_contains_the_token():
    # A logged exception, a debugger dump, or a future `logger.info(f"{settings}")`
    # must not print the raw token even though nothing does today.
    secret = "leak-me-if-you-can-1234567890abc"
    settings = Settings.from_env({TOKEN_VAR: secret})
    assert secret not in repr(settings)
    assert secret not in str(settings)


def test_defaults():
    s = Settings.from_env({TOKEN_VAR: GOOD})
    assert s.host == "0.0.0.0"
    assert s.port == 8756
    assert s.path == "/mcp"


def test_port_override():
    assert Settings.from_env({TOKEN_VAR: GOOD, "CFB_MCP_PORT": "9000"}).port == 9000


def test_non_integer_port_refuses():
    with pytest.raises(ConfigurationError):
        Settings.from_env({TOKEN_VAR: GOOD, "CFB_MCP_PORT": "http"})


def test_out_of_range_port_refuses():
    with pytest.raises(ConfigurationError):
        Settings.from_env({TOKEN_VAR: GOOD, "CFB_MCP_PORT": "70000"})
