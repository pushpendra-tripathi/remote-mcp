from __future__ import annotations

import pytest
from typer.testing import CliRunner

from remote_mcp.cli import (
    _default_service_name,
    _validate_project_name,
    _validate_vertical_name,
    app,
)

runner = CliRunner()


def test_default_service_name_uppercases_mcp():
    assert _default_service_name("demo-mcp") == "Demo MCP"
    assert _default_service_name("acme-orders") == "Acme Orders"


def test_version_flag():
    from remote_mcp import __version__

    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output


@pytest.mark.parametrize("name", ["good", "my-project", "my-awesome-tool", "tool123", "abc-1"])
def test_validate_project_name_ok(name):
    assert _validate_project_name(name) == name


@pytest.mark.parametrize(
    "name",
    [
        "",
        " ",
        "a",
        "1starts-with-digit",
        "-leading-hyphen",
        "trailing-hyphen-",
        "double--hyphen",
        "UpperCase",
        "has_underscore",
        "has space",
        "has.dot",
        "x" * 100,
    ],
)
def test_validate_project_name_rejects(name):
    import typer as _typer

    with pytest.raises(_typer.BadParameter):
        _validate_project_name(name)


def test_validate_vertical_name_normalises_hyphen():
    assert _validate_vertical_name("my-tool") == "my_tool"


@pytest.mark.parametrize(
    "name", ["", "class", "lib", "server", "env", "errors", "templates", "1bad"]
)
def test_validate_vertical_name_rejects(name):
    import typer as _typer

    with pytest.raises(_typer.BadParameter):
        _validate_vertical_name(name)


def test_new_command_yes_with_flags(monkeypatch, tmp_path):
    calls = []

    def fake_scaffold(target_dir, context):
        calls.append((target_dir, context))

    monkeypatch.setattr("remote_mcp.cli.scaffold_project", fake_scaffold)
    result = runner.invoke(
        app,
        [
            "new",
            "my-project",
            "--yes",
            "--auth-mode",
            "jwt",
            "--oauth",
            "auth0",
            "--github-owner",
            "octocat",
            "--otel",
            "--into",
            str(tmp_path / "out"),
        ],
    )
    assert result.exit_code == 0, result.output
    ctx = calls[0][1]
    assert ctx["project_slug"] == "my_project"
    assert ctx["auth_mode"] == "jwt"
    assert ctx["oauth_preset"] == "auth0"
    assert ctx["github_owner"] == "octocat"
    assert ctx["otel"] is True


def test_new_command_rejects_removed_none_auth_mode(tmp_path):
    result = runner.invoke(
        app,
        ["new", "my-project", "--yes", "--auth-mode", "none", "--into", str(tmp_path / "out")],
    )
    assert result.exit_code == 2


def test_new_command_rejects_invalid_oauth_preset(tmp_path):
    result = runner.invoke(
        app,
        ["new", "my-project", "--yes", "--oauth", "unknown", "--into", str(tmp_path / "out")],
    )
    assert result.exit_code == 2


def test_add_vertical_and_doctor_commands(tmp_path):
    target = tmp_path / "demo-mcp"
    res_new = runner.invoke(app, ["new", "demo-mcp", "--yes", "--into", str(target)])
    assert res_new.exit_code == 0, res_new.output

    res_add = runner.invoke(
        app,
        ["add", "vertical", "billing", "--kind", "write", "-p", str(target)],
    )
    assert res_add.exit_code == 0, res_add.output
    assert (target / "src" / "demo_mcp" / "billing" / "api.py").is_file()

    # Duplicate vertical refused.
    res_dup = runner.invoke(
        app,
        ["add", "vertical", "billing", "--kind", "write", "-p", str(target)],
    )
    assert res_dup.exit_code == 1

    # Write vertical with read scope tier refused.
    res_bad = runner.invoke(
        app,
        ["add", "vertical", "danger", "--kind", "write", "--scope-tier", "read", "-p", str(target)],
    )
    assert res_bad.exit_code == 1

    res_doc = runner.invoke(app, ["doctor", "-p", str(target)])
    assert "PASS project-layout" in res_doc.output
    assert "PASS check_env.py" in res_doc.output
    assert "PASS check_surface.py (static)" in res_doc.output
