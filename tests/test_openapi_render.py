import ast
from pathlib import Path

from remote_mcp.sources.openapi.introspect import (
    OperationModel,
    ParamModel,
    extract_operations,
    load_spec,
)
from remote_mcp.sources.openapi.render import render_openapi_tools

FIXTURE = Path(__file__).parent / "fixtures" / "petstore.json"


def render():
    spec, _ = load_spec(str(FIXTURE))
    return render_openapi_tools(
        "petstore",
        extract_operations(spec),
        generator_version="2.0.0",
        locator=str(FIXTURE),
        pkg_slug="acme",
    )


def _op(
    operation_id: str,
    func_name: str,
    path: str,
    path_fstring: str,
    summary: str,
    tags: list[str],
    params: list[ParamModel],
    method: str = "get",
) -> OperationModel:
    return OperationModel(
        operation_id=operation_id,
        func_name=func_name,
        method=method,
        path=path,
        path_fstring=path_fstring,
        summary=summary,
        tags=tags,
        params=params,
    )


def test_file_layout_and_surface_rows():
    files, rows, verticals = render()
    assert verticals == ["petstore_pets"]
    assert set(files) == {
        "src/acme/petstore_pets/__init__.py",
        "src/acme/petstore_pets/api.py",
        "src/acme/petstore_pets/mcp.py",
        "tests/tools/test_petstore_pets.py",
    }
    by_name = {r["mcp"]: r for r in rows}
    assert by_name["list_pets"]["kind"] == "read"
    assert by_name["list_pets"]["scope"] == "acme:petstore_pets:read"
    assert by_name["list_pets"]["fn"] == "acme.petstore_pets.api.list_pets"
    assert by_name["create_pet"]["kind"] == "write"
    assert by_name["create_pet"]["scope"] == "acme:petstore_pets:write"
    assert by_name["create_pet"]["fn"] == "acme.petstore_pets.api.create_pet"


def test_generated_api_uses_shared_http_client():
    files, _, _ = render()
    api_mod = files["src/acme/petstore_pets/api.py"]
    mcp_mod = files["src/acme/petstore_pets/mcp.py"]
    api_tree = ast.parse(api_mod)
    ast.parse(mcp_mod)

    func_names = {n.name for n in ast.walk(api_tree) if isinstance(n, ast.AsyncFunctionDef)}
    assert {"list_pets", "get_pet_by_id", "create_pet"} <= func_names
    assert "from acme.lib.http_client import" in api_mod
    assert "api_get(" in api_mod
    assert "api_post(" in api_mod
    assert "def _check(" not in mcp_mod
    assert "from acme.petstore_pets import api" in mcp_mod
    assert "remote_mcp" not in api_mod
    assert "remote_mcp" not in mcp_mod
    assert 'f"/pets/{pet_id}"' in api_mod


def test_delete_uses_api_delete_helper():
    op = _op(
        "delItem",
        "del_item",
        "/items/{item_id}",
        "/items/{item_id}",
        "Delete",
        ["items"],
        [
            ParamModel(name="item_id", py_type="str", required=True, location="path"),
            ParamModel(name="reason", py_type="str", required=False, location="body"),
            ParamModel(name="force", py_type="bool", required=False, location="query"),
        ],
        method="delete",
    )
    files, _, _ = render_openapi_tools(
        "api", [op], generator_version="2.0.0", locator="test", pkg_slug="acme"
    )
    api_mod = files["src/acme/api_items/api.py"]
    ast.parse(api_mod)
    assert "api_delete(" in api_mod
    assert "json_body=body" in api_mod
    assert "params=query" in api_mod
    assert "client.delete(" not in api_mod


def test_generated_test_file_valid_python():
    test_mod = render()[0]["tests/tools/test_petstore_pets.py"]
    ast.parse(test_mod)
    assert "test_api_cut_vertex_exposes_all_operations" in test_mod


def test_reserved_param_names_renamed():
    op = _op(
        "doThing",
        "do_thing",
        "/thing",
        "/thing",
        "Do thing",
        ["ops"],
        [
            ParamModel(name="ctx", py_type="str", required=False, location="query"),
            ParamModel(name="query", py_type="str", required=False, location="query"),
            ParamModel(name="class", py_type="str", required=False, location="body"),
        ],
    )
    files, _, _ = render_openapi_tools(
        "api", [op], generator_version="2.0.0", locator="test", pkg_slug="acme"
    )
    api_mod = files["src/acme/api_ops/api.py"]
    ast.parse(api_mod)
    ast.parse(files["src/acme/api_ops/mcp.py"])
    assert "ctx_: str" in api_mod
    assert "query_: str" in api_mod
    assert "class_: str" in api_mod
    assert 'query["ctx"]' in api_mod
    assert 'query["query"]' in api_mod
    assert 'body["class"]' in api_mod


