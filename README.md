# remote-mcp

One command to a production-ready remote MCP server — **stateless Streamable HTTP** (`/mcp`, spec `2026-07-28`), **OAuth 2.1 Resource Server** (RFC 9728 + RFC 7662 / JWKS + RFC 8707 + RFC 7519), **OpenAPI & database tool generators**, **live compliance probe (`doctor --url`)**, and **zero runtime lock-in**.

[![PyPI](https://img.shields.io/pypi/v/remote-mcp)](https://pypi.org/project/remote-mcp/)
[![Downloads](https://img.shields.io/pepy/dt/remote-mcp)](https://pepy.tech/projects/remote-mcp)
[![Python](https://img.shields.io/pypi/pyversions/remote-mcp)](https://pypi.org/project/remote-mcp/)
[![CI](https://github.com/pushpendra-tripathi/remote-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/pushpendra-tripathi/remote-mcp/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://github.com/pushpendra-tripathi/remote-mcp/blob/main/LICENSE)

---

Generated projects have **zero runtime dependency on `remote-mcp`** (only standard Python/MCP packages). Every line is yours to read, audit, and own.

## Why not just a 20-line FastMCP app?

FastMCP makes *hello world* trivial. The painful bugs show up when you deploy a remote MCP server for real users:

| Production failure mode | Naive FastMCP snippet | `remote-mcp` v2.0 |
|-------------------------|----------------------|-------------------|
| Unauthenticated `/mcp` or silent `AUTH_MODE=none` | Easy to ship open | Fail-closed `401` + RFC 9728 `WWW-Authenticate` (`503` if verifier down) |
| Token verification bugs across IdPs | Hand-rolled JWT or blind passthrough | RFC 7662 `introspect` default (SHA-256 hashed TTL-clamped cache), `jwt` (off-loop JWKS, `iss`/`aud`, `scope` & `scp`), opt-in `passthrough` |
| Duplicate side effects on `POST`/`DELETE` timeout | Blanket retry logic | Only `GET`/`PUT` retry; `POST`/`PATCH`/`DELETE`/`UPLOAD` never retry unless `idempotent=True` |
| Upstream secrets/stack traces leaked to LLM | `str(exc)` returned | Typed errors split `public_message` vs `internal_detail` (`ToolError`, `isError: true`) |
| LLM triggers destructive writes | Live on day one | `ALLOW_WRITES=false` default + `ToolAnnotations` derived from `surface.jsonl` |
| Code decays after tool #10 (or AI edits) | `os.getenv()` & imports sprawl | `check_env.py`, `check_surface.py`, and `import-linter` fail CI |
| OpenAPI/DB tools bypass safety | Raw `run_sql` or dump-all wrapper | Allowlisted parameterized SQL (atomic batch updates, exact `has_more`), `sources.lock.json` drift checks |
| Can't tell if a deployed server is spec-safe | Manual `curl` | `remote-mcp doctor --url https://mcp.example.com` (works on **any** remote MCP server) |

**When to use `remote-mcp`:** greenfield standalone remote MCP servers, API/database MCP gateways, teams that want enforceable guardrails without framework lock-in.  
**When *not* to use it:** if you already have a FastAPI/Django backend and only need to mount 1–2 tools inside it, mounting FastMCP directly is simpler.

## Install

```bash
uvx remote-mcp doctor --url https://your-mcp.example.com  # zero-install live compliance probe

pipx install remote-mcp              # core scaffolder
pipx install 'remote-mcp[openapi]'   # + OpenAPI 3.x tool generator
pipx install 'remote-mcp[db]'        # + live database schema generator
```

Also works with `pip install remote-mcp` and as a module: `python -m remote_mcp`.

## Quick start

```bash
remote-mcp new my-server --yes --auth-mode introspect --oauth dot
cd my-server
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp env.example .env
uvicorn asgi:application --reload --port 8001 --lifespan on
```

- **MCP endpoint:** `http://localhost:8001/mcp` (stateless Streamable HTTP, multi-worker safe)
- **Protected Resource Metadata (RFC 9728):** `http://localhost:8001/.well-known/oauth-protected-resource`
- **Health:** `http://localhost:8001/health`

## Commands

| Command | Purpose |
|---------|---------|
| `remote-mcp new <name>` | Scaffold a new stateless Streamable HTTP remote MCP server |
| `remote-mcp add vertical <name>` | Add a co-located vertical (`lib.py`, `api.py`, `mcp.py`), auto-registered in `surface.jsonl` and `[tool.importlinter]` |
| `remote-mcp add openapi <SPEC>` | Generate MCP verticals from an OpenAPI 3.x spec (`[openapi]` extra) |
| `remote-mcp add database <DSN>` | Generate read-only (and opt-in write) DB tools from a live schema (`[db]` extra) |
| `remote-mcp doctor` | Run project invariant checks (`check_env.py`, `check_surface.py`, `lint-imports`), `sources.lock.json` drift checks, or a live `--url` compliance probe |
| `remote-mcp --version` | Print version |

### `new` flags

| Flag | Default | Purpose |
|------|---------|---------|
| `--yes / -y` | `false` | Skip interactive prompts |
| `--service-name / -s` | derived | Human-readable service name |
| `--into PATH` | `./<name>` | Target directory |
| `--auth-mode` | `introspect` | `introspect` (RFC 7662 opaque tokens), `jwt` (JWKS + RFC 7519 `iss` / RFC 8707 `aud`), or `passthrough` (opt-in 2xx probe) |
| `--oauth` | `generic` | IdP env preset: `generic`, `auth0`, `clerk`, `cognito`, `dot` |
| `--github-owner` | placeholder | GitHub user/org for MCP Registry `server.json` |
| `--otel` | `false` | Include `opentelemetry-api` in dependencies |

### `add vertical` flags

| Flag | Default | Purpose |
|------|---------|---------|
| `--kind` | `read` | `read`, `write`, or `job` (writes/jobs gated off by default via `ALLOW_WRITES`) |
| `--scope-tier` | derived | `read`, `write`, or `admin` (write/job require `write` or `admin`) |
| `--project-dir / -p` | `.` | Target project directory |

### `add openapi` & `add database`

```bash
# OpenAPI 3.x spec (local file or URL)
remote-mcp add openapi ./openapi.yaml --tag orders --yes

# Live database schema (sqlite:/// | postgresql:// | mysql://)
remote-mcp add database "postgresql://user:pass@host/db" --include "orders,invoices" --yes

# Explicitly opt in to DB writes (still gated at runtime by ALLOW_WRITES=false)
remote-mcp add database "sqlite:///shop.db" --include orders --allow-write orders:insert --yes
```

Generated tools are auto-registered in `surface.jsonl` and `[tool.importlinter]` — no manual `mcp.mount(...)` edits needed. OpenAPI mutations (`POST`/`PUT`/`PATCH`/`DELETE`) and DB writes are classified as `kind: "write"` with `:write` scope and stay disabled until `ALLOW_WRITES=true`.

> **Security model:** API tools forward caller auth context; database tools execute with the server's `DATABASE_URL` credentials. Always run behind authenticated MCP access and keep table/column allowlists tight.

### `doctor` flags

Works both inside a generated project and standalone against **any** live remote MCP server:

```bash
# Probe any deployed server (stdlib-only — no local project required)
remote-mcp doctor --url https://mcp.example.com
```

```text
PASS health: HTTP 200 status=ok (0.1.0)
PASS rfc9728_metadata: resource=https://mcp.example.com/mcp scopes=2
PASS mcp_auth_fail_closed: HTTP 401 Bearer resource_metadata="https://mcp.example.com/.well-known/oauth-protected-resource"
PASS cors_origin_denied: HTTP 400, untrusted origin not allowed
```

| Flag | Purpose |
|------|---------|
| `--url URL` | Probe a live remote MCP server (`/health`, RFC 9728 metadata, fail-closed `401`, CORS) |
| `--refresh` | Re-fetch OpenAPI spec / re-introspect DB to detect live source drift |
| `--json` | Machine-readable output |
| `--strict` | Treat skipped checks (e.g. missing `lint-imports`) as failures |

## What you get

```text
my-server/
├── src/my_server/
│   ├── __init__.py          # Single load_repo_env() call (override=False)
│   ├── env.py               # Single environment warehouse (no os.environ anywhere else)
│   ├── errors.py            # Typed errors splitting public_message vs internal_detail
│   ├── surface.jsonl        # Single capability spec (kind, scope, layer, fn, mcp)
│   ├── lib/                 # Shared infra: auth, http_client, schema, surface, telemetry, tool_guard
│   ├── example/             # Co-located vertical: lib.py -> api.py -> mcp.py
│   ├── server/              # Starlette + FastMCP 4 shell (/mcp, /health, RFC 9728)
│   └── templates/index.html # Static landing page (packaged inside wheel)
├── scripts/
│   ├── check_env.py         # Stdlib-only AST check enforcing single environment warehouse
│   └── check_surface.py     # Validates surface.jsonl, scopes, tool registration & return types
├── .github/workflows/
│   └── publish-mcp.yml      # MCP Registry publish workflow
├── server.json              # MCP Registry metadata
├── tests/                   # Auth, env, retry safety, middleware, boundary conformance, telemetry
├── Dockerfile               # Multi-stage, non-root, stdout logs
├── docker-compose.yml       # Read-only root FS + tmpfs
├── fly.toml                 # Fly.io config
├── render.yaml              # Render Blueprint (tailored to selected --auth-mode)
├── mcp.json                 # Streamable HTTP MCP Inspector preset
├── asgi.py
├── env.example
└── pyproject.toml           # Hatchling, FastMCP 4, Ruff, import-linter
```

## Connecting & Debugging

**Claude Code:**
```bash
claude mcp add my-server --transport http https://mcp.example.com/mcp
```

**MCP Inspector:**
```bash
MCP_BEARER_TOKEN=<token> npx @modelcontextprotocol/inspector --config ./mcp.json
```

**Docker:**
```bash
docker build -t my-server .
docker run --rm -p 8001:8001 --env-file .env --read-only --tmpfs /tmp my-server
```

## Core engineering principles (v2.0.0)

- **Stateless Streamable HTTP only (`/mcp`)** — legacy SSE removed; safe behind load balancers with `WORKERS=2+`.
- **Fail-closed defaults** — missing/invalid tokens return `401` with RFC 9728 `WWW-Authenticate: Bearer resource_metadata="..."`; unconfigured/unreachable verifier returns `503`; empty `ALLOWED_ORIGINS` denies cross-origin requests; write/job tools refuse until `ALLOW_WRITES=true`.
- **No blind token passthrough by default** — `introspect` (RFC 7662 opaque tokens) is default, `jwt` (JWKS + RFC 7519 `iss` + RFC 8707 `aud`) is built in, and `passthrough` is explicit opt-in behind a strict 2xx probe.
- **Parse at the boundary; declare what crosses it** — Pydantic records parse inputs at the door; `api.py` returns Stripe-form `TypedDict` results; `outputSchema` and `structuredContent` are generated automatically; errors raise `ToolError` (`isError: true`) without leaking upstream bodies.
- **Rigor proportional to reversal cost** — `GET` and `PUT` retry transient failures; non-idempotent `POST`/`PATCH`/`DELETE`/`UPLOAD` never retry unless `idempotent=True`.
- **Single source of truth** — `surface.jsonl` declares every capability and feeds default RFC 9728 `scopes_supported`; `env.py` holds every env var (including `DATABASE_URL` / `DB_*`); `/health` reads package metadata.
- **Disposable code tree** — logs and structured JSON telemetry go to `stdout`; zero files written inside `/app`.
- **Deterministic enforcement** — `import-linter`, `scripts/check_env.py`, and `scripts/check_surface.py` ship inside every generated repo.

## Verification gates (inside a generated project)

```bash
pytest
ruff check src tests scripts
lint-imports
python scripts/check_env.py
python scripts/check_surface.py
```

## Breaking changes from v1.0.0

- Legacy `--legacy-sse` / `/sse` and `AUTH_MODE=none` removed; default `--auth-mode` is now `introspect`.
- RFC 8414 Authorization Server metadata serving removed from the MCP Resource Server (now RFC 9728 only).
- Flat `src/` layout replaced by `src/<pkg>/<vertical>/{lib,api,mcp}.py`, `src/<pkg>/env.py`, `src/<pkg>/surface.jsonl`, `src/<pkg>/server/`, and `src/<pkg>/templates/`.
- `remote-mcp add tool` replaced by `remote-mcp add vertical`; `add openapi` and `add database` now emit co-located verticals auto-registered in `surface.jsonl` and `[tool.importlinter]`.
- `fastmcp>=4.0,<5` replaces `fastmcp>=3.0`.

## Requirements

- Python ≥ 3.10.
- Generated projects require Python ≥ 3.10 and `fastmcp>=4.0,<5`.

## Links

- [Website](https://pushpendra-tripathi.github.io/remote-mcp/)
- [Changelog](https://github.com/pushpendra-tripathi/remote-mcp/blob/main/CHANGELOG.md)
- [Security Policy](https://github.com/pushpendra-tripathi/remote-mcp/blob/main/SECURITY.md)
- [Contributing](https://github.com/pushpendra-tripathi/remote-mcp/blob/main/CONTRIBUTING.md)
- [Issues](https://github.com/pushpendra-tripathi/remote-mcp/issues)

## License

MIT — see [LICENSE](https://github.com/pushpendra-tripathi/remote-mcp/blob/main/LICENSE).
