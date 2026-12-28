import ast

from remote_mcp.sources.database.introspect import ColumnModel, TableModel
from remote_mcp.sources.database.render import render_database_tools

ORDERS = TableModel(
    name="orders",
    columns=[
        ColumnModel("id", "int", nullable=False, primary_key=True),
        ColumnModel("customer", "str", nullable=False, primary_key=False),
        ColumnModel("total", "float", nullable=True, primary_key=False),
    ],
)


def render(writes=None, dialect="sqlite"):
    return render_database_tools(
        [ORDERS],
        writes or {},
        dialect,
        generator_version="2.0.0",
        locator="sqlite:///shop.db",
        pkg_slug="acme",
    )


def test_file_layout_and_surface_rows():
    files, rows = render()
    assert set(files) == {
        "src/acme/db/__init__.py",
        "src/acme/db/lib.py",
        "src/acme/db/api.py",
        "src/acme/db/mcp.py",
        "tests/tools/test_db_tools.py",
    }
    by_name = {r["mcp"]: r for r in rows}
    assert set(by_name) == {"list_orders", "search_orders", "get_orders_by_id"}
    assert all(r["kind"] == "read" and r["scope"] == "acme:db:read" for r in by_name.values())
    assert by_name["list_orders"]["fn"] == "acme.db.api.list_orders"


def test_read_tools_generated_and_valid():
    files, _ = render()
    api_mod = files["src/acme/db/api.py"]
    mcp_mod = files["src/acme/db/mcp.py"]
    funcs = {n.name for n in ast.walk(ast.parse(api_mod)) if isinstance(n, ast.AsyncFunctionDef)}
    assert {"list_orders", "get_orders_by_id", "search_orders"} <= funcs
    assert "insert_orders" not in funcs
    assert "remote_mcp" not in api_mod
    assert "from acme.db import api" in mcp_mod
    assert '"orders": ("id", "customer", "total", )' in api_mod
    # Exact has_more via capped + 1 fetch
    assert "capped + 1" in api_mod
    assert "len(rows) > capped" in api_mod


def test_sql_is_parameterized_sqlite():
    mod = render()[0]["src/acme/db/api.py"]
    assert 'FROM "orders"' in mod
    assert "?" in mod
    assert ".format(" not in mod and "% (" not in mod


def test_write_optin_generates_named_tools_and_write_scope():
    files, rows = render(writes={"orders": {"insert", "update"}})
    api_mod = files["src/acme/db/api.py"]
    funcs = {n.name for n in ast.walk(ast.parse(api_mod)) if isinstance(n, ast.AsyncFunctionDef)}
    assert {"insert_orders", "update_orders_by_id"} <= funcs
    assert "async def insert_orders(customer: str" in api_mod
    assert '"rows": rows' in api_mod
    by_name = {r["mcp"]: r for r in rows}
    assert by_name["insert_orders"]["kind"] == "write"
    assert by_name["insert_orders"]["scope"] == "acme:db:write"
    assert by_name["insert_orders"]["fn"] == "acme.db.api.insert_orders"


def test_postgres_placeholders_and_rowcount():
    files, _ = render(dialect="postgresql")
    assert "$1" in files["src/acme/db/api.py"]
    assert "conn.execute(" in files["src/acme/db/lib.py"]
    assert "conn.transaction()" in files["src/acme/db/lib.py"]


def test_db_module_uses_env_warehouse_and_real_rowcount():
    files, _ = render(writes={"orders": {"insert", "update"}})
    db_lib = files["src/acme/db/lib.py"]
    db_api = files["src/acme/db/api.py"]
    ast.parse(db_lib)
    ast.parse(db_api)
    ast.parse(files["tests/tools/test_db_tools.py"])
    assert "os.environ" not in db_lib
    assert "pkg_env.database_url()" in db_lib
    assert "pkg_env.db_max_rows()" in db_lib
    assert "pkg_env.db_statement_timeout_ms()" in db_lib
    assert "cursor.rowcount" in db_lib
    assert "run_write_batch(" in db_api


