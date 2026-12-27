"""Auth modes and OAuth/IdP presets — single home for scaffold defaults."""

from __future__ import annotations

from dataclasses import dataclass

AUTH_MODES: tuple[str, ...] = ("introspect", "jwt", "passthrough")
OAUTH_PRESETS: tuple[str, ...] = ("generic", "auth0", "clerk", "cognito", "dot")
TOOL_KINDS: tuple[str, ...] = ("read", "write", "job")
SCOPE_TIERS: tuple[str, ...] = ("read", "write", "admin")


@dataclass(frozen=True)
class OAuthPreset:
    """Default environment hints for a given Authorization Server."""

    name: str
    issuer_example: str
    introspection_url_example: str
    jwks_url_example: str
    notes: str


_PRESETS: dict[str, OAuthPreset] = {
    "generic": OAuthPreset(
        name="generic",
        issuer_example="https://auth.example.com",
        introspection_url_example="https://auth.example.com/oauth/introspect",
        jwks_url_example="https://auth.example.com/.well-known/jwks.json",
        notes="Configure AUTH_ISSUER_URL and either AUTH_INTROSPECTION_URL or AUTH_JWKS_URL.",
    ),
    "auth0": OAuthPreset(
        name="auth0",
        issuer_example="https://YOUR_TENANT.us.auth0.com",
        introspection_url_example="https://YOUR_TENANT.us.auth0.com/oauth/introspect",
        jwks_url_example="https://YOUR_TENANT.us.auth0.com/.well-known/jwks.json",
        notes="Set API Audience in Auth0 to match MCP_PUBLIC_URL (RFC 8707).",
    ),
    "clerk": OAuthPreset(
        name="clerk",
        issuer_example="https://YOUR_DOMAIN.clerk.accounts.dev",
        introspection_url_example="https://YOUR_DOMAIN.clerk.accounts.dev/oauth/token_info",
        jwks_url_example="https://YOUR_DOMAIN.clerk.accounts.dev/.well-known/jwks.json",
        notes="Configure an OAuth application with resource URI matching MCP_PUBLIC_URL.",
    ),
    "cognito": OAuthPreset(
        name="cognito",
        issuer_example="https://cognito-idp.REGION.amazonaws.com/USER_POOL_ID",
        introspection_url_example="https://YOUR_DOMAIN.auth.REGION.amazoncognito.com/oauth2/token_info",
        jwks_url_example="https://cognito-idp.REGION.amazonaws.com/USER_POOL_ID/.well-known/jwks.json",
        notes="Define custom resource server scopes matching <pkg>:<vertical>:<tier>.",
    ),
    "dot": OAuthPreset(
        name="dot",
        issuer_example="https://api.example.com",
        introspection_url_example="https://api.example.com/o/introspect/",
        jwks_url_example="https://api.example.com/o/.well-known/jwks.json",
        notes="Create a confidential introspection client with introspection scope.",
    ),
}


def get_oauth_preset(name: str) -> OAuthPreset:
    """Return an OAuthPreset by name; raises ValueError for unknown names."""
    key = name.strip().lower()
    if key not in _PRESETS:
        valid = ", ".join(OAUTH_PRESETS)
        raise ValueError(f"Unknown OAuth preset {name!r}. Valid presets: {valid}")
    return _PRESETS[key]
