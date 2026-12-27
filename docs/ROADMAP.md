# Roadmap: remote-mcp (v2.x)

Status: active, 2026-12-27
Owner: @pushpendra-tripathi

## Shipped in v2.0.0

- **Stateless Streamable HTTP only (`/mcp`)** via FastMCP 4 (`--legacy-sse` and `AUTH_MODE=none` removed).
- **OAuth 2.1 Resource Server** (`introspect` RFC 7662 default, `jwt` JWKS + RFC 7519/8707, opt-in `passthrough`).
- **OAuth/IdP presets**: `--oauth generic|auth0|clerk|cognito|dot`.
- **OpenAPI & database generators** ported to co-located `src/<pkg>/<vertical>/` packages, auto-registered in `surface.jsonl` and `[tool.importlinter]`.
- **MCP Registry packaging**: `server.json` and `.github/workflows/publish-mcp.yml`.
- **Single environment warehouse** (`src/<pkg>/env.py`, including `DATABASE_URL` / `DB_*`) with production startup validation and fail-closed CORS.
- **Typed boundary contracts**: Pydantic inputs, Stripe-form `TypedDict` results, generated `outputSchema`, `structuredContent`, and `ToolError` (`isError: true`).
- **Write-verb safety rail** (`ALLOW_WRITES=false` default) and MCP `ToolAnnotations`.
- **Unified `remote-mcp doctor`** combining invariant checks (`check_env.py`, `check_surface.py`, `lint-imports`) and `sources.lock.json` drift checks.

## Next candidates (v2.x)

1. **Client compatibility matrix** — verified quirks for Claude.ai, Claude Desktop, Claude Code, ChatGPT, Cursor, Windsurf.
2. **Backend recipes** — curated verticals + mocks for common SaaS APIs.
3. **OAuth integration guides** — Auth0, Clerk, Cognito, and Django OAuth Toolkit walkthroughs.
4. **Rate-limiting & W3C `traceparent` propagation** — token-bucket middleware and MCP `_meta` trace extraction.
5. **Load test recipe** — k6/Locust script documenting stateless multi-worker throughput.

## Anti-goals

- Do **not** add a runtime dependency from generated projects to `remote-mcp`.
- Do **not** re-introduce legacy `/sse` or stateful session stickiness into the core template.
- Do **not** write runtime logs or durable state inside the disposable code tree.
- Do **not** bundle heavy web frameworks or agent-orchestration runtimes into the template.