def _render_one(table, writes=None, dialect="sqlite"):
    return render_database_tools(
        [table],
        writes or {},
        dialect,
        generator_version="2.0.0",
        locator="test",
        pkg_slug="acme",
    )[0]


def test_table_named_class_is_ast_parseable():
    table = TableModel(
        name="class",
        columns=[
            ColumnModel("id", "int", nullable=False, primary_key=True),
            ColumnModel("label", "str", nullable=True, primary_key=False),
        ],
    )
    files = _render_one(table, writes={"class": {"insert", "update"}})
    mod = files["src/acme/db/api.py"]
    funcs = {n.name for n in ast.walk(ast.parse(mod)) if isinstance(n, ast.AsyncFunctionDef)}
    assert {"list_class", "get_class_by_id", "search_class", "insert_class"} <= funcs
    assert 'FROM "class"' in mod
    ast.parse(files["src/acme/db/mcp.py"])
    ast.parse(files["tests/tools/test_db_tools.py"])


def test_pk_named_from_renames_param_not_sql():
    table = TableModel(
        name="events",
        columns=[
            ColumnModel("from", "str", nullable=False, primary_key=True),
            ColumnModel("to", "str", nullable=True, primary_key=False),
        ],
    )
    files = _render_one(table, writes={"events": {"update"}})
    mod = files["src/acme/db/api.py"]
    funcs = {n.name for n in ast.walk(ast.parse(mod)) if isinstance(n, ast.AsyncFunctionDef)}
    assert any(f.startswith("get_events_by_from") for f in funcs)
    assert any(f.startswith("update_events_by_from") for f in funcs)
    assert "from:" not in mod
    assert 'WHERE "from" =' in mod
    ast.parse(files["src/acme/db/mcp.py"])


def test_column_named_limit_renames_param_not_sql():
    table = TableModel(
        name="sessions",
        columns=[
            ColumnModel("id", "int", nullable=False, primary_key=True),
            ColumnModel("limit", "int", nullable=True, primary_key=False),
        ],
    )
    files = _render_one(table, writes={"sessions": {"insert", "update"}})
    mod = files["src/acme/db/api.py"]
    tree = ast.parse(mod)
    insert_fn = next(
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.AsyncFunctionDef) and n.name == "insert_sessions"
    )
    arg_names = {a.arg for a in insert_fn.args.args}
    assert "limit" not in arg_names
    assert '"limit"' in mod


def test_table_named_with_digits_and_dashes_is_ast_parseable():
    table = TableModel(
        name="2fa-codes",
        columns=[
            ColumnModel("id", "int", nullable=False, primary_key=True),
            ColumnModel("code", "str", nullable=False, primary_key=False),
        ],
    )
    files = _render_one(table, writes={"2fa-codes": {"insert"}})
    mod = files["src/acme/db/api.py"]
    ast.parse(mod)
    assert 'FROM "2fa-codes"' in mod


def test_embedded_quote_identifier_escaped():
    table = TableModel(
        name="orders",
        columns=[
            ColumnModel('id" OR 1=1 OR "id', "int", nullable=False, primary_key=True),
            ColumnModel("customer", "str", nullable=False, primary_key=False),
        ],
    )
    mod = _render_one(table)["src/acme/db/api.py"]
    ast.parse(mod)
    assert '"id"" OR 1=1 OR ""id"' in mod
    assert '"id" OR 1=1 OR "id"' not in mod


def test_embedded_backtick_mysql_escaped():
    table = TableModel(
        name="orders",
        columns=[
            ColumnModel("x`y", "int", nullable=False, primary_key=True),
            ColumnModel("value", "str", nullable=False, primary_key=False),
        ],
    )
    mod = _render_one(table, dialect="mysql")["src/acme/db/api.py"]
    ast.parse(mod)
    assert "`x``y`" in mod
    assert "`x`y`" not in mod
