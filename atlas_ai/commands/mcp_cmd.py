# ==============================================================================
# SCRIPT_ID: commands_mcp_cmd
# DESCRIPTION: Comandos CLI de MCPs (FASE 3). Subcomandos de `atlas-ai mcp`:
#   add <url-git|ruta-local>  -> clona/copia a ~/.atlasai/mcps/<nombre>,
#                                limpia (.git, .venv, tests) e instala deps.
#   list                      -> tabla rich combinando MCPs nativos
#                                (builtin_mcps/) con los del usuario (~/.atlasai/mcps/).
#   remove <nombre>           -> elimina la carpeta en ~/.atlasai/mcps/.
#   update <nombre>           -> actualiza el repo clonado (git pull).
# INPUTS: {"args": "argparse.Namespace"}
# OUTPUTS: {"stdout": "reportes formateados"}
# DEPENDENCIES: [rich, tools.mcp_mgr, paths]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlas_ai.paths import builtin_mcps_dir
from atlas_ai.tools import mcp_mgr
from atlas_ai.tools.config_store import AtlasConfig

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


def _user_mcps() -> list[tuple[str, dict[str, Any]]]:
    """MCPs del perfil de usuario registrados: [(nombre, info)]."""
    return sorted(AtlasConfig().list_mcps().items())


def cmd_add(args) -> None:
    from atlas_ai.views.cli import ux

    try:
        rep = mcp_mgr.add_mcp(
            args.source, name=args.name, yes=args.yes,
            allow_risky=bool(getattr(args, 'allow_risky', False)),
        )
    except SystemExit as exc:
        print(ux.err(f"  {exc}"))
        print()
        raise SystemExit(1) from None

    if rep.get("estado") in ("bloqueado", "rechazado_riesgo"):
        for line in rep.get("revision_lines", []):
            print(line)
        why = ("no se puede instalar (falta punto de entrada)" if rep["estado"] == "bloqueado"
               else "hallazgos de riesgo: revisa el reporte y usa --allow-risky si confías en el origen")
        print(ux.err(f"MCP '{rep['mcp']}': {why}"))
        print()
        raise SystemExit(1)
    if rep.get("estado") == "cancelado":
        print(ux.warn(f"MCP '{rep['mcp']}': cancelado"))
        return
    print(f"MCP '{rep['mcp']}' registrado -> {rep.get('path', '')}")
    hc = rep.get("healthcheck")
    if hc is not None:
        if hc["ok"]:
            print(ux.ok(f"  arranca y expone {len(hc['tools'])} tool(s): {', '.join(hc['tools'][:6])}"))
        else:
            print(ux.warn(f"  NO responde ({hc['error']}) -> registrado INACTIVO"))
    if rep.get("install", {}).get("deps") in ("instaladas", "omitido"):
        print(f"  deps: {rep['install']['deps']}")
    if rep.get("install", {}).get("deps") == "fallo":
        print(f"  deps: FALLO -> {rep['install'].get('salida', '')[:300]}")
    print()


def cmd_list(_args) -> None:
    rows: list[list[str]] = []
    for name, _tipo in _builtin_mcps():
        rows.append([name, "nativo", "builtin_mcps/" + name, "-"])
    for name, info in _user_mcps():
        active = "si" if info.get("active") else "no"
        rows.append([name, "usuario", info.get("path", ""), active])
    _table("MCPs (nativos + usuario)", ["nombre", "tipo", "ruta", "activo"], rows)


def cmd_remove(args) -> None:
    rep = mcp_mgr.remove_mcp(args.name, yes=True, delete_folder=True)
    if rep.get("estado") == "no_registrado":
        print(f"MCP '{args.name}': no registrado")
    else:
        print(f"MCP '{rep['mcp']}': {rep['estado']}" +
              (f" (carpeta {rep['carpeta']})" if rep.get("carpeta") else ""))
    print()


def cmd_update(args) -> None:
    rep = mcp_mgr.update_mcp(args.name)
    if rep.get("estado") == "no_registrado":
        print(f"MCP '{args.name}': no registrado")
    elif rep.get("estado") == "sin_git":
        print(f"MCP '{args.name}': {rep.get('salida', 'Git no está instalado. Instale Git para esta operación.')}")
    else:
        print(f"MCP '{rep['mcp']}': {rep['estado']}")
        if rep.get("salida"):
            print(f"  {rep['salida'][:400]}")
    print()


__all__ = ["cmd_add", "cmd_list", "cmd_remove", "cmd_update"]
