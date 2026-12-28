"""remote-mcp CLI — scaffold, generate sources, and verify production remote MCP servers."""

from __future__ import annotations

import json
import keyword
import re
from datetime import datetime, timezone
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from remote_mcp.presets import AUTH_MODES, OAUTH_PRESETS, SCOPE_TIERS, TOOL_KINDS
from remote_mcp.scaffold import (
    build_context,
    detect_project_slug,
    merge_surface_rows,
    register_verticals_in_importlinter_text,
    run_project_checks,
    scaffold_project,
    scaffold_vertical,
    validate_vertical_name,
)
from remote_mcp.sources.manifest import (
    MANIFEST_NAME,
    GeneratedFile,
    ManifestError,
    SourceEntry,
    hash_bytes,
    load_manifest,
    save_manifest,
    upsert_source,
)
from remote_mcp.sources.selection import Candidate, SelectionError, resolve_selection
from remote_mcp.sources.writer import diff_summary, stage_and_write

console = Console()

app = typer.Typer(
    name="remote-mcp",
    add_completion=False,
    no_args_is_help=True,
    help=(
        "Scaffold a production-ready remote MCP server "
        "(stateless Streamable HTTP, OAuth 2.1, OpenAPI/DB generators, layered architecture)."
    ),
)

add_app = typer.Typer(
    name="add",
    no_args_is_help=True,
    help="Add a vertical, OpenAPI source, or database source to an existing project.",
)
app.add_typer(add_app, name="add")

_KEBAB_RE = re.compile(r"^[a-z](?:[a-z0-9]*(?:-[a-z0-9]+)*)$")
_WRITE_OPS = ("insert", "update")


def _validate_project_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise typer.BadParameter("Project name cannot be empty.")
    if len(name) < 2:
        raise typer.BadParameter("Project name too short (min 2 chars).")
    if len(name) > 64:
        raise typer.BadParameter("Project name too long (max 64 chars).")
    if not _KEBAB_RE.match(name):
        raise typer.BadParameter(
            f"Invalid project name: {name!r}. "
            "Must be kebab-case: lowercase letters, digits, hyphens; "
            "start with a letter; no leading/trailing/double hyphens."
        )
    slug = name.replace("-", "_")
    if keyword.iskeyword(slug) or keyword.issoftkeyword(slug):
        raise typer.BadParameter(f"Project name conflicts with Python keyword: {slug!r}.")
    return name


def _validate_vertical_name(name: str) -> str:
    try:
        return validate_vertical_name(name)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc


def _default_service_name(project_name: str) -> str:
    return " ".join(
        "MCP" if word == "mcp" else word.capitalize() for word in project_name.split("-")
    )


def _require_project_slug(project_dir: Path) -> str:
    try:
        return detect_project_slug(project_dir)
    except FileNotFoundError as exc:
        console.print(f"[red]Error: {exc}[/red]")
        raise typer.Exit(1) from exc


def _attach_registry_updates(
    project_dir: Path,
    pkg_slug: str,
    files: dict[str, str],
    surface_rows: list[dict[str, object]],
    verticals: list[str],
    *,
    replace_groups: set[str] | None = None,
) -> None:
    surface_rel = f"src/{pkg_slug}/surface.jsonl"
    surface_path = project_dir / surface_rel
    existing_surface = surface_path.read_text(encoding="utf-8") if surface_path.is_file() else ""
    files[surface_rel] = merge_surface_rows(
        existing_surface, surface_rows, replace_groups=replace_groups
    )

    pyproject_path = project_dir / "pyproject.toml"
    if pyproject_path.is_file():
        files["pyproject.toml"] = register_verticals_in_importlinter_text(
            pyproject_path.read_text(encoding="utf-8"), pkg_slug, verticals
        )


def _manifest_entry_unchanged(manifest, new_entry: SourceEntry) -> bool:
    for existing in manifest.sources:
        if (existing.kind, existing.name) == (new_entry.kind, new_entry.name):
            return (
                existing.locator == new_entry.locator
                and existing.source_sha256 == new_entry.source_sha256
                and existing.selected == new_entry.selected
                and existing.generated_files == new_entry.generated_files
                and existing.generator_version == new_entry.generator_version
            )
    return False


