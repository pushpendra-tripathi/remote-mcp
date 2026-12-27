"""Pure scaffolding and project verification logic (no CLI imports)."""

from __future__ import annotations

import contextlib
import json
import keyword
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from remote_mcp.presets import SCOPE_TIERS, TOOL_KINDS, get_oauth_preset
from remote_mcp.sources.writer import stage_and_write

TEMPLATES_DIR = Path(__file__).parent / "templates"
SNIPPETS_DIR = Path(__file__).parent / "snippets"

_DOT_SEGMENT_RENAMES: dict[str, str] = {
    "gitignore": ".gitignore",
    "dockerignore": ".dockerignore",
    "github": ".github",
}

VERTICAL_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
RESERVED_VERTICALS = frozenset({"lib", "server", "env", "errors", "templates"})


def validate_vertical_name(name: str) -> str:
    """Validate and normalize a vertical/source name (single home for CLI & scaffold)."""
    normalized = name.strip().replace("-", "_")
    if not normalized:
        raise ValueError("Name cannot be empty.")
    if not VERTICAL_NAME_RE.match(normalized):
        raise ValueError(
            f"Invalid name {name!r}. Must be snake_case starting with a lowercase letter."
        )
    if normalized in RESERVED_VERTICALS:
        raise ValueError(f"Name {normalized!r} is reserved.")
    if keyword.iskeyword(normalized) or keyword.issoftkeyword(normalized):
        raise ValueError(f"Name conflicts with Python keyword: {normalized!r}.")
    return normalized


def _jinja_env(loader_dir: Path) -> Environment:
    return Environment(
        loader=FileSystemLoader(str(loader_dir)),
        undefined=StrictUndefined,
        keep_trailing_newline=True,
        autoescape=False,
    )


def _render_rel_path(relative: Path, project_slug: str) -> Path:
    parts = [
        project_slug if part == "__pkg__" else _DOT_SEGMENT_RENAMES.get(part, part)
        for part in relative.parts
    ]
    return Path(*parts)


def build_context(
    project_name: str,
    service_name: str,
    *,
    auth_mode: str = "introspect",
    oauth_preset: str = "generic",
    github_owner: str = "",
    otel: bool = False,
) -> dict[str, object]:
    """Build the complete Jinja2 rendering context."""
    preset = get_oauth_preset(oauth_preset)
    project_slug = project_name.replace("-", "_")
    class_prefix = "".join(word.capitalize() for word in project_name.split("-"))
    return {
        "project_name": project_name,
        "project_slug": project_slug,
        "service_name": service_name,
        "class_prefix": class_prefix,
        "auth_mode": auth_mode,
        "oauth_preset": preset.name,
        "oauth_issuer_example": preset.issuer_example,
        "oauth_introspection_url_example": preset.introspection_url_example,
        "oauth_jwks_url_example": preset.jwks_url_example,
        "oauth_notes": preset.notes,
        "github_owner": github_owner.strip() or "YOUR-GITHUB-USERNAME",
        "otel": otel,
    }


def detect_project_slug(project_dir: Path) -> str:
    """Locate the single package slug under src/ carrying surface.jsonl."""
    matches = sorted((Path(project_dir) / "src").glob("*/surface.jsonl"))
    if len(matches) != 1:
        raise FileNotFoundError(
            f"{project_dir} does not look like a remote-mcp v2 project "
            "(expected exactly one src/<pkg>/surface.jsonl)."
        )
    return matches[0].parent.name


def scaffold_project(target_dir: Path, context: dict[str, object]) -> None:
    """Render the v2 template tree into target_dir.

    Raises FileExistsError (leaving target_dir untouched) if target_dir is non-empty.
    Rolls back files and newly created directories on failure so retries stay clean.
    """
    target_dir = Path(target_dir)
    if target_dir.exists() and any(target_dir.iterdir()):
        raise FileExistsError(f"Target directory already exists and is not empty: {target_dir}")

    project_slug = str(context["project_slug"])
    env = _jinja_env(TEMPLATES_DIR)
    created_root = not target_dir.exists()
    target_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    created_dirs: list[Path] = []

    try:
        for template_path in sorted(TEMPLATES_DIR.rglob("*")):
            if template_path.is_dir():
                continue

            relative = template_path.relative_to(TEMPLATES_DIR)
            is_j2 = template_path.suffix == ".j2"
            out_rel = _render_rel_path(
                relative.with_suffix("") if is_j2 else relative, project_slug
            )
            output_path = target_dir / out_rel

            parent = output_path.parent
            while parent != target_dir and not parent.exists():
                created_dirs.append(parent)
                parent = parent.parent
            output_path.parent.mkdir(parents=True, exist_ok=True)

            if is_j2:
                template = env.get_template(str(relative).replace("\\", "/"))
                output_path.write_text(template.render(**context), encoding="utf-8")
            else:
                shutil.copy2(template_path, output_path)
            written.append(output_path)
    except BaseException:
        if created_root:
            shutil.rmtree(target_dir, ignore_errors=True)
        else:
            for path in written:
                with contextlib.suppress(OSError):
                    path.unlink()
            for directory in sorted(created_dirs, key=lambda p: len(p.parts), reverse=True):
                with contextlib.suppress(OSError):
                    directory.rmdir()
        raise


