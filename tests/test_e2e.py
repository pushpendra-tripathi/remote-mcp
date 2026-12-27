"""End-to-end verification tests for the scaffolded project."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from remote_mcp.scaffold import build_context, scaffold_project, scaffold_vertical


def _python_files_compile(project_dir: Path) -> list[Path]:
    failed: list[Path] = []
    for py in project_dir.rglob("*.py"):
        result = subprocess.run(
            [sys.executable, "-m", "py_compile", str(py)],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            failed.append(py)
            print(result.stderr)
    return failed


def _install_venv(target: Path) -> Path:
    venv = target / ".venv"
    subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True, timeout=120)
    bin_dir = venv / ("Scripts" if os.name == "nt" else "bin")
    pip = str(bin_dir / "pip")
    subprocess.run([pip, "install", ".[dev]"], cwd=target, check=True, timeout=600)
    return bin_dir / ("python.exe" if os.name == "nt" else "python")


def test_scaffolded_project_compiles_and_passes_static_checks(tmp_path):
    target = tmp_path / "demo-mcp"
    scaffold_project(target, build_context("demo-mcp", "Demo MCP", github_owner="octocat"))
    scaffold_vertical(target, "search", kind="read")
    scaffold_vertical(target, "mutate", kind="write")

    assert _python_files_compile(target) == []
    assert (target / ".github" / "workflows" / "publish-mcp.yml").is_file()
    assert (target / "server.json").is_file()
    assert "io.github.octocat/demo-mcp" in (target / "server.json").read_text(encoding="utf-8")

    for cmd in (
        [sys.executable, str(target / "scripts" / "check_env.py"), str(target)],
        [
            sys.executable,
            str(target / "scripts" / "check_surface.py"),
            str(target),
            "--static-only",
        ],
    ):
        proc = subprocess.run(cmd, capture_output=True, text=True)
        assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.slow
def test_scaffolded_project_full_e2e_suite(tmp_path):
    """Non-editable wheel install + pytest + ruff + lint-imports + check_env + check_surface."""
    target = tmp_path / "demo-mcp"
    scaffold_project(target, build_context("demo-mcp", "Demo MCP"))
    scaffold_vertical(target, "search", kind="read")

    py = _install_venv(target)
    bin_dir = py.parent

    for cmd in (
        [str(py), "-m", "pytest", "tests/", "-v"],
        [str(py), "-m", "ruff", "check", "src", "tests", "scripts"],
        [str(bin_dir / "lint-imports")],
        [str(py), "scripts/check_env.py", "."],
        [str(py), "scripts/check_surface.py", "."],
        [str(py), "scripts/check_surface.py", ".", "--static-only"],
    ):
        proc = subprocess.run(
            cmd,
            cwd=target,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
        assert proc.returncode == 0, f"cmd={cmd}\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