def _print_generation_result(summary: dict[str, str], note: str | None = None) -> None:
    for rel, status in summary.items():
        style = {"new": "green", "changed": "yellow", "unchanged": "dim"}[status]
        console.print(f"  [{style}]{status:9}[/{style}] {rel}")
    body = "  Auto-registered in surface.jsonl and [tool.importlinter] — no manual mount needed."
    if note:
        body += f"\n  [dim]{note}[/dim]"
    console.print(Panel(body, title="[bold]Done[/bold]", border_style="green"))


def _parse_allow_write(specs: list[str]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for spec in specs:
        table, sep, op = spec.partition(":")
        if not sep or op not in _WRITE_OPS:
            raise typer.BadParameter(
                f"--allow-write expects TABLE:OP with OP in {{{', '.join(_WRITE_OPS)}}}; got {spec!r}."
            )
        out.setdefault(table, set()).add(op)
    return out


def _display_locator(sanitized_dsn: str, dialect: str) -> str:
    if dialect != "sqlite":
        return sanitized_dsn
    scheme, sep, rest = sanitized_dsn.partition("://")
    if not sep:
        return sanitized_dsn
    return f"{scheme}:///{Path(rest.lstrip('/')).name}"


def version_callback(value: bool) -> None:
    if value:
        from remote_mcp import __version__

        typer.echo(f"remote-mcp {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        None,
        "--version",
        "-V",
        callback=version_callback,
        is_eager=True,
        help="Show version and exit.",
    ),
) -> None:
    pass


@app.command()
def new(
    project_name: str = typer.Argument(..., help="Project directory name (kebab-case)."),
    service_name: str | None = typer.Option(
        None,
        "--service-name",
        "-s",
        help="Human-readable service name (default: derived from project_name).",
    ),
    into: Path | None = typer.Option(
        None, "--into", help="Target directory (default: ./<project_name>)."
    ),
    auth_mode: str = typer.Option(
        "introspect",
        "--auth-mode",
        help=f"Token verification mode: {', '.join(AUTH_MODES)}.",
    ),
    oauth: str = typer.Option(
        "generic",
        "--oauth",
        help=f"OAuth/IdP env preset: {', '.join(OAUTH_PRESETS)}.",
    ),
    github_owner: str = typer.Option(
        "",
        "--github-owner",
        help="GitHub user/org for the MCP registry namespace (io.github.<owner>).",
    ),
    otel: bool = typer.Option(
        False,
        "--otel",
        help="Include opentelemetry-api in project dependencies.",
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Skip interactive prompts; use defaults / provided flags."
    ),
) -> None:
    """Scaffold a new stateless Streamable HTTP remote MCP server."""
    console.print("\n[bold blue]remote-mcp — Production Remote MCP Generator[/bold blue]\n")

    project_name = _validate_project_name(project_name)
    auth_mode = auth_mode.strip().lower()
    if auth_mode not in AUTH_MODES:
        console.print(
            f"[red]Error: invalid --auth-mode {auth_mode!r}. Choose: {', '.join(AUTH_MODES)}[/red]"
        )
        raise typer.Exit(2)

    if service_name is None:
        default_sn = _default_service_name(project_name)
        service_name = default_sn if yes else typer.prompt("Service name", default=default_sn)
    service_name = service_name.strip() or _default_service_name(project_name)

    if not yes and not github_owner:
        github_owner = typer.prompt(
            "GitHub owner for MCP registry (blank to skip)", default=github_owner
        )

    target_dir = into if into is not None else Path(project_name)
    try:
        context = build_context(
            project_name,
            service_name,
            auth_mode=auth_mode,
            oauth_preset=oauth,
            github_owner=github_owner,
            otel=otel,
        )
    except ValueError as exc:
        console.print(f"[red]Error: {exc}[/red]")
        raise typer.Exit(2) from exc

    console.print(
        f"\nScaffolding [cyan]{project_name}[/cyan] ({auth_mode} / {oauth}) into [cyan]{target_dir}[/cyan]..."
    )

    try:
        scaffold_project(target_dir=target_dir, context=context)
    except FileExistsError as exc:
        console.print(f"[red]Error: {exc}[/red]")
        raise typer.Exit(1) from exc

    console.print("[green]✓ Scaffold complete[/green]")

    next_steps = (
        f"  [cyan]cd {target_dir}[/cyan]\n"
        f"  [cyan]python -m venv .venv && source .venv/bin/activate[/cyan]\n"
        f'  [cyan]pip install -e ".\\[dev]"[/cyan]\n'
        f"  [cyan]cp env.example .env[/cyan]\n"
        f"  [cyan]uvicorn asgi:application --reload --port 8001 --lifespan on[/cyan]"
    )
    console.print(Panel(next_steps, title="[bold]Done! Next steps[/bold]", border_style="green"))


@add_app.command("vertical")
def add_vertical_cmd(
    vertical_name: str = typer.Argument(..., help="Vertical name (snake_case)."),
    kind: str = typer.Option(
        "read",
        "--kind",
        help=f"Capability kind: {', '.join(TOOL_KINDS)}.",
    ),
    scope_tier: str | None = typer.Option(
        None,
        "--scope-tier",
        help=f"Scope tier: {', '.join(SCOPE_TIERS)} (defaults from --kind).",
    ),
    project_dir: Path = typer.Option(
        Path("."), "--project-dir", "-p", help="Target project directory (default: cwd)."
    ),
) -> None:
    """Scaffold a new vertical (lib/api/mcp) and register it in surface.jsonl."""
    vertical_name = _validate_vertical_name(vertical_name)

    try:
        created_dir = scaffold_vertical(
            project_dir=project_dir,
            vertical_name=vertical_name,
            kind=kind,
            scope_tier=scope_tier,
        )
    except (FileNotFoundError, FileExistsError, ValueError) as exc:
        console.print(f"[red]Error: {exc}[/red]")
        raise typer.Exit(1) from exc

    console.print(
        f"[green]✓ Created vertical {created_dir} and registered in surface.jsonl[/green]"
    )


@add_app.command("openapi")
def add_openapi_cmd(
    spec_source: str = typer.Argument(..., help="Path or URL to an OpenAPI 3.x document."),
    project_dir: Path = typer.Option(Path("."), "--project-dir", "-p"),
    name: str | None = typer.Option(
        None, "--name", help="Source name prefix (default: derived from spec title)."
    ),
    include: list[str] = typer.Option([], "--include", help="operationId glob(s)."),
    exclude: list[str] = typer.Option([], "--exclude", help="operationId glob(s) to drop."),
    tag: list[str] = typer.Option([], "--tag", help="Select whole OpenAPI tag(s)."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Non-interactive; needs --include/--tag."),
) -> None:
    """Generate MCP verticals from an OpenAPI spec. Requires: pip install 'remote-mcp[openapi]'."""
    pkg_slug = _require_project_slug(project_dir)
    from remote_mcp import __version__
    from remote_mcp.sources.openapi.introspect import (
        IntrospectionError,
        extract_operations,
        load_spec,
    )
    from remote_mcp.sources.openapi.render import render_openapi_tools

    try:
        spec, spec_hash = load_spec(spec_source)
        operations = extract_operations(spec)

        if tag:
            tag_set = set(tag)
            operations_for_selection = [op for op in operations if tag_set & set(op.tags)]
            if not operations_for_selection:
                available = sorted({t for op in operations for t in op.tags})
                console.print(
                    f"[red]Error: --tag matched no operations. "
                    f"Available tags: {', '.join(available) if available else '(none)'}[/red]"
                )
                raise typer.Exit(1)
            resolve_include = include or ["*"]
        else:
            operations_for_selection = operations
            resolve_include = include

        candidates = [
            Candidate(
                id=op.operation_id,
                label=f"{op.method.upper()} {op.path}",
                group=op.tags[0] if op.tags else "",
            )
            for op in operations_for_selection
        ]
        chosen = resolve_selection(
            candidates, include=resolve_include, exclude=exclude, tags=[], yes=yes
        )
    except (IntrospectionError, SelectionError) as exc:
        console.print(f"[red]Error: {exc}[/red]")
        raise typer.Exit(1) from exc

    chosen_ids = {c.id for c in chosen}
    selected_ops = [op for op in operations if op.operation_id in chosen_ids]
    try:
        api_slug = _validate_vertical_name(
            name
            or re.sub(r"[^a-z0-9]+", "_", spec.get("info", {}).get("title", "api").lower()).strip(
                "_"
            )
        )
    except typer.BadParameter as exc:
        console.print(
            f"[red]Error: cannot derive a valid source name from the spec title; "
            f"pass --name. ({exc.message})[/red]"
        )
        raise typer.Exit(1) from exc

    files, surface_rows, verticals = render_openapi_tools(
        api_slug, selected_ops, __version__, spec_source, pkg_slug=pkg_slug
    )
    generated_only = list(files.items())
    _attach_registry_updates(
        project_dir,
        pkg_slug,
        files,
        surface_rows,
        verticals,
        replace_groups=set(verticals),
    )
    summary = diff_summary(project_dir, files)

    try:
        manifest = load_manifest(project_dir)
    except ManifestError as exc:
        console.print(f"[red]Error: {exc}[/red]")
        raise typer.Exit(2) from exc

    try:
        stage_and_write(project_dir, files)
    except ValueError as exc:
        console.print(f"[red]Error: {exc}[/red]")
        raise typer.Exit(1) from exc

    entry = SourceEntry(
        kind="openapi",
        name=api_slug,
        locator=spec_source,
        source_sha256=spec_hash,
        selected=sorted(chosen_ids),
        generated_files=[
            GeneratedFile(path=rel, sha256=hash_bytes(content.encode("utf-8")))
            for rel, content in generated_only
        ],
        generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        generator_version=__version__,
    )
    if not _manifest_entry_unchanged(manifest, entry):
        upsert_source(manifest, entry)
        save_manifest(project_dir, manifest)
    _print_generation_result(summary)


@add_app.command("database")
def add_database_cmd(
    dsn: str = typer.Argument(..., help="Database DSN: sqlite:/// | postgresql:// | mysql://"),
    project_dir: Path = typer.Option(Path("."), "--project-dir", "-p"),
    include: list[str] = typer.Option([], "--include", help="Table-name glob(s)."),
    exclude: list[str] = typer.Option([], "--exclude", help="Table-name glob(s) to drop."),
    schema: str | None = typer.Option(
        None, "--schema", help="DB schema (driver default if unset)."
    ),
    allow_write: list[str] = typer.Option(
        [], "--allow-write", help="Enable a write tool: TABLE:OP, OP in {insert, update}."
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Non-interactive; needs --include."),
) -> None:
    """Generate read-only DB tools from a live schema. Requires: pip install 'remote-mcp[db]'."""
    pkg_slug = _require_project_slug(project_dir)
    try:
        writes = _parse_allow_write(allow_write)
    except typer.BadParameter as exc:
        console.print(f"[red]Error: {exc.message}[/red]")
        raise typer.Exit(1) from exc
    from remote_mcp import __version__
    from remote_mcp.sources import IntrospectionError
    from remote_mcp.sources.database.introspect import (
        dialect_of,
        introspect_database,
        sanitize_dsn,
        schema_fingerprint,
    )
    from remote_mcp.sources.database.render import render_database_tools

    try:
        dialect = dialect_of(dsn)
        tables = introspect_database(dsn, schema=schema)
        candidates = [
            Candidate(id=t.name, label=f"{t.name} ({len(t.columns)} cols)") for t in tables
        ]
        chosen = resolve_selection(candidates, include=include, exclude=exclude, tags=[], yes=yes)
    except (IntrospectionError, SelectionError) as exc:
        console.print(f"[red]Error: {exc}[/red]")
        raise typer.Exit(1) from exc

    chosen_names = {c.id for c in chosen}
    selected = [t for t in tables if t.name in chosen_names]
    unknown_writes = set(writes) - chosen_names
    if unknown_writes:
        console.print(
            f"[red]Error: --allow-write names tables outside the selection: "
            f"{', '.join(sorted(unknown_writes))}[/red]"
        )
        raise typer.Exit(1)

    manifest_locator = sanitize_dsn(dsn)
    files, surface_rows = render_database_tools(
        selected,
        writes,
        dialect,
        __version__,
        _display_locator(manifest_locator, dialect),
        pkg_slug=pkg_slug,
    )
    generated_only = list(files.items())
    _attach_registry_updates(
        project_dir,
        pkg_slug,
        files,
        surface_rows,
        ["db"],
        replace_groups={"db"},
    )
    summary = diff_summary(project_dir, files)

    try:
        manifest = load_manifest(project_dir)
    except ManifestError as exc:
        console.print(f"[red]Error: {exc}[/red]")
        raise typer.Exit(2) from exc

    try:
        stage_and_write(project_dir, files)
    except ValueError as exc:
        console.print(f"[red]Error: {exc}[/red]")
        raise typer.Exit(1) from exc

    entry = SourceEntry(
        kind="database",
        name="db",
        locator=manifest_locator,
        source_sha256=schema_fingerprint(selected),
        selected=sorted(chosen_names),
        generated_files=[
            GeneratedFile(path=rel, sha256=hash_bytes(content.encode("utf-8")))
            for rel, content in generated_only
        ],
        generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        generator_version=__version__,
    )
    if not _manifest_entry_unchanged(manifest, entry):
        upsert_source(manifest, entry)
        save_manifest(project_dir, manifest)

    driver = {"sqlite": "aiosqlite", "postgresql": "asyncpg", "mysql": "aiomysql"}[dialect]
    _print_generation_result(
        summary,
        note=f"pip install {driver} and set DATABASE_URL in your deploy env (write tools stay gated by ALLOW_WRITES=false).",
    )


@app.command()
def doctor(
    project_dir: Path = typer.Option(Path("."), "--project-dir", "-p"),
    url: str | None = typer.Option(
        None,
        "--url",
        help="Probe a live remote MCP server (RFC 9728, fail-closed 401, /health, CORS). Works without a local project.",
    ),
    refresh: bool = typer.Option(
        False, "--refresh", help="Re-fetch spec / re-introspect DB to check source drift."
    ),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable output."),
    strict: bool = typer.Option(
        False, "--strict", help="Treat skipped checks (e.g. missing lint-imports) as failures."
    ),
) -> None:
    """Run project invariant checks, drift checks, or a live --url compliance probe.

    Exit: 0 clean, 1 defect or drift, 2 error.
    """
    from remote_mcp.sources.doctor import run_doctor
    from remote_mcp.sources.probe import probe_remote_server

    if url is not None:
        try:
            probe_checks = probe_remote_server(url)
        except ValueError as exc:
            console.print(f"[red]Error: {exc}[/red]")
            raise typer.Exit(2) from exc
        probe_failed = any(c.status == "FAIL" for c in probe_checks)
        if as_json:
            typer.echo(
                json.dumps(
                    {
                        "url": url,
                        "checks": [
                            {"name": c.name, "status": c.status, "detail": c.detail}
                            for c in probe_checks
                        ],
                        "ok": not probe_failed,
                    },
                    indent=2,
                )
            )
        else:
            for c in probe_checks:
                color = "green" if c.status == "PASS" else "red"
                console.print(f"[{color}]{c.status}[/{color}] {c.name}: {c.detail}")
        raise typer.Exit(1 if probe_failed else 0)

    try:
        detect_project_slug(project_dir)
    except FileNotFoundError as exc:
        console.print(f"[red]Error: {exc}[/red]")
        raise typer.Exit(2) from exc

    checks = run_project_checks(project_dir)
    has_failure = any(status == "FAIL" or (strict and status == "SKIP") for _, status, _ in checks)

    manifest_path = Path(project_dir) / MANIFEST_NAME
    drift_report = None
    if manifest_path.is_file():
        try:
            drift_report = run_doctor(project_dir, refresh=refresh)
        except ManifestError as exc:
            console.print(f"[red]Error: {exc}[/red]")
            raise typer.Exit(2) from exc
        if drift_report.has_drift:
            has_failure = True

    if as_json:
        payload: dict[str, object] = {
            "checks": [
                {"name": name, "status": status, "output": output}
                for name, status, output in checks
            ],
            "has_drift": drift_report.has_drift if drift_report else False,
            "sources": drift_report.to_dict()["sources"] if drift_report else [],
        }
        typer.echo(json.dumps(payload, indent=2))
    else:
        for name, status, output in checks:
            color = {"PASS": "green", "SKIP": "yellow", "FAIL": "red"}[status]
            console.print(f"[{color}]{status}[/{color}] {name}")
            if output and status != "PASS":
                console.print(output)
        if drift_report is not None:
            for src in drift_report.sources:
                table = Table(title=f"{src.kind}:{src.name}")
                table.add_column("file")
                table.add_column("status")
                for f in src.files:
                    style = {"clean": "green", "modified": "yellow", "missing": "red"}[f.status]
                    table.add_row(f.path, f"[{style}]{f.status}[/{style}]")
                console.print(table)
                if src.version_drift:
                    console.print(f"  [yellow]version drift:[/yellow] {src.version_drift}")
                console.print(f"  source: {src.source_drift}")

    raise typer.Exit(1 if has_failure else 0)
