# CFB MCP Server — Design

**Date:** 2026-08-09
**Status:** Approved for planning
**Scope:** An MCP server exposing the CFBD client as tools, shipped as a container
image published to Docker Hub. Replaces the `cfb-report` skill.

## Purpose

Make the CFBD client usable from any MCP client, on any machine, without a repo
checkout, a virtualenv, a `~/.local/bin` symlink, or a local `.env`. The
container needs Docker and an API key.

**This replaces the skill rather than supplementing it.** The skill's real
content was never the shell commands — it was the discipline: dry-run before
spending, surface every note, interpret rather than narrate, one call per team
so a conference sweep costs eighteen. All of that moves into the server's
`instructions`, which MCP delivers to the model at connect. Two copies of the
same guidance would drift.

### The tradeoff being accepted

A skill costs nothing until it is relevant. A connected MCP server's tool
definitions occupy context in *every* conversation, whether or not the topic is
football. Eight tools is a deliberate choice of discoverability over footprint:
`list_endpoints` and `resolve_team` are both reachable through other tools'
error messages, so they buy convenience at the cost of two permanent schemas.

## Decisions

| Decision | Choice | Why |
|---|---|---|
| Transport | Streamable HTTP | The MCP spec deprecated the HTTP+SSE transport. Same operational shape — long-running container, client connects to a URL — without building on a deprecated path. |
| Auth | Bearer token + loopback bind | Two independent layers. The token holds even if a `-p` flag is ever wrong or Docker's port handling surprises. |
| Missing token | Refuse to start | A server that silently boots unauthenticated is one nobody notices. Matches the project's crash-loudly rule. |
| Reports volume | None | Reports are client-side artifacts. Dropping this removed a whole subsystem. |
| Cache volume | One, at `CFBD_CACHE_DIR` | Already supported — no new code needed. |
| Image tags | Branch + release driven | Automatic on push, with immutable SHA tags for pinning. |
| Architectures | `linux/amd64,linux/arm64` | An amd64-only image runs under emulation on Apple silicon. |
| Old skill | Archived, not deleted | Kept readable beside what replaced it. |

## Architecture

`src/cfb_mcp/` is a fourth top-level package, layered exactly like `cfb_cli`:
above both `cfbd_core` and `cfb_reports`, importing either, imported by
neither. The binding constraint stands — **`cfbd_core` must never import
`cfb_reports`, and neither may import `cfb_mcp`.**

```
src/cfb_mcp/
├── server.py        # MCP server construction, transport, lifespan
├── auth.py          # bearer-token middleware and startup validation
├── tools.py         # the eight tool handlers
├── instructions.md  # guidance delivered at connect (packaged data)
└── __main__.py      # `python -m cfb_mcp`, the container entrypoint
```

The server owns transport, auth, and tool schemas. It owns no domain logic.
Every tool routes through the existing `Client`, so caching, quota accounting,
feature gating, and parameter validation apply identically whether a call
arrives over MCP or through the CLI. A bug fixed in the core is fixed for both.

### The cache volume needs no new code

`config.resolve_cache_path()` already resolves `CFBD_CACHE_DIR` from the
environment, falling back to a package-anchored default. Running with
`-v cfb-cache:/data -e CFBD_CACHE_DIR=/data` therefore works as-is. This is a
direct dividend of fixing the relative-cache-path bug: without it, every
container start would have begun with an empty cache and re-spent quota.

## Transport and auth

The server listens on `0.0.0.0:8756` **inside** the container. Exposure is
controlled at publish time, and the documented command binds to loopback:

```bash
docker run -d --name cfb-mcp \
  -p 127.0.0.1:8756:8756 \
  -e CFBD_API_KEY \
  -e CFB_MCP_TOKEN \
  -e CFBD_CACHE_DIR=/data \
  -v cfb-cache:/data \
  ajkuftic/cfb-mcp:stable
```

Auth is bearer-token middleware ahead of every request to the MCP endpoint,
including initialization. Exactly one path is exempt: `GET /health`, which
returns a bare liveness response and nothing else — no version, no tier, no
configuration, no indication of whether a token is even configured. It exists so
the container healthcheck does not need the token, and it is the only
unauthenticated surface. Rules:

- `CFB_MCP_TOKEN` unset or empty → the process exits non-zero at startup with a
  message naming the variable. It does not start unauthenticated.
- A token shorter than 32 characters → refuse likewise, so a placeholder like
  `changeme` cannot become production auth.
- Comparison uses `secrets.compare_digest`, not `==`, so a wrong token cannot be
  discovered a byte at a time by timing the response.
- The token and the API key never appear in a log line, an error body, or a
  stack trace.

The CFBD API key is supplied at runtime and never enters the image.
`.dockerignore` excludes `.env` so it cannot arrive through the build context
either.

## The eight tools

| Tool | Parameters | Returns |
|---|---|---|
| `team_season` | `team`, `year?` | sections, charts, notes |
| `matchup` | `team1`, `team2`, `year?` | sections, charts, notes |
| `recruiting_class` | `team`, `year?` | sections, charts, notes |
| `query` | `endpoint`, `params?` | raw endpoint payload |
| `estimate` | `calls[]` | total, cached, to_fetch, remaining, gated |
| `usage` | `days?` | tier, limit, used, remaining, reset, features |
| `list_endpoints` | `tag?` | endpoint paths with parameters and required flags |
| `resolve_team` | `name` | canonical school, conference, or suggestions |

