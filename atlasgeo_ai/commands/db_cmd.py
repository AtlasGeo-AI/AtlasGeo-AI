# ==============================================================================
# SCRIPT_ID: commands_db_cmd
# DESCRIPTION: Comandos CLI de bases de datos espaciales (FASE 4). Subcomandos
#   de `atlasgeo spatialite` y `atlasgeo postgis`:
#   spatialite add <ruta> --alias <nombre>  -> valida el archivo .db/.sqlite y
#                                               lo registra en atlasgeo_config.json.
#   spatialite list / remove <alias>
#   postgis add --alias --host --port --dbname --user --password
#   postgis list (oculta contraseñas) / remove <alias>
# INPUTS: {"args": "argparse.Namespace"}
# OUTPUTS: {"stdout": "reportes formateados"}
# DEPENDENCIES: [rich, tools.resources, tools.config_store]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from pathlib import Path

from atlasgeo_ai.tools.config_store import AtlasConfig
from atlasgeo_ai.tools.resources import (
    add_postgis_conn,
    add_spatial_db,
    list_postgis_conns,
    list_spatial_dbs,
    remove_postgis_conn,
    remove_spatial_db,
)

try:  # rich es opcional (fallback a texto plano)
    from rich.console import Console
    from rich.table import Table
    from rich.text import Text

    _HAS_RICH = True
except Exception:  # noqa: BLE001
    _HAS_RICH = False

_SPATIAL_EXT = (".sqlite", ".sqlite3", ".db", ".gpkg", ".spatialite")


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


# ---------------------------------------------------------------------------
# SpatiaLite
# ---------------------------------------------------------------------------

def spatialite_add(args) -> None:
    path = Path(args.path).expanduser()
    if not path.is_absolute():
        from atlasgeo_ai.paths import repo_root

        # Primero relativa a la carpeta actual (lo que el usuario espera al teclear
        # `atlasgeo spatialite add datos.gpkg`); si no existe, relativa al repo.
        cwd_path = (Path.cwd() / path).resolve()
        path = cwd_path if cwd_path.is_file() else (repo_root() / path).resolve()
    if not path.is_file():
        print(f"Error: '{path}' no existe o no es un archivo.")
        return
    if path.suffix.lower() not in _SPATIAL_EXT:
        print(f"Advertencia: '{path.suffix}' no es una extensión espacial típica "
              f"({', '.join(_SPATIAL_EXT)}). Se registra igualmente.")
    rep = add_spatial_db(args.alias, str(path))
    if rep.get("estado") == "no_encontrado":
        print(f"Error: BD no encontrada: {rep.get('path')}")
        return
    print(f"SpatiaLite '{rep['db']}' registrada -> {rep['path']}")
    print()


def spatialite_list(_args) -> None:
    dbs = list_spatial_dbs(AtlasConfig())
    rows = []
    for name, info in sorted(dbs.items()):
        raw = str(info.get("path", "")) if isinstance(info, dict) else ""
        # Path("") == "." existe siempre: una ruta vacia no es una BD presente.
        rows.append([name, raw, "ok" if raw and Path(raw).exists() else "faltante"])
    _table("Bases espaciales registradas (SpatiaLite/GeoPackage)",
           ["alias", "ruta", "estado"], rows)


def spatialite_remove(args) -> None:
    rep = remove_spatial_db(args.alias)
    if rep.get("estado") == "no_registrada":
        print(f"SpatiaLite '{args.alias}': no registrada")
    else:
        print(f"SpatiaLite '{args.alias}': {rep['estado']}")
    print()


# ---------------------------------------------------------------------------
# PostGIS
# ---------------------------------------------------------------------------

def postgis_add(args) -> None:
    rep = add_postgis_conn(
        args.alias,
        host=args.host,
        port=args.port,
        user=args.user,
        password=args.password,
        dbname=args.dbname,
    )
    print(f"PostGIS '{rep['conn']}' registrada -> "
          f"{rep['host']}:{rep['port']}/{rep['dbname']} (user={rep['user']}, "
          f"password={'***' if rep['password_set'] else 'vacía'})")
    print()


def postgis_list(_args) -> None:
    conns = list_postgis_conns(AtlasConfig())
    rows = []
    for name, info in sorted(conns.items()):
        rows.append([
            name,
            info.get("host", ""),
            str(info.get("port", "")),
            info.get("dbname", ""),
            info.get("user", ""),
            "***" if info.get("password") else "-",
        ])
    _table("Conexiones PostGIS registradas", ["alias", "host", "puerto", "db", "user", "password"], rows)


def postgis_remove(args) -> None:
    rep = remove_postgis_conn(args.alias)
    if rep.get("estado") == "no_registrada":
        print(f"PostGIS '{args.alias}': no registrada")
    else:
        print(f"PostGIS '{args.alias}': {rep['estado']}")
    print()


def postgis_enable(args) -> None:
    """`atlasgeo postgis enable <alias> [--check]`: instala (o comprueba) la extension PostGIS en el servidor.

    Requisito para migrar a Supabase. Es una escritura en el servidor remoto: solo se ejecuta al invocar este comando."""
    import asyncio

    from atlasgeo_ai.gateway import migrate

    try:
        st = asyncio.run(migrate.postgis_status(args.alias))
        print()
        if st["installed"]:
            print(f"  PostGIS ya esta instalado en '{args.alias}' (version {st['version']}, esquema {st['schema']}).\n")
            return
        if getattr(args, "check", False):
            print(f"  PostGIS NO esta instalado en '{args.alias}'. Instalalo con: atlasgeo postgis enable {args.alias}\n")
            return
        if not st["available"]:
            raise SystemExit(f"Error: el servidor de '{args.alias}' no ofrece la extension PostGIS.")
        print("  Instalando PostGIS con:")
        for stmt in st["sql"]:
            print(f"    {stmt};")
        res = asyncio.run(migrate.install_postgis(args.alias))
    except migrate.MigrationError as exc:
        raise SystemExit(f"Error: {exc}") from exc
    print(f"\n  Listo: PostGIS {res['version']} instalado en el esquema '{res['schema']}'.\n")


__all__ = [
    "postgis_enable",
    "spatialite_add",
    "spatialite_list",
    "spatialite_remove",
    "postgis_add",
    "postgis_list",
    "postgis_remove",
]