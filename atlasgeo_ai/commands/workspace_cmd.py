# ==============================================================================
# SCRIPT_ID: commands_workspace_cmd
# DESCRIPTION: Comandos CLI de workspaces (FASE 5). Subcomandos de
#   `atlasgeo workspace`:
#   create <nombre> [--path <ruta>]  -> crea un directorio de trabajo físico en
#                                        la ruta indicada (default:
#                                        ~/.atlasgeo/workspace/<nombre>).
#   add <ruta_local> [--alias <nombre>] -> mapea un directorio existente del
#                                        sistema del usuario como workspace.
#   rescan [alias]                   -> re-escanea el workspace activo (o el
#                                        indicado) para catalogar capas GIS y
#                                        documentos.
#   list                             -> muestra workspaces creados y mapeados
#                                        con su estado (ruta, origen, existencia).
#   remove <alias> [--delete]        -> des-registra el workspace. NUNCA borra
#                                        datos de un directorio mapeado externo;
#                                        --delete solo elimina la carpeta si fue
#                                        creada por AtlasGeo.
# INPUTS: {"args": "argparse.Namespace"}
# OUTPUTS: {"stdout": "reportes formateados"}
# DEPENDENCIES: [rich, tools.resources, tools.config_store, gateway.workspace]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from pathlib import Path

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


def _counts_str(counts: dict) -> str:
    parts = [f"{k}={v}" for k, v in sorted(counts.items()) if v]
    return ", ".join(parts) if parts else "-"


def _print_loaded(rep: dict) -> None:
    print(f"Workspace '{rep['workspace']}' -> {rep['path']}")
    print(f"  Catálogo: {_counts_str(rep.get('counts', {}))}")
    if rep.get("utm_zone"):
        print(f"  Zona UTM de trabajo: {rep['utm_zone']} (EPSG:{rep.get('epsg')})")
    if rep.get("project"):
        print(f"  Proyecto registrado: .atlasgeo/ en {rep['project']['atlasgeo_dir']}")
    print()


def workspace_create(args) -> None:
    """Crea un directorio de trabajo físico y lo registra como workspace."""
    from atlasgeo_ai.paths import workspace_dir
    from atlasgeo_ai.tools import resources

    path = getattr(args, "path", "") or str(workspace_dir() / args.nombre)
    rep = resources.add_workspace(args.nombre, path, create=True, origen="creado",
                                  utm_zone=getattr(args, "utm", "") or "", require_utm=True)
    if rep.get("estado") == "no_encontrado":
        print(f"Error: no se pudo crear la carpeta: {rep.get('ruta')}")
        print()
        return
    if rep.get("estado") in ("sin_nombre", "utm_requerida"):
        print(f"Error: {rep.get('detalle')}")
        print()
        return
    print(f"Workspace '{rep['workspace']}' CREADO -> {rep['path']}")
    _print_loaded(rep)


def workspace_add(args) -> None:
    """Mapea un directorio existente del usuario como área de trabajo."""
    from atlasgeo_ai.tools import resources

    alias = getattr(args, "alias", None) or Path(args.ruta_local).name
    rep = resources.add_workspace(alias, args.ruta_local, create=False, origen="mapeado",
                                  utm_zone=getattr(args, "utm", "") or "", require_utm=True)
    if rep.get("estado") == "no_encontrado":
        print(f"Error: carpeta no encontrada: {rep.get('ruta')}")
        print()
        return
    if rep.get("estado") in ("sin_nombre", "utm_requerida"):
        print(f"Error: {rep.get('detalle')}")
        print()
        return
    print(f"Workspace '{rep['workspace']}' MAPEADO -> {rep['path']}")
    _print_loaded(rep)


def workspace_rescan(args) -> None:
    """Re-escanea el workspace activo (o el indicado por alias)."""
    from atlasgeo_ai.gateway.workspace import focus_workspace
    from atlasgeo_ai.tools import resources

    name = getattr(args, "alias", None) or focus_workspace()
    if not name:
        print("Error: no hay workspace activo. Usa 'atlasgeo workspace rescan <alias>'.")
        print()
        return
    rep = resources.rescan_workspace(name)
    if rep.get("estado") == "no_registrado":
        print(f"Error: workspace '{name}': no registrado")
        print()
        return
    print(f"Workspace '{rep['workspace']}' re-escaneado")
    print(f"  Catálogo: {_counts_str(rep.get('counts', {}))}")
    if rep.get("project"):
        print(f"  Mapa .atlasgeo/ATLASGEO.md actualizado en {rep['project']['atlasgeo_dir']}")
    print()