Recipe tools resolve team names and default the season before declaring calls,
exactly as `cfbd report` does — an unresolved name fails loudly rather than
producing an empty report. `query` validates parameters against the generated
catalog and applies feature gating before spending anything.

The per-run call budget (`CFBD_MAX_CALLS`, default 25) applies to the three
recipe tools, which is where a single invocation can fan out. Exceeding it
returns an error naming the budget and the shortfall rather than spending
partway and stopping. `query` is a single call and is not budget-checked;
`estimate` spends nothing and is never blocked.

## Instructions

`instructions.md` ships inside the package and is returned in the server's
`initialize` response. It carries what `SKILL.md` carried:

- The division of labor — the server fetches, computes and renders charts; the
  model interprets and writes.
- Dry-run via `estimate` before any spend worth previewing.
- `notes` must be surfaced in any report; they are data-quality disclosures, not
  commentary.
- Budget discipline — one team is one call, a conference sweep is one per team.
- The data quirks worth knowing: postseason weeks restart at 1, `/draft/picks`
  keys the college by `school`, `/teams/matchup` returns an object and omits its
  advertised year span, `totalOpportunies` is misspelled upstream.

MCP Prompts are **out of scope** for this cycle. Client support is inconsistent,
and `instructions` covers the need.

## Retiring the skill

`skills/cfb-report/` and `scripts/install-skill.sh` move to
`archive/cfb-report-skill/`, with a README recording that the MCP server
superseded them and when.

`~/.claude/skills/cfb-report` is a symlink into the moved directory, so the move
would leave it dangling. The plan includes an uninstall step that removes both
that symlink and the `~/.local/bin/cfbd` link, run deliberately rather than left
for a future confusing failure.

The `cfbd` CLI itself stays. It is the local development interface, it is how
fixtures get captured, and the container does not replace it for that.

## Container

Multi-stage build on `python:3.12-slim`:

- Build stage installs the package and its dependencies into a virtualenv.
- Runtime stage copies only that virtualenv and the source, runs as a non-root
  user, and declares `/data` as the cache location.
- `HEALTHCHECK` polls the unauthenticated `GET /health` endpoint. This proves
  the HTTP server is accepting connections; it deliberately does not attempt an
  MCP handshake, which would require putting the bearer token into the
  healthcheck command and therefore into `docker inspect` output.
- The image carries OCI labels for source, revision, and version.

## CI and image publishing

GitHub Actions, triggered on push to `main` and on tags matching `v*`:

| Trigger | Tags pushed |
|---|---|
| Push to `main` | `:dev`, `:sha-<short>` |
| Tag `v0.2.0-beta.1` | `:beta`, `:0.2.0-beta.1`, `:sha-<short>` |
| Tag `v0.2.0` | `:stable`, `:0.2.0`, `:sha-<short>` |

Every build carries an immutable `:sha-<short>` tag, so any running container
can be pinned to exactly the code that produced it.

The workflow runs the test suite before building; a failing suite blocks the
push to Docker Hub. Builds use `docker/build-push-action` with buildx for
multi-arch and a registry layer cache.

**Requires two repository secrets the project owner must create:**
`DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` (an access token, not an account
password). CI cannot create these.

## Testing

Tool handlers are tested in-process against the MCP SDK's own client — no
container, no network, no API key — matching the discipline of the existing 217
tests. The default suite must continue to touch neither.

- Each of the eight tools: happy path against fixtures, and its failure mode.
- Auth: valid token passes; wrong token rejected; **missing token refuses to
  start**; short token refuses to start; comparison is constant-time.
- Layering: a test asserts no `cfbd_core` or `cfb_reports` module imports
  `cfb_mcp`.
- Instructions: a test asserts the packaged file is non-empty and reaches the
  initialize result, so it cannot silently fail to ship.
- One container smoke test, marked `live` alongside the existing opt-in tests:
  build the image, start it, complete an MCP handshake, confirm an unauthorized
  request is rejected.

## Risks

| Risk | Mitigation |
|---|---|
| Eight tool schemas in every conversation | Accepted deliberately. Schemas kept terse; descriptions carry no prose the instructions already cover. |
| MCP SDK churn — the spec is moving | Pin the SDK minor version; the adapter is thin enough to port. |
| A cache volume shared by concurrent containers | SQLite tolerates concurrent readers; the cache is write-rarely. Documented as one container per volume. |
| Docker Hub rate limits on pulls | Images are small and pulled rarely; the SHA tags make pinning cheap. |
| Token in a shell history or compose file | Documented as an env-file reference, and the compose example reads from the environment rather than inlining. |

## Out of scope

- MCP Prompts and Resources — `instructions` covers this cycle's need.
- Publishing to any registry other than Docker Hub.
- Hosting for anyone else; this is a single-user deployment.
- Replacing the `cfbd` CLI, which remains the local development interface.
