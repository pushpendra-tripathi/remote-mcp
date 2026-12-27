from __future__ import annotations

import json

import pytest

from remote_mcp.scaffold import build_context, scaffold_project, scaffold_vertical


def _read(path):
    return path.read_text(encoding="utf-8")


def test_scaffold_produces_v2_layout(tmp_path):
    ctx = build_context("my-project", "My Project")
    target = tmp_path / "my-project"
    scaffold_project(target, ctx)

    # Package tree
    pkg = target / "src" / "my_project"
    assert (pkg / "__init__.py").is_file()
    assert (pkg / "env.py").is_file()
    assert (pkg / "errors.py").is_file()
    assert (pkg / "surface.jsonl").is_file()
    assert not (pkg / "env").exists()

    # Shared lib
    for mod in (
        "auth.py",
        "http_client.py",
        "schema.py",
        "surface.py",
        "telemetry.py",
        "tool_guard.py",
    ):
        assert (pkg / "lib" / mod).is_file()

    # Packaged template inside src/<pkg>/templates (works in wheel installs)
    assert (pkg / "templates" / "index.html").is_file()

    # Vertical
    for mod in ("__init__.py", "lib.py", "api.py", "mcp.py"):
        assert (pkg / "example" / mod).is_file()

    # Server shell
    for mod in ("app.py", "lifespan.py", "middleware.py", "views.py"):
        assert (pkg / "server" / mod).is_file()

    # Scripts, dotfiles, root files
    assert (target / "scripts" / "check_env.py").is_file()
    assert (target / "scripts" / "check_surface.py").is_file()
    assert (target / ".gitignore").is_file()
    assert (target / ".dockerignore").is_file()
    assert (target / "asgi.py").is_file()
    assert (target / "mcp.json").is_file()

    # No unrendered .j2 or __pkg__ artifacts remain
    assert list(target.rglob("*.j2")) == []
    assert list(target.rglob("__pkg__")) == []


def test_scaffold_substitutions_and_no_sse_legacy(tmp_path):
    ctx = build_context(
        "my-project", "My Project", auth_mode="jwt", oauth_preset="auth0", otel=True
    )
    target = tmp_path / "my-project"
    scaffold_project(target, ctx)

    pyproject = _read(target / "pyproject.toml")
    assert 'name = "my-project"' in pyproject
    assert "fastmcp>=4.0,<5" in pyproject
    assert "pyjwt[crypto]" in pyproject
    assert "opentelemetry-api" in pyproject
    assert "[tool.importlinter]" in pyproject

    env_example = _read(target / "env.example")
    assert "AUTH_MODE=jwt" in env_example
    assert "auth0.com" in env_example
    assert "/sse" not in env_example

    mcp_json = json.loads(_read(target / "mcp.json"))
    assert mcp_json["mcpServers"]["my-project"]["type"] == "http"
    assert mcp_json["mcpServers"]["my-project"]["url"].endswith("/mcp")

    app_py = _read(target / "src" / "my_project" / "server" / "app.py")
    assert 'MCP_PATH = "/mcp"' in app_py
    assert "stateless_http=True" in app_py
    assert "/sse" not in app_py

    errors_py = _read(target / "src" / "my_project" / "errors.py")
    assert "class MyProjectError" in errors_py
    assert "MY_PROJECT_ERROR" in errors_py


def test_scaffold_vertical_registers_surface_and_importlinter(tmp_path):
    ctx = build_context("demo-app", "Demo App")
    target = tmp_path / "demo-app"
    scaffold_project(target, ctx)

    vertical_dir = scaffold_vertical(target, "search", kind="read")
    assert vertical_dir == target / "src" / "demo_app" / "search"

    surface_lines = [
        json.loads(line)
        for line in _read(target / "src" / "demo_app" / "surface.jsonl").splitlines()
        if line.strip()
    ]
    names = {row["mcp"] for row in surface_lines}
    assert names == {"echo", "search"}

    pyproject = _read(target / "pyproject.toml")
    assert '"demo_app.search"' in pyproject
    # Verify vertical registered in BOTH containers and forbidden_modules contracts.
    assert pyproject.count('"demo_app.search"') == 2

    # Ensure unrendered <vertical> placeholder is gone.
    init_py = _read(vertical_dir / "__init__.py")
    assert "search vertical" in init_py
    assert "<vertical>" not in init_py

    # Verify render.yaml reflects auth_mode for jwt and passthrough scaffolds.
    jwt_dir = tmp_path / "jwt-app"
    scaffold_project(jwt_dir, build_context("jwt-app", "JWT App", auth_mode="jwt"))
    render_jwt = _read(jwt_dir / "render.yaml")
    assert "AUTH_JWKS_URL" in render_jwt
    assert "AUTH_INTROSPECTION_URL" not in render_jwt

    pt_dir = tmp_path / "pt-app"
    scaffold_project(pt_dir, build_context("pt-app", "PT App", auth_mode="passthrough"))
    render_pt = _read(pt_dir / "render.yaml")
    assert "AUTH_PASSTHROUGH_SCOPES" in render_pt
    assert "AUTH_INTROSPECTION_URL" not in render_pt


def test_scaffold_non_empty_dir_raises(tmp_path):
    existing = tmp_path / "existing"
    existing.mkdir()
    (existing / "untouchable.txt").write_text("keep", encoding="utf-8")

    with pytest.raises(FileExistsError):
        scaffold_project(existing, build_context("my-project", "My Project"))

    assert _read(existing / "untouchable.txt") == "keep"


def test_scaffold_empty_dir_succeeds(tmp_path):
    target = tmp_path / "empty"
    target.mkdir()
    scaffold_project(target, build_context("my-project", "My Project"))
    assert (target / "src" / "my_project" / "surface.jsonl").is_file()