def workspace_list(_args) -> None:
    """Muestra los workspaces creados y mapeados con su estado."""
    from atlasgeo_ai.tools import resources

    config = AtlasConfig()
    ws = resources.list_workspaces(config)
    active = set(config.get_active_workspaces())
    rows: list[list[str]] = []
    for name, info in sorted(ws.items()):
        path = info.get("path", "")
        origen = info.get("origen", "") or "-"
        origen = "creado" if origen == "creado" else ("mapeado" if origen == "mapeado" else "-")
        estado = "ok" if Path(path).exists() else "faltante"
        marca = " *" if name in active else ""
        rows.append([
            name + marca,
            origen,
            path,
            estado,
            str(info.get("scanned_at", ""))[:16],
            _counts_str(info.get("counts", {})),
        ])
    _table("Workspaces (creados y mapeados)  [* = activo]",
           ["alias", "origen", "ruta", "estado", "escaneado", "catálogo"], rows)


def workspace_remove(args) -> None:
    """Des-registra un workspace sin borrar datos externos mapeados."""
    from atlasgeo_ai.tools import resources

    config = AtlasConfig()
    entry = config.list_workspaces().get(args.alias)
    if entry is None:
        print(f"Workspace '{args.alias}': no registrado")
        print()
        return

    delete = bool(getattr(args, "delete", False))
    origen = entry.get("origen", "")
    if delete and origen == "mapeado":
        print(f"Advertencia: '{args.alias}' es un directorio MAPEADO externo; sus "
              f"datos NUNCA se borran. Solo se des-registra.")
        delete = False

    rep = resources.remove_workspace(args.alias)
    if rep.get("estado") == "no_registrado":
        print(f"Workspace '{args.alias}': no registrado")
    else:
        print(f"Workspace '{args.alias}': {rep['estado']} (sin tocar datos)")
        if delete and origen == "creado":
            folder = entry.get("path", "")
            if folder and Path(folder).is_dir():
                import shutil

                from atlasgeo_ai.paths import workspace_dir

                # `workspace create --path <carpeta existente>` marca el origen como
                # "creado" aunque la carpeta ya tuviera datos del usuario: solo se
                # borra lo que vive bajo ~/.atlasgeo/workspace (lo creado por AtlasGeo).
                try:
                    inside = Path(folder).resolve().is_relative_to(workspace_dir().resolve()) \
                        and Path(folder).resolve() != workspace_dir().resolve()
                except (OSError, ValueError):
                    inside = False
                if not inside:
                    print(f"  Advertencia: '{folder}' está fuera de {workspace_dir()}; "
                          "no se borra (elimínala a mano si quieres).")
                else:
                    shutil.rmtree(folder, ignore_errors=True)
                    print(f"  Carpeta creada eliminada: {folder}")
    print()


def workspace_put(args) -> None:
    """Copia archivos/carpetas a un workspace, re-cataloga y convierte documentos."""
    from atlasgeo_ai.tools import resources

    rep = resources.put_files(args.alias, args.paths, force=args.force, ingest=not args.no_ingest)
    if rep.get("estado") == "no_registrado":
        print(f"Workspace '{args.alias}': no registrado")
        print()
        return
    print(f"Workspace '{args.alias}': {rep['copiados']} archivo(s) copiado(s)"
          + (f", {len(rep['omitidos'])} omitido(s) (ya existen; usa --force)" if rep["omitidos"] else ""))
    for r in rep.get("ingested", []):
        if r.get("ok"):
            print(f"  📄 {r['file']} -> {'skill' if r['destino'] == 'skill' else 'Docs del cerebro'}")
        else:
            print(f"  ✗ {r['file']}: {r['error']}")
    print(f"  catálogo: {_counts_str(rep.get('counts', {}))}")
    print()


def workspace_files(args) -> None:
    """Lista los archivos catalogados (opcionalmente de una categoría)."""
    from atlasgeo_ai.gateway.workspace import CATEGORY_ORDER, get_catalog

    try:
        data = get_catalog(args.alias)
    except (KeyError, FileNotFoundError):
        print(f"Workspace '{args.alias}': no registrado")
        print()
        return
    cats = [args.categoria] if args.categoria else CATEGORY_ORDER
    rows: list[list[str]] = []
    for cat in cats:
        for f in data["catalog"].get(cat, []):
            rows.append([cat, f["path"], f"{f['size'] / 1024:.0f} KB"])
    _table(f"Archivos de '{args.alias}'", ["categoría", "ruta", "tamaño"], rows or [["-", "(sin archivos)", "-"]])


__all__ = [
    "workspace_put",
    "workspace_files",
    "workspace_create",
    "workspace_add",
    "workspace_rescan",
    "workspace_list",
    "workspace_remove",
]