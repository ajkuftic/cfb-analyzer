"""Live container tests. Opt-in: `pytest -m live -k container`.

These build and run the real image. They spend no CFBD quota — the server is
started with a dummy API key and only its transport and auth are exercised.
"""

import json
import secrets
import subprocess
import time
import urllib.error
import urllib.request

import pytest

pytestmark = pytest.mark.live

IMAGE = "cfb-mcp:pytest"
PORT = 8757  # not 8756, so a running dev server does not collide


def sh(*args, **kw):
    return subprocess.run(args, capture_output=True, text=True, **kw)


@pytest.fixture(scope="module")
def image():
    build = sh("docker", "build", "-t", IMAGE, ".")
    assert build.returncode == 0, build.stderr[-2000:]
    return IMAGE


@pytest.fixture(scope="module")
def running(image):
    token = secrets.token_urlsafe(32)
    name = "cfb-mcp-pytest"
    # -v: also drop the anonymous /data volume from any leftover container.
    sh("docker", "rm", "-f", "-v", name)
    run = sh("docker", "run", "-d", "--name", name,
             "-p", f"127.0.0.1:{PORT}:8756",
             "-e", f"CFB_MCP_TOKEN={token}",
             "-e", "CFBD_API_KEY=dummy-key-not-used-by-these-tests",
             image)
    assert run.returncode == 0, run.stderr
    for _ in range(30):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=1)
            break
        except Exception:
            time.sleep(1)
    else:
        logs = sh("docker", "logs", name).stdout
        sh("docker", "rm", "-f", "-v", name)
        pytest.fail(f"container never became healthy:\n{logs}")
    yield token
    # -v: remove the anonymous /data volume along with the container, so a
    # test run leaves nothing behind for `docker volume ls` to find.
    sh("docker", "rm", "-f", "-v", name)


def test_container_refuses_to_start_without_a_token(image):
    # The most important container behavior: no token, no server.
    result = sh("docker", "run", "--rm", image)
    assert result.returncode != 0
    assert "CFB_MCP_TOKEN" in (result.stderr + result.stdout)


def test_health_is_reachable_without_auth(running):
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=5) as r:
        assert r.status == 200


def test_mcp_endpoint_rejects_an_unauthenticated_request(running):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/mcp", method="POST",
                                 data=b"{}", headers={"Content-Type": "application/json"})
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(req, timeout=5)
    assert exc.value.code == 401


def test_mcp_endpoint_accepts_the_configured_token(running):
    token = running
    body = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18",
                   "capabilities": {},
                   "clientInfo": {"name": "pytest", "version": "0"}},
    }).encode()
    req = urllib.request.Request(
        f"http://127.0.0.1:{PORT}/mcp", method="POST", data=body,
        headers={"Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream",
                 "Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=10) as r:
        assert r.status == 200
        payload = r.read().decode()
    # The handshake must carry the instructions — that is what replaces the skill.
    assert "instructions" in payload.lower()


def test_container_runs_as_a_non_root_user(running):
    out = sh("docker", "exec", "cfb-mcp-pytest", "id", "-u").stdout.strip()
    assert out == "10001"
