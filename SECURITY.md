# Security Policy

## Supported Versions

Only the latest major release (`2.x`) is supported.

## Reporting a Vulnerability

**Do not open a public GitHub issue for security reports.**

Email the maintainer with:
- Description of the vulnerability
- Reproduction steps / proof-of-concept
- Affected version(s)
- Impact assessment

## Threat model for generated projects (v2.0.0)

Generated servers act as **OAuth 2.1 Resource Servers**, closed by default:

- **Unauthenticated / invalid / unreachable auth**: `RequireAuthMiddleware` returns `401` (with RFC 9728 `WWW-Authenticate: Bearer resource_metadata="..."`) for missing/invalid tokens and `503` when the verifier is unconfigured or unreachable.
- **Per-tool authorization**: Every tool (including OpenAPI and database-generated tools) must exist in `surface.jsonl` with an explicit `<pkg>:<group>:<tier>` scope. Missing scope fails closed with `ToolError` (`isError: true`).
- **Write-verb safety rail**: Tools marked `write` or `job` (including mutating OpenAPI operations and allowlisted DB `insert`/`update`) refuse unless `ALLOW_WRITES=true`.
- **No upstream error leakage**: `errors.py` separates `public_message` (returned to clients) from `internal_detail` (logged only).
- **Unsafe retries blocked**: `POST`, `PATCH`, `DELETE`, and `UPLOAD` do not retry by default.
- **CORS fail-closed**: Empty `ALLOWED_ORIGINS` denies all cross-origin requests.
- **Token anonymization**: `hash_token` uses HMAC-SHA256 with `TELEMETRY_HASH_SALT` and never falls back to unsalted SHA-256.
- **Production startup gate**: `env.validate()` fails closed under `ENV=production` if `MCP_PUBLIC_URL`, auth config, or `TELEMETRY_HASH_SALT` is missing.
