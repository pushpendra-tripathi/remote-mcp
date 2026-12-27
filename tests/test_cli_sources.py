import json
import sqlite3
from pathlib import Path

from typer.testing import CliRunner

from remote_mcp.cli import app

runner = CliRunner()
FIXTURE = Path(__file__).parent / "fixtures" / "petstore.json"


def make_project(tmp_path: Path) -> Path:
    proj = tmp_path / "acme"
    res = runner.invoke(app, ["new", "acme", "--yes", "--into", str(proj)])
    assert res.exit_code == 0, res.output
    return proj


def test_add_openapi_generates_files_surface_and_manifest(tmp_path):
    proj = make_project(tmp_path)
    result = runner.invoke(
        app,
        ["add", "openapi", str(FIXTURE), "-p", str(proj), "--tag", "pets", "-y"],
        env={"COLUMNS": "200"},
    )
    assert result.exit_code == 0, result.output
    assert (proj / "src/acme/petstore_pets/mcp.py").exists()
    assert (proj / "tests/tools/test_petstore_pets.py").exists()
    manifest = json.loads((proj / "sources.lock.json").read_text(encoding="utf-8"))
    entry = manifest["sources"][0]
    assert entry["kind"] == "openapi" and entry["name"] == "petstore"
    assert sorted(entry["selected"]) == ["createPet", "getPetById", "listPets"]
    assert all(len(f["sha256"]) == 64 for f in entry["generated_files"])
    surface = (proj / "src/acme/surface.jsonl").read_text(encoding="utf-8")
    assert '"petstore_pets.list_pets"' in surface
    assert '"acme.petstore_pets"' in (proj / "pyproject.toml").read_text(encoding="utf-8")


def test_add_openapi_yes_without_selectors_fails(tmp_path):
    proj = make_project(tmp_path)
    result = runner.invoke(
        app, ["add", "openapi", str(FIXTURE), "-p", str(proj), "-y"], env={"COLUMNS": "200"}
    )
    assert result.exit_code == 1
    assert "--include or --tag" in result.output


def test_add_openapi_outside_project_fails(tmp_path):
    result = runner.invoke(
        app,
        ["add", "openapi", str(FIXTURE), "-p", str(tmp_path), "--tag", "pets", "-y"],
        env={"COLUMNS": "200"},
    )
    assert result.exit_code == 1


def test_add_openapi_rerun_is_unchanged(tmp_path):
    proj = make_project(tmp_path)
    args = ["add", "openapi", str(FIXTURE), "-p", str(proj), "--tag", "pets", "-y"]
    assert runner.invoke(app, args, env={"COLUMNS": "200"}).exit_code == 0
    second = runner.invoke(app, args, env={"COLUMNS": "200"})
    assert second.exit_code == 0
    assert "unchanged" in second.output and "changed" not in second.output.replace("unchanged", "")


def test_corrupt_manifest_leaves_no_files(tmp_path):
    proj = make_project(tmp_path)
    (proj / "sources.lock.json").write_text("{not json", encoding="utf-8")
    result = runner.invoke(
        app,
        ["add", "openapi", str(FIXTURE), "-p", str(proj), "--tag", "pets", "-y"],
        env={"COLUMNS": "200"},
    )
    assert result.exit_code == 2, result.output
    assert not (proj / "src/acme/petstore_pets").exists()


def test_unusable_spec_title_exits_1(tmp_path):
    proj = make_project(tmp_path)
    spec = json.loads(FIXTURE.read_text(encoding="utf-8"))
    spec["info"]["title"] = "!!!"
    bad_spec = tmp_path / "bad.json"
    bad_spec.write_text(json.dumps(spec), encoding="utf-8")
    result = runner.invoke(
        app,
        ["add", "openapi", str(bad_spec), "-p", str(proj), "--tag", "pets", "-y"],
        env={"COLUMNS": "200"},
    )
    assert result.exit_code == 1, result.output
    assert "pass --name" in result.output


def test_name_flag_overrides_bad_title(tmp_path):
    proj = make_project(tmp_path)
    spec = json.loads(FIXTURE.read_text(encoding="utf-8"))
    spec["info"]["title"] = "!!!"
    bad_spec = tmp_path / "bad.json"
    bad_spec.write_text(json.dumps(spec), encoding="utf-8")
    result = runner.invoke(
        app,
        [
            "add",
            "openapi",
            str(bad_spec),
            "-p",
            str(proj),
            "--tag",
            "pets",
            "--name",
            "petstore",
            "-y",
        ],
        env={"COLUMNS": "200"},
    )
    assert result.exit_code == 0, result.output


