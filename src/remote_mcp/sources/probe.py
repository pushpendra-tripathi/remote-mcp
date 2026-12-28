"""Stdlib-only live remote MCP server compliance probe (RFC 9728, fail-closed auth, CORS)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlsplit

_INIT_BODY = json.dumps(
    {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2026-07-28",
            "capabilities": {},
            "clientInfo": {"name": "remote-mcp-doctor", "version": "1"},
        },
    }
).encode("utf-8")


@dataclass(frozen=True)
class ProbeCheck:
    """Result of one live HTTP compliance check."""

    name: str
    status: str  # "PASS" | "FAIL"
    detail: str


def _request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    data: bytes | None = None,
    timeout: float = 10.0,
) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as exc:
        body = exc.read() if exc.fp is not None else b""
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, body


def _normalize_base_url(raw_url: str) -> str:
    url = raw_url.strip().rstrip("/")
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Expected http(s):// URL, got {raw_url!r}.")
    if parsed.path.endswith("/mcp"):
        url = url[:-4].rstrip("/")
    return url


def _check_health(base: str, timeout: float) -> ProbeCheck:
    try:
        status, _, body = _request(f"{base}/health", timeout=timeout)
    except OSError as exc:
        return ProbeCheck("health", "FAIL", f"unreachable: {exc}")
    if status != 200:
        return ProbeCheck("health", "FAIL", f"expected HTTP 200, got {status}")
    try:
        payload = json.loads(body.decode("utf-8"))
    except ValueError:
        return ProbeCheck("health", "FAIL", "response is not valid JSON")
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        return ProbeCheck("health", "FAIL", f"expected status='ok', got {payload!r}")
    return ProbeCheck("health", "PASS", f"HTTP 200 status=ok ({payload.get('version', 'unknown')})")


def _check_prm(base: str, timeout: float) -> ProbeCheck:
    try:
        status, _, body = _request(f"{base}/.well-known/oauth-protected-resource", timeout=timeout)
    except OSError as exc:
        return ProbeCheck("rfc9728_metadata", "FAIL", f"unreachable: {exc}")
    if status != 200:
        return ProbeCheck("rfc9728_metadata", "FAIL", f"expected HTTP 200, got {status}")
    try:
        payload = json.loads(body.decode("utf-8"))
    except ValueError:
        return ProbeCheck("rfc9728_metadata", "FAIL", "response is not valid JSON")
    if not isinstance(payload, dict):
        return ProbeCheck("rfc9728_metadata", "FAIL", "expected JSON object")
    missing = [
        key
        for key in ("resource", "authorization_servers", "scopes_supported")
        if key not in payload
    ]
    if missing:
        return ProbeCheck("rfc9728_metadata", "FAIL", f"missing fields: {', '.join(missing)}")
    if not isinstance(payload["resource"], str) or not payload["resource"]:
        return ProbeCheck("rfc9728_metadata", "FAIL", "'resource' must be a non-empty string")
    if (
        not isinstance(payload["authorization_servers"], list)
        or not payload["authorization_servers"]
    ):
        return ProbeCheck(
            "rfc9728_metadata", "FAIL", "'authorization_servers' must be a non-empty list"
        )
    if not isinstance(payload["scopes_supported"], list):
        return ProbeCheck("rfc9728_metadata", "FAIL", "'scopes_supported' must be a list")
    return ProbeCheck(
        "rfc9728_metadata",
        "PASS",
        f"resource={payload['resource']} scopes={len(payload['scopes_supported'])}",
    )


def _check_unauth_fail_closed(base: str, mcp_path: str, timeout: float) -> ProbeCheck:
    try:
        status, headers, _ = _request(
            f"{base}{mcp_path}",
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
            data=_INIT_BODY,
            timeout=timeout,
        )
    except OSError as exc:
        return ProbeCheck("mcp_auth_fail_closed", "FAIL", f"unreachable: {exc}")
    if status != 401:
        return ProbeCheck(
            "mcp_auth_fail_closed",
            "FAIL",
            f"expected HTTP 401 without Bearer token, got {status}",
        )
    www_auth = headers.get("www-authenticate", "")
    if "bearer" not in www_auth.lower() or "resource_metadata=" not in www_auth.lower():
        return ProbeCheck(
            "mcp_auth_fail_closed",
            "FAIL",
            f"401 missing RFC 9728 WWW-Authenticate resource_metadata header (got {www_auth!r})",
        )
    return ProbeCheck("mcp_auth_fail_closed", "PASS", f"HTTP 401 {www_auth}")


def _check_cors(base: str, mcp_path: str, timeout: float) -> ProbeCheck:
    untrusted = "https://untrusted.example"
    try:
        status, headers, _ = _request(
            f"{base}{mcp_path}",
            method="OPTIONS",
            headers={
                "Origin": untrusted,
                "Access-Control-Request-Method": "POST",
            },
            timeout=timeout,
        )
    except OSError as exc:
        return ProbeCheck("cors_origin_denied", "FAIL", f"unreachable: {exc}")
    acao = headers.get("access-control-allow-origin", "").strip()
    if acao == "*" or acao == untrusted:
        return ProbeCheck(
            "cors_origin_denied",
            "FAIL",
            f"untrusted origin allowed (Access-Control-Allow-Origin: {acao!r})",
        )
    return ProbeCheck("cors_origin_denied", "PASS", f"HTTP {status}, untrusted origin not allowed")


def probe_remote_server(
    base_url: str,
    *,
    mcp_path: str = "/mcp",
    timeout: float = 10.0,
) -> list[ProbeCheck]:
    """Run live compliance checks against a running remote MCP server."""
    base = _normalize_base_url(base_url)
    path = mcp_path if mcp_path.startswith("/") else f"/{mcp_path}"
    return [
        _check_health(base, timeout),
        _check_prm(base, timeout),
        _check_unauth_fail_closed(base, path, timeout),
        _check_cors(base, path, timeout),
    ]
