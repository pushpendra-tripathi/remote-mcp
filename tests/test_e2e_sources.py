"""End-to-end: new project + openapi + database sources, then unified doctor."""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from remote_mcp.cli import app
from tests.test_e2e import _install_venv

runner = CliRunner()
FIXTURE = Path(__file__).parent / "fixtures" / "petstore.json"


def test_full_source_flow(tmp_path):
    proj = tmp_path / "acme"
    result = runner.invoke(app, ["new", "acme", "--yes", "--into", str(proj)])
    assert result.exit_code == 0, result.output

    result = runner.invoke(
        app, ["add", "openapi", str(FIXTURE), "-p", str(proj), "--tag", "pets", "-y"]
    )
    assert result.exit_code == 0, result.output

    db = tmp_path / "shop.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, customer TEXT NOT NULL)")
    conn.close()
    result = runner.invoke(
        app, ["add", "database", f"sqlite:///{db}", "-p", str(proj), "--include", "*", "-y"]
    )
    assert result.exit_code == 0, result.output

    hits = [
        p for p in (proj / "src").rglob("*.py") if "remote_mcp" in p.read_text(encoding="utf-8")
    ]
    assert hits == []

    # Static checks + clean manifest -> PASS (exit 0)
    doc = runner.invoke(app, ["doctor", "-p", str(proj)])
    assert doc.exit_code == 0, doc.output
    assert "PASS check_env.py" in doc.output
    assert "PASS check_surface.py (static)" in doc.output

    # Modify a generated file -> drift detected -> exit 1
    target = proj / "src" / "acme" / "db" / "mcp.py"
    target.write_text(target.read_text(encoding="utf-8") + "\n# local edit\n", encoding="utf-8")
    drift = runner.invoke(app, ["doctor", "-p", str(proj)])
    assert drift.exit_code == 1
    assert "mcp.py" in drift.output

    for p in (proj / "src").rglob("*.py"):
        subprocess.run([sys.executable, "-m", "py_compile", str(p)], check=True)


@pytest.mark.slow
@pytest.mark.timeout(600)
def test_full_source_flow_generated_suite_passes(tmp_path):
    """Full E2E: scaffold + openapi + database + non-editable install + tests + checks."""
    proj = tmp_path / "acme"
    assert runner.invoke(app, ["new", "acme", "--yes", "--into", str(proj)]).exit_code == 0
    assert (
        runner.invoke(
            app, ["add", "openapi", str(FIXTURE), "-p", str(proj), "--tag", "pets", "-y"]
        ).exit_code
        == 0
    )

    db = tmp_path / "shop.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, customer TEXT NOT NULL)")
    conn.close()
    assert (
        runner.invoke(
            app, ["add", "database", f"sqlite:///{db}", "-p", str(proj), "--include", "*", "-y"]
        ).exit_code
        == 0
    )

    py = _install_venv(proj)
    pip = py.parent / ("pip.exe" if sys.platform == "win32" else "pip")
    subprocess.run([str(pip), "install", "aiosqlite"], check=True, timeout=120)

    for cmd in (
        [str(py), "-m", "pytest", "tests/", "-v"],
        [str(py.parent / "lint-imports")],
        [str(py), "scripts/check_env.py", "."],
        [str(py), "scripts/check_surface.py", "."],
    ):
        proc = subprocess.run(
            cmd,
            cwd=proj,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
        assert proc.returncode == 0, f"cmd={cmd}\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
