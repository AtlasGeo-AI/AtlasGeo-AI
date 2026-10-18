# ==============================================================================
# SCRIPT_ID: commands_mcp_cmd
# DESCRIPTION: Comandos CLI de MCPs (FASE 3). Subcomandos de `atlasgeo mcp`:
#   list                      -> tabla rich con los MCPs de fabrica (builtin_mcps/).
#   connect/disconnect/connections -> conexiones MCP remotas (Supabase).
# INPUTS: {"args": "argparse.Namespace"}
# OUTPUTS: {"stdout": "reportes formateados"}
# DEPENDENCIES: [rich, tools.mcp_connect, paths]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from atlasgeo_ai.paths import builtin_mcps_dir
from atlasgeo_ai.tools.config_store import AtlasConfig

try:  # rich es opcional (fallback a texto plano)
    from rich.console import Console
    from rich.table import Table
    from rich.text import Text

    _HAS_RICH = True
except Exception:  # noqa: BLE001
    _HAS_RICH = False


def _table(title: str, columns: list[str], rows: list[list[str]]) -> None:
    if _HAS_RICH:
        table = Table(title=Text(title), title_justify="left")
        for col in columns:
            table.add_column(col)
        for row in rows:
            # Text(...) evita que Rich interprete "[...]" de rutas/alias como markup
            # (un "[/x]" suelto lanza MarkupError y tumbaba el comando).
            table.add_row(*(Text(str(cell)) for cell in row))
        Console().print(table)
    else:
        print(title)
        print("  " + " | ".join(columns))
        for row in rows:
            print("  " + " | ".join(row))
    print()


def _builtin_mcps() -> list[tuple[str, str]]:
    """MCPs nativos de fábrica: [(nombre, entry)]."""
    root = builtin_mcps_dir()
    out: list[tuple[str, str]] = []
    if not root.exists():
        return out
    for child in sorted(root.iterdir()):
        if not child.is_dir() or child.name in ("__pycache__", ".git"):
            continue
        markers = ("main.py", "server.py", "pyproject.toml", "setup.py")
        src_has_marker = (child / "src").exists() and any(
            p.name in ("server.py", "main.py") for p in (child / "src").rglob("*.py")
        )
        if (child / "__init__.py").exists() or any((child / m).exists() for m in markers) or src_has_marker:
            out.append((child.name, "builtin"))
    return out


def cmd_list(_args) -> None:
    rows: list[list[str]] = []
    for name, _tipo in _builtin_mcps():
        rows.append([name, "nativo", "builtin_mcps/" + name, "-"])
    _table("MCPs de fabrica", ["nombre", "tipo", "ruta", "activo"], rows)


__all__ = ["cmd_list"]


# --------------------------------------------------------------- conexiones MCP remotas (Supabase)


def cmd_connect(args) -> None:
    """`atlasgeo mcp connect <cliente> --json '{...}' | --file x.json`: valida, agrega al cliente y guarda en AtlasGeo."""
    import sys

    from atlasgeo_ai.tools import mcp_connect

    if args.json_text is not None:
        text = args.json_text
    elif args.file == "-":
        text = sys.stdin.read()
    else:
        try:
            with open(args.file, encoding="utf-8-sig") as fh:
                text = fh.read(mcp_connect.MAX_TEXT + 1)
        except OSError as exc:
            raise SystemExit(f"Error: no se pudo leer {args.file}: {exc}") from exc
    try:
        rep = mcp_connect.connect(args.client, text, args.name)
    except mcp_connect.ConnectError as exc:
        raise SystemExit(f"Error: {exc}") from exc
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Error: no se pudo escribir la configuracion del cliente: {exc}") from exc
    estado = rep.get("estado")
    if estado == "escrito":
        print(f"\n  Listo: '{rep['name']}' agregado a {rep.get('path')} y guardado en AtlasGeo.")
        print("  Reinicia o reconecta tu cliente LLM para que cargue el MCP.\n")
    elif estado == "manual":
        raise SystemExit(f"Configuracion manual: {rep.get('motivo')}")
    else:
        raise SystemExit(f"Error: {rep.get('motivo') or estado}")


def cmd_disconnect(args) -> None:
    from atlasgeo_ai.tools import mcp_connect

    try:
        rep = mcp_connect.disconnect(args.name, args.client)
    except mcp_connect.ConnectError as exc:
        raise SystemExit(f"Error: {exc}") from exc
    print()
    for r in rep["clientes"]:
        print(f"  {r.get('client')}: {r.get('estado')}" + (f" ({r.get('path')})" if r.get("path") else ""))
    print()


def cmd_connections(_args) -> None:
    conns = AtlasConfig().list_mcp_connections_public()
    rows = []
    for name, c in sorted(conns.items()):
        for client, v in sorted((c.get("clients") or {}).items()):
            e = v.get("entry") or {}
            where = e.get("url") or e.get("httpUrl") or e.get("serverUrl") or " ".join(
                [str(x) for x in ([e["command"]] if isinstance(e.get("command"), str) else e.get("command") or [])]
                + [str(a) for a in e.get("args") or []])
            rows.append([name, client, where, v.get("path") or "-"])
    if not rows:
        print("\n  No hay conexiones MCP guardadas. Usa: atlasgeo mcp connect <cliente> --file conexion.json\n")
        return
    _table("Conexiones MCP guardadas", ["Nombre", "Cliente", "Destino", "Archivo de config"], rows)
