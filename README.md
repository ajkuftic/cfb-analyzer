# cfb-analyzer

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A CollegeFootballData client, report recipes, and a packaged MCP server.

## Running the MCP server

```bash
export CFBD_API_KEY=...  # https://collegefootballdata.com/key
export CFB_MCP_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
docker compose up -d
```

The server listens on `127.0.0.1:8756/mcp` and requires a bearer token. It
refuses to start without one. Configure your MCP client with the endpoint and
`Authorization: Bearer <your-token>`.

The cache is persisted in the Docker volume mounted at `/data`. Image tags are
`stable`, `beta`, `dev`, or immutable `sha-<short>` tags.

## Local development

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
.venv/bin/ruff check src tests scripts
.venv/bin/cfbd report team-season --team Michigan --year 2024 --dry-run
```

The `cfbd` CLI remains available for local use. See the archived
`archive/cfb-report-skill/` directory for the former Claude Code skill.

## License

[MIT](LICENSE)
