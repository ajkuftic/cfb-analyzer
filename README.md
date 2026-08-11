# cfb-analyzer

A CollegeFootballData client, report recipes, and an MCP server that exposes
them to any MCP client.

## Running the MCP server

```bash
export CFBD_API_KEY=...                                    # collegefootballdata.com/key
export CFB_MCP_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
docker compose up -d
```

The server listens on `127.0.0.1:8756/mcp`. It binds to loopback deliberately:
it holds your API key and can spend your monthly quota, so it should not be
reachable from the network. Authentication is a bearer token, and **the server
refuses to start without one.**

Point your MCP client at `http://127.0.0.1:8756/mcp` with an
`Authorization: Bearer $CFB_MCP_TOKEN` header.

### Image tags

| Tag | What it is |
|---|---|
| `stable` | Latest release |
| `beta` | Latest prerelease |
| `dev` | Latest commit on `main` |
| `sha-<short>` | An exact commit, for pinning |

### Volumes

`/data` holds the response cache. Mount it — a completed season never changes,
so a persistent cache means re-running past reports costs nothing against a
metered API.

## Local development

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest              # network-free
.venv/bin/pytest -m live      # opt-in; spends a small amount of quota
```

The `cfbd` CLI remains the local interface:

```bash
.venv/bin/cfbd info
.venv/bin/cfbd report team-season --team Michigan --year 2024 --dry-run
```