def _append_many_to_toml_list_in_contract(
    text: str, contract_name: str, key: str, entries: list[str]
) -> str:
    """Append entries in one pass to a TOML array inside the named contract block."""
    blocks = re.split(r"(?=\[\[tool\.importlinter\.contracts\]\])", text)
    updated: list[str] = []
    for block in blocks:
        if contract_name in block:
            pattern = re.compile(rf"({re.escape(key)}\s*=\s*\[)([^\]]*)(\])")
            match = pattern.search(block)
            if match:
                items_raw = match.group(2).strip()
                items = [item.strip() for item in items_raw.split(",") if item.strip()]
                changed = False
                for entry in entries:
                    if entry not in items:
                        items.append(entry)
                        changed = True
                if changed:
                    block = (
                        block[: match.start()]
                        + f"{match.group(1)}{', '.join(items)}{match.group(3)}"
                        + block[match.end() :]
                    )
        updated.append(block)
    return "".join(updated)


def register_verticals_in_importlinter_text(
    text: str, pkg_slug: str, vertical_names: list[str]
) -> str:
    """Register verticals in BOTH the per-vertical layers contract and sink contract (single pass)."""
    entries = [f'"{pkg_slug}.{name}"' for name in vertical_names]
    text = _append_many_to_toml_list_in_contract(
        text, "per-vertical mcp over api over lib", "containers", entries
    )
    return _append_many_to_toml_list_in_contract(
        text, "errors and env stay sinks", "forbidden_modules", entries
    )


def merge_surface_rows(
    existing_text: str,
    new_rows: list[dict[str, object]],
    *,
    replace_groups: set[str] | None = None,
) -> str:
    """Upsert rows into surface.jsonl text, optionally pruning stale rows for replace_groups."""
    ordered: list[dict[str, object]] = []
    index_by_id: dict[str, int] = {}
    for raw in existing_text.splitlines():
        line = raw.strip()
        if not line:
            continue
        row = json.loads(line)
        if replace_groups and row.get("group") in replace_groups:
            continue
        row_id = str(row["id"])
        index_by_id[row_id] = len(ordered)
        ordered.append(row)

    for row in new_rows:
        row_id = str(row["id"])
        if row_id in index_by_id:
            ordered[index_by_id[row_id]] = row
        else:
            index_by_id[row_id] = len(ordered)
            ordered.append(row)

    return "".join(json.dumps(row) + "\n" for row in ordered)


def scaffold_vertical(
    project_dir: Path,
    vertical_name: str,
    *,
    kind: str = "read",
    scope_tier: str | None = None,
) -> Path:
    """Add a co-located vertical (lib/api/mcp), register in surface.jsonl and import-linter.

    Uses stage_and_write for atomic rollback across vertical files, surface.jsonl,
    and pyproject.toml. Refuses if the vertical directory or tool already exists.
    """
    vertical_name = validate_vertical_name(vertical_name)
    if kind not in TOOL_KINDS:
        raise ValueError(f"Invalid kind {kind!r}. Valid kinds: {', '.join(TOOL_KINDS)}")

    resolved_tier = scope_tier or ("read" if kind == "read" else "write")
    if resolved_tier not in SCOPE_TIERS:
        raise ValueError(
            f"Invalid scope tier {resolved_tier!r}. Valid tiers: {', '.join(SCOPE_TIERS)}"
        )
    if kind in ("write", "job") and resolved_tier not in ("write", "admin"):
        raise ValueError(
            f"kind={kind!r} requires scope tier 'write' or 'admin', got {resolved_tier!r}"
        )

    project_dir = Path(project_dir)
    pkg_slug = detect_project_slug(project_dir)
    vertical_dir = project_dir / "src" / pkg_slug / vertical_name
    surface_rel = f"src/{pkg_slug}/surface.jsonl"
    surface_path = project_dir / surface_rel
    pyproject_path = project_dir / "pyproject.toml"

    if vertical_dir.exists():
        raise FileExistsError(f"Vertical already exists: {vertical_dir}")

    existing_surface = surface_path.read_text(encoding="utf-8")
    for raw in existing_surface.splitlines():
        line = raw.strip()
        if not line:
            continue
        existing = json.loads(line)
        if existing.get("mcp") == vertical_name or existing.get("group") == vertical_name:
            raise FileExistsError(
                f"Vertical or MCP tool {vertical_name!r} already in surface.jsonl"
            )

    vertical_class = "".join(part.capitalize() for part in vertical_name.split("_"))
    ctx = {
        "project_slug": pkg_slug,
        "vertical_name": vertical_name,
        "vertical_class": vertical_class,
    }
    env = _jinja_env(SNIPPETS_DIR)

    files: dict[str, str] = {
        f"src/{pkg_slug}/{vertical_name}/__init__.py": env.get_template(
            "vertical_init.py.j2"
        ).render(**ctx),
        f"src/{pkg_slug}/{vertical_name}/lib.py": env.get_template("vertical_lib.py.j2").render(
            **ctx
        ),
        f"src/{pkg_slug}/{vertical_name}/api.py": env.get_template("vertical_api.py.j2").render(
            **ctx
        ),
        f"src/{pkg_slug}/{vertical_name}/mcp.py": env.get_template("vertical_mcp.py.j2").render(
            **ctx
        ),
    }

    row: dict[str, object] = {
        "id": f"{vertical_name}.{vertical_name}",
        "group": vertical_name,
        "layer": "tangible",
        "kind": kind,
        "scope": f"{pkg_slug}:{vertical_name}:{resolved_tier}",
        "fn": f"{pkg_slug}.{vertical_name}.api.{vertical_name}",
        "mcp": vertical_name,
        "note": f"{vertical_name} capability ({kind}).",
    }
    files[surface_rel] = merge_surface_rows(existing_surface, [row])

    if pyproject_path.is_file():
        files["pyproject.toml"] = register_verticals_in_importlinter_text(
            pyproject_path.read_text(encoding="utf-8"), pkg_slug, [vertical_name]
        )

    stage_and_write(project_dir, files)
    return vertical_dir