def test_path_param_keyword_renamed():
    op = _op(
        "getItem",
        "get_item",
        "/items/{from}",
        "/items/{from}",
        "Get item",
        ["items"],
        [ParamModel(name="from", py_type="str", required=True, location="path")],
    )
    files, _, _ = render_openapi_tools(
        "api", [op], generator_version="2.0.0", locator="test", pkg_slug="acme"
    )
    api_mod = files["src/acme/api_items/api.py"]
    ast.parse(api_mod)
    assert 'f"/items/{from_}"' in api_mod


def test_messy_tag_grouped_safely():
    op = _op("listThings", "list_things", "/things", "/things", "List things", ["Pet Store.v2"], [])
    files, _, _ = render_openapi_tools(
        "x", [op], generator_version="2.0.0", locator="test", pkg_slug="acme"
    )
    assert "src/acme/x_pet_store_v2/api.py" in files
    assert "src/acme/x_pet_store_v2/mcp.py" in files
    ast.parse(files["src/acme/x_pet_store_v2/api.py"])
    ast.parse(files["src/acme/x_pet_store_v2/mcp.py"])


def test_evil_summary_escaped():
    op = _op("sayHi", "say_hi", "/hi", "/hi", 'Say "hi"\n"""break"""', ["misc"], [])
    files, _, _ = render_openapi_tools(
        "api", [op], generator_version="2.0.0", locator="test", pkg_slug="acme"
    )
    ast.parse(files["src/acme/api_misc/api.py"])
    ast.parse(files["src/acme/api_misc/mcp.py"])


def test_duplicate_func_names_deduped():
    op1 = _op("listThingsA", "list_things", "/a", "/a", "List A", ["dup"], [])
    op2 = _op("listThingsB", "list_things", "/b", "/b", "List B", ["dup"], [])
    files, _, _ = render_openapi_tools(
        "api", [op1, op2], generator_version="2.0.0", locator="test", pkg_slug="acme"
    )
    tree = ast.parse(files["src/acme/api_dup/api.py"])
    func_names = {n.name for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef)}
    assert {"list_things", "list_things_2"} <= func_names


def test_camelcase_wire_names():
    op = _op(
        "getPetById",
        "get_pet_by_id",
        "/pets/{pet_id}",
        "/pets/{pet_id}",
        "Get a pet",
        ["pets"],
        [
            ParamModel(
                name="pet_id", py_type="str", required=False, location="query", wire_name="petId"
            )
        ],
    )
    files, _, _ = render_openapi_tools(
        "api", [op], generator_version="2.0.0", locator="test", pkg_slug="acme"
    )
    api_mod = files["src/acme/api_pets/api.py"]
    ast.parse(api_mod)
    assert 'query["petId"]' in api_mod
    assert 'query["pet_id"]' not in api_mod


def test_keyword_operation_id_sanitized():
    op = _op("import", "import", "/imports", "/imports", "Import", ["misc"], [])
    files, _, _ = render_openapi_tools(
        "api", [op], generator_version="2.0.0", locator="test", pkg_slug="acme"
    )
    assert "async def import_" in files["src/acme/api_misc/api.py"]
    ast.parse(files["src/acme/api_misc/api.py"])


def test_digit_prefix_operation_id():
    op = _op("2faCheck", "2fa_check", "/2fa", "/2fa", "2FA check", ["misc"], [])
    files, _, _ = render_openapi_tools(
        "api", [op], generator_version="2.0.0", locator="test", pkg_slug="acme"
    )
    assert "async def op_2fa_check" in files["src/acme/api_misc/api.py"]


def test_dotted_operation_id():
    op = _op("pets.list", "pets.list", "/pets", "/pets", "List pets", ["pets"], [])
    files, _, _ = render_openapi_tools(
        "api", [op], generator_version="2.0.0", locator="test", pkg_slug="acme"
    )
    assert "async def pets_list" in files["src/acme/api_pets/api.py"]


def test_keyword_tag_group():
    op = _op("listThings", "list_things", "/things", "/things", "List things", ["class"], [])
    files, _, _ = render_openapi_tools(
        "api", [op], generator_version="2.0.0", locator="test", pkg_slug="acme"
    )
    assert "src/acme/api_class_/api.py" in files
    ast.parse(files["tests/tools/test_api_class_.py"])


def test_empty_summary_falls_back_sanitized():
    op = _op('evil"""id', "evil_id", "/evil", "/evil", "", ["misc"], [])
    files, _, _ = render_openapi_tools(
        "api", [op], generator_version="2.0.0", locator="test", pkg_slug="acme"
    )
    ast.parse(files["src/acme/api_misc/api.py"])


def test_unordered_params_sorted():
    op = _op(
        "listThings",
        "list_things",
        "/things",
        "/things",
        "List things",
        ["things"],
        [
            ParamModel(name="optional_p", py_type="str", required=False, location="query"),
            ParamModel(name="required_p", py_type="str", required=True, location="query"),
        ],
    )
    files, _, _ = render_openapi_tools(
        "api", [op], generator_version="2.0.0", locator="test", pkg_slug="acme"
    )
    ast.parse(files["src/acme/api_things/api.py"])
