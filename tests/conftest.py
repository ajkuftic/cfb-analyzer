import pytest


@pytest.fixture
def anyio_backend():
    """Run async tests on asyncio only; the SDK needs no trio coverage here."""
    return "asyncio"