def _project_bin_dir(project_dir: Path) -> Path | None:
    for name in (".venv", "venv"):
        bin_dir = project_dir / name / ("Scripts" if os.name == "nt" else "bin")
        if bin_dir.is_dir():
            return bin_dir
    return None


def _resolve_project_python(project_dir: Path) -> tuple[str, bool]:
    bin_dir = _project_bin_dir(project_dir)
    if bin_dir is not None:
        exe = bin_dir / ("python.exe" if os.name == "nt" else "python")
        if exe.is_file():
            return str(exe), True
    return sys.executable, False


def _resolve_lint_imports(project_dir: Path) -> str | None:
    bin_dir = _project_bin_dir(project_dir)
    if bin_dir is not None:
        exe = bin_dir / ("lint-imports.exe" if os.name == "nt" else "lint-imports")
        if exe.is_file():
            return str(exe)
    return shutil.which("lint-imports")


def run_project_checks(project_dir: Path) -> list[tuple[str, str, str]]:
    """Run deterministic read-only project invariant checks.

    Returns list of (check_name, status, output) where status is PASS, SKIP, or FAIL.
    """
    project_dir = Path(project_dir).resolve()
    results: list[tuple[str, str, str]] = []

    try:
        pkg_slug = detect_project_slug(project_dir)
    except FileNotFoundError as exc:
        return [("project-layout", "FAIL", str(exc))]

    results.append(("project-layout", "PASS", f"found src/{pkg_slug}/surface.jsonl"))

    py_exe, has_venv = _resolve_project_python(project_dir)

    env_script = project_dir / "scripts" / "check_env.py"
    if not env_script.is_file():
        results.append(("check_env.py", "FAIL", "missing scripts/check_env.py"))
    else:
        proc = subprocess.run(
            [py_exe, str(env_script), str(project_dir)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        results.append(
            (
                "check_env.py",
                "PASS" if proc.returncode == 0 else "FAIL",
                (proc.stdout + proc.stderr).strip(),
            )
        )

    surface_script = project_dir / "scripts" / "check_surface.py"
    if not surface_script.is_file():
        results.append(("check_surface.py", "FAIL", "missing scripts/check_surface.py"))
    else:
        cmd = [py_exe, str(surface_script), str(project_dir)]
        if not has_venv:
            cmd.append("--static-only")
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        label = "check_surface.py" if has_venv else "check_surface.py (static)"
        results.append(
            (label, "PASS" if proc.returncode == 0 else "FAIL", (proc.stdout + proc.stderr).strip())
        )

    lint_imports = _resolve_lint_imports(project_dir)
    if lint_imports is None:
        results.append(
            (
                "lint-imports",
                "SKIP",
                "lint-imports not found (install project dev deps to enforce import contracts)",
            )
        )
    else:
        run_env = os.environ.copy()
        src_dir = str(project_dir / "src")
        existing_pp = run_env.get("PYTHONPATH", "")
        run_env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{existing_pp}" if existing_pp else src_dir
        proc = subprocess.run(
            [lint_imports],
            cwd=project_dir,
            env=run_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        results.append(
            (
                "lint-imports",
                "PASS" if proc.returncode == 0 else "FAIL",
                (proc.stdout + proc.stderr).strip(),
            )
        )

    return results
