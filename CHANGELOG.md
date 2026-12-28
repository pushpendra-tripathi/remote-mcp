# Changelog

All notable changes to this project are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
this project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.0.0] — 2026-12-28

Clean-break redesign on top of v1.0.0 aligning `remote-mcp` with late-2026 MCP standards (`2026-07-28`, FastMCP 4) and explicit engineering principles: fail-closed defaults, single source of truth, acyclic layered architecture, parse at the boundary, rigor proportional to reversal cost, single environment warehouse, disposable code tree, and deterministic enforcement.

### Breaking Changes
- Switched transport exclusively to **stateless Streamable HTTP** (`/mcp`); removed `--legacy-sse` / `/sse` and `AUTH_MODE=none`.
- Replaced flat `src/` layout with `src/<pkg>/<vertical>/{lib,api,mcp}.py`, `src/<pkg>/env.py`, `src/<pkg>/surface.jsonl`, `src/<pkg>/server/`, and wheel-packaged `src/<pkg>/templates/`.
- Replaced `remote-mcp add tool` with `remote-mcp add vertical`.
- Ported `remote-mcp add openapi` and `remote-mcp add database` to emit co-located verticals auto-registered in `surface.jsonl` and `[tool.importlinter]` (no manual `mcp.mount` edits).
- Upgraded generated dependency floor to `fastmcp>=4.0,<5`.
- Removed RFC 8414 Authorization Server discovery serving from MCP Resource Server (now RFC 9728 Protected Resource Metadata only).
- Default auth mode changed to `introspect` (RFC 7662 opaque tokens, fail-closed); `passthrough` is explicit opt-in behind a strict 2xx probe.
- Empty `ALLOWED_ORIGINS` now denies cross-origin requests across code, `env.example`, `fly.toml`, and `render.yaml`.
- Removed rotating log files inside `/app/logs`; app logs and JSON telemetry emit to `stdout`.

### Added
- `remote-mcp doctor --url <URL>`: stdlib-only live remote MCP compliance probe checking `/health`, RFC 9728 Protected Resource Metadata, fail-closed unauthenticated `401` + `WWW-Authenticate`, and CORS origin denial (works against any remote MCP server without a local project).
- Unified `remote-mcp doctor [--url] [--refresh] [--json] [--strict]`: runs project invariant checks (`check_env.py`, `check_surface.py`, `lint-imports`) and `sources.lock.json` drift checks when present.
- `api.py` cut vertices emitted by both OpenAPI and database generators (OpenAPI delegates all HTTP calls to `lib.http_client` for retry safety, `429` mapping, and `DELETE` JSON bodies; database exposes allowlisted operations returning Stripe-form dicts with exact `has_more` via `limit + 1` fetch).
- `--oauth generic|auth0|clerk|cognito|dot` and `--otel` flags on `remote-mcp new` (retaining `--github-owner`, `server.json`, and `.github/workflows/publish-mcp.yml`).
- Mode-aware `render.yaml` env vars tailored to `--auth-mode`.
- `src/<pkg>/lib/surface.py`: cached stdlib-only `surface.jsonl` loader and O(1) lookup index.
- `scripts/check_env.py` (stdlib-only AST check) and `scripts/check_surface.py` (static + import verification with `--static-only`).
- `[tool.importlinter]` contracts in both `remote-mcp` and generated projects.
- Typed boundary contracts: Pydantic input records, Stripe-form `TypedDict` results, generated `outputSchema`, `ToolResult(content, structured_content)`, and `ToolError` (`isError: true`).
- Write-verb safety rail (`ALLOW_WRITES=false` default) and MCP `ToolAnnotations` derived from `surface.jsonl` `kind` (including generated OpenAPI mutations and DB writes).
- `DATABASE_URL`, `DB_MAX_ROWS`, and `DB_STATEMENT_TIMEOUT_MS` consolidated into `src/<pkg>/env.py`.
- Default RFC 9728 `scopes_supported` derived automatically from unique scopes in `surface.jsonl`.

### Fixed
- Wheel-packaged `templates/index.html` and `README.md` in `Dockerfile` / `.dockerignore` (fixes non-editable and Docker builds).
- `WWW-Authenticate` `resource_metadata` origin parsing uses `urllib.parse.urlsplit` (fixes hostnames containing `mcp`).
- `JWTVerifier` caches `PyJWKClient` per URL, runs fetches off the event loop via `asyncio.to_thread`, and returns `503` (not `401`) on JWKS outages.
- `_TokenCache` keys on namespace + SHA-256 digest instead of raw bearer tokens.
- `scaffold_vertical`, `add openapi`, and `add database` reuse `stage_and_write` for atomic rollback across generated files, `surface.jsonl`, and `pyproject.toml`.
- `env.validate()` enforces `MCP_PUBLIC_URL` in production and validates `passthrough` requirements.
- `app.run()` disables auto-reload when `ENV=production`.
- `RequireAuthMiddleware` uses `app.state.http_client` and fails closed (`503`) if lifespan didn't run; `TelemetryMiddleware` now observes `401`/`403`.
- Non-idempotent HTTP mutations (`POST`/`PATCH`/`DELETE`/`UPLOAD`) no longer retry by default; upstream error bodies never leak to MCP clients.
- `hash_token()` never falls back to unsalted SHA-256.
- `/health` reads version from package metadata and avoids duplicating `"MCP"` when `service_name` already ends with `MCP`.
- `check_env.py` detects `from os import ...`, aliased `os`, `environb`, and `import dotenv`.
- `api_post`, `api_put`, `api_patch`, and `api_delete` now accept and forward `params=query` for OpenAPI operations with query parameters on non-GET methods.
- Database writes return real affected row counts (`cursor.rowcount` / status tag / `affected`); `update_<table>_by_<pk>` executes multi-column updates atomically via `run_write_batch` and reports the affected row count (`1`, not `num_columns`).
- `JWTVerifier` extracts scopes from either `scope` (space-separated string) or `scp` (list or string) for compatibility with Auth0, Entra/Azure, Okta, and Keycloak tokens.
- `add openapi` and `add database` prune stale `surface.jsonl` rows on regeneration and skip rewriting `sources.lock.json` when unchanged.
- `env.validate()` validates `DB_MAX_ROWS` and `DB_STATEMENT_TIMEOUT_MS`; `_TokenCache.set()` purges expired entries before FIFO eviction; `check_surface.py` caches AST tool scans; `telemetry.py` tracks redirected `sys.stdout`.
- Fixed RFC 9207 misattribution (JWT `iss` validation is RFC 7519).

## [1.0.0] — 2026-06
- Previous release on `main` (see git history).