def test_tag_matches_any_position(tmp_path):
    proj = make_project(tmp_path)
    spec = json.loads(FIXTURE.read_text(encoding="utf-8"))
    spec["paths"]["/pets"]["get"]["tags"] = ["store", "pets"]
    edited_spec = tmp_path / "petstore-edited.json"
    edited_spec.write_text(json.dumps(spec), encoding="utf-8")

    result = runner.invoke(
        app,
        ["add", "openapi", str(edited_spec), "-p", str(proj), "--tag", "pets", "-y"],
        env={"COLUMNS": "200"},
    )
    assert result.exit_code == 0, result.output
    manifest = json.loads((proj / "sources.lock.json").read_text(encoding="utf-8"))
    assert "listPets" in manifest["sources"][0]["selected"]


def make_db(tmp_path: Path) -> str:
    db = tmp_path / "shop.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        "CREATE TABLE orders (id INTEGER PRIMARY KEY, customer TEXT NOT NULL);"
        "CREATE TABLE secrets (id INTEGER PRIMARY KEY, key TEXT);"
    )
    conn.close()
    return f"sqlite:///{db}"


def test_add_database_generates_allowlisted_tables_only(tmp_path):
    proj, dsn = make_project(tmp_path), make_db(tmp_path)
    result = runner.invoke(
        app,
        ["add", "database", dsn, "-p", str(proj), "--include", "orders", "-y"],
        env={"COLUMNS": "200"},
    )
    assert result.exit_code == 0, result.output
    api_py = (proj / "src/acme/db/api.py").read_text(encoding="utf-8")
    assert "list_orders" in api_py
    assert "secrets" not in api_py
    assert "insert_orders" not in api_py
    manifest = json.loads((proj / "sources.lock.json").read_text(encoding="utf-8"))
    entry = next(s for s in manifest["sources"] if s["kind"] == "database")
    assert entry["locator"] == dsn
    assert str(tmp_path) not in api_py


def test_add_database_regen_prunes_stale_surface_rows(tmp_path):
    proj = make_project(tmp_path)
    db = tmp_path / "shop.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        "CREATE TABLE orders (id INTEGER PRIMARY KEY, customer TEXT NOT NULL);"
        "CREATE TABLE items (id INTEGER PRIMARY KEY, sku TEXT NOT NULL);"
    )
    conn.close()
    dsn = f"sqlite:///{db}"

    assert (
        runner.invoke(
            app, ["add", "database", dsn, "-p", str(proj), "--include", "*", "-y"]
        ).exit_code
        == 0
    )
    surface_before = (proj / "src/acme/surface.jsonl").read_text(encoding="utf-8")
    assert '"db.list_items"' in surface_before

    # Narrow to orders only -> stale items rows must be pruned.
    assert (
        runner.invoke(
            app, ["add", "database", dsn, "-p", str(proj), "--include", "orders", "-y"]
        ).exit_code
        == 0
    )
    surface_after = (proj / "src/acme/surface.jsonl").read_text(encoding="utf-8")
    assert '"db.list_orders"' in surface_after
    assert '"db.list_items"' not in surface_after


def test_add_database_allow_write(tmp_path):
    proj, dsn = make_project(tmp_path), make_db(tmp_path)
    result = runner.invoke(
        app,
        [
            "add",
            "database",
            dsn,
            "-p",
            str(proj),
            "--include",
            "orders",
            "-y",
            "--allow-write",
            "orders:insert",
        ],
        env={"COLUMNS": "200"},
    )
    assert result.exit_code == 0, result.output
    assert "insert_orders" in (proj / "src/acme/db/api.py").read_text(encoding="utf-8")
    assert '"db.insert_orders"' in (proj / "src/acme/surface.jsonl").read_text(encoding="utf-8")


def test_add_database_bad_allow_write_op_fails(tmp_path):
    proj, dsn = make_project(tmp_path), make_db(tmp_path)
    result = runner.invoke(
        app,
        [
            "add",
            "database",
            dsn,
            "-p",
            str(proj),
            "--include",
            "orders",
            "-y",
            "--allow-write",
            "orders:delete",
        ],
        env={"COLUMNS": "200"},
    )
    assert result.exit_code == 1
    assert "insert, update" in result.output


def test_add_database_corrupt_manifest_leaves_no_files(tmp_path):
    proj, dsn = make_project(tmp_path), make_db(tmp_path)
    (proj / "sources.lock.json").write_text("{not json", encoding="utf-8")
    result = runner.invoke(
        app,
        ["add", "database", dsn, "-p", str(proj), "--include", "orders", "-y"],
        env={"COLUMNS": "200"},
    )
    assert result.exit_code == 2, result.output
    assert not (proj / "src/acme/db").exists()
