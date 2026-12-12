# ==============================================================================
# SCRIPT_ID: commands_db_cmd
# DESCRIPTION: Comandos CLI de bases de datos espaciales: `atlasgeo spatialite`
#   (add / list / remove / tables), `atlasgeo postgis` (add / list / remove / enable /
#   extensions / schemas / tables) y `atlasgeo preflight` (geometrias invalidas e indices).
# INPUTS: {"args": "argparse.Namespace"}
# OUTPUTS: {"stdout": "reportes formateados"}
# DEPENDENCIES: [rich, tools.resources, tools.config_store]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from pathlib import Path

from atlasgeo_ai.gateway import spatial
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
    from atlasgeo_ai.gateway import gdb

    if not (path.is_file() or gdb.is_gdb(path)):
        print(f"Error: '{path}' no existe o no es un archivo (una Geodatabase es la CARPETA que termina en .gdb).")
        return
    if path.suffix.lower() not in spatial.SUPPORTED_EXTS:
        print(f"Advertencia: '{path.suffix}' no es una extensión espacial típica "
              f"({', '.join(spatial.SUPPORTED_EXTS)}). Se registra igualmente.")
    rep = add_spatial_db(args.alias, str(path))
    if rep.get("estado") == "no_encontrado":
        print(f"Error: BD no encontrada: {rep.get('path')}")
        return
    if rep.get("estado") == "invalida":
        print(f"Error: {rep.get('detalle') or 'BD no valida'}")
        return
    if rep.get("tipo") == "geodatabase":
        print(f"Geodatabase '{rep['db']}' registrada (solo lectura) -> {rep['path']}")
        print(f"  Capas: {', '.join(rep.get('capas') or [])}")
        print()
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


def postgis_extensions(args) -> None:
    """`atlasgeo postgis extensions <alias> [--install EXT ...] [--check]`.

    Sin flags y en una terminal: lista el estado y deja MARCAR cuales instalar (checklist) con una confirmacion final.
    `--install` instala sin preguntar (invocarlo es el consentimiento). Solo la lista cerrada de pg_extensions."""
    import asyncio
    import sys

    from atlasgeo_ai.gateway import migrate, pg_extensions
    from atlasgeo_ai.views.cli import ux

    try:
        st = asyncio.run(pg_extensions.extension_status(args.alias))
        print()
        if not st["postgis"]:
            print(f"  PostGIS NO esta instalado en '{args.alias}'. Primero: atlasgeo postgis enable {args.alias}\n")
        rows = []
        for e in st["extensions"]:
            if e["installed"]:
                rows.append((e["name"], f"instalada {e['version']}", "ok"))
            elif e["available"]:
                rows.append((e["name"], "disponible, sin instalar", "warn"))
            else:
                rows.append((e["name"], "el servidor no la ofrece", "dim"))
        ux.table(rows, title=f"Extensiones espaciales en '{args.alias}'")

        wanted = [pg_extensions.check_name(n) for n in (args.install or [])]
        todo = {e["name"]: e for e in st["extensions"] if not e["installed"] and e["available"]}
        if not wanted and not getattr(args, "check", False) and todo and sys.stdin.isatty():
            picked = ux.checklist(
                "Marca las que quieras instalar (Enter sin marcar = ninguna)",
                [(n, e["label"], e["desc"], False) for n, e in todo.items()])
            if picked:
                for n in picked:
                    print(f"\n  {n}:")
                    for s in todo[n]["sql"]:
                        print(f"    {s};")
                if ux.confirm(f"¿Instalar {', '.join(picked)} en '{args.alias}'?", default=False):
                    wanted = picked
        elif not wanted and todo and not getattr(args, "check", False):
            print(f"\n  Instala con: atlasgeo postgis extensions {args.alias} --install <extension>\n")
        if getattr(args, "check", False):
            print()
            return
        for n in wanted:
            res = asyncio.run(pg_extensions.install_extension(args.alias, n))
            print(f"\n  Listo: {res['name']} {res['version']} " + ("(ya estaba)" if res["ya_estaba"] else "instalada."))
    except migrate.MigrationError as exc:
        raise SystemExit(f"Error: {exc}") from exc
    print()


def _print_tables(title: str, source: str, schema: str) -> None:
    import asyncio

    from atlasgeo_ai.gateway import migrate

    try:
        names = asyncio.run(migrate.list_source_tables(source, schema))
    except migrate.MigrationError as exc:
        raise SystemExit(f"Error: {exc}") from exc
    _table(title, ["tabla"], [[name] for name in names])


def spatialite_tables(args) -> None:
    """`atlasgeo spatialite tables <alias>`: tablas de una base espacial registrada."""
    _print_tables(f"Tablas de '{args.alias}'", args.alias, "public")


def _workspace_info(name: str) -> dict:
    """{name, path, epsg} de un workspace registrado (o termina con el error)."""
    from atlasgeo_ai.gateway import workspace

    info = workspace.workspace_info(name)
    if info is None:
        raise SystemExit(f"Error: no existe el workspace '{name}' (atlasgeo workspace list).")
    return info


def spatialite_create(args) -> None:
    """`atlasgeo spatialite create <nombre> --formato gpkg|spatialite|gdb --workspace W`."""
    from atlasgeo_ai.tools import db_store

    try:
        res = db_store.create(args.formato, args.nombre, _workspace_info(args.workspace))
    except (db_store.StoreError, OSError, ValueError) as exc:
        raise SystemExit(f"Error: {exc}") from exc
    estado = "ya existia" if res["existed"] else "creada"
    print(f"Base {estado}: {res['path']}" + (f" (registrada como '{res['db']}')" if res.get("db") else f". {res.get('note', '')}"))


def spatialite_save(args) -> None:
    """`atlasgeo spatialite save <base> --capa ruta[=tabla] ... --workspace W [--reemplazar]`."""
    from atlasgeo_ai.tools import db_store

    layers = []
    for item in args.capa:
        path, _, table = item.partition("=")
        layers.append({"path": path.strip(), **({"name": table.strip()} if table.strip() else {})})
    try:
        res = db_store.save_layers(args.base, layers, _workspace_info(args.workspace),
                                   confirm_destructive=args.reemplazar)
    except (db_store.StoreError, OSError, ValueError) as exc:
        raise SystemExit(f"Error: {exc}") from exc
    for layer in res["layers"]:
        print(f"{layer['name']}: {layer['features']} entidades")
    print(f"-> {res['path']}" + (f" (base '{res['db']}')" if res.get("db") else ""))


def _extract(args, source: str) -> None:
    """Subconjunto de una tabla -> GeoPackage en outputs/ del workspace (misma logica que la tool db_extract_layer)."""
    import asyncio

    from atlasgeo_ai.tools import layer_extract

    info = _workspace_info(args.workspace)
    output = Path(info["path"]) / layer_extract.OUTPUT_DIR / f"{layer_extract.safe_name(args.nombre)}.gpkg" if args.nombre else ""
    try:
        res = asyncio.run(layer_extract.extract(
            source, args.alias, args.tabla, info,
            schema=getattr(args, "esquema", "public"), where=args.where, intersects=args.intersects, output=output,
            replace=args.reemplazar))
    except (layer_extract.ExtractError, ValueError, KeyError, RuntimeError) as exc:
        raise SystemExit(f"Error: {exc}") from exc
    print(f"{res['features']} entidades -> {res['path']} (EPSG:{res['epsg']})")


def spatialite_extract(args) -> None:
    """`atlasgeo spatialite extract <alias> --tabla T --workspace W [--where ...] [--intersects AOI] [--nombre N]`."""
    _extract(args, "spatial_db")


def postgis_extract(args) -> None:
    """`atlasgeo postgis extract <alias> --tabla T --workspace W [--esquema S] [--where ...] [--intersects AOI]`."""
    _extract(args, "postgis")


def postgis_schemas(args) -> None:
    """`atlasgeo postgis schemas <alias>`: esquemas con tablas espaciales (el origen de `migrate --origen-esquema`)."""
    import asyncio

    from atlasgeo_ai.gateway import migrate, postgis

    if args.alias not in postgis.registered_conns():
        raise SystemExit(f"Error: '{args.alias}' no es una conexion PostGIS registrada (atlasgeo postgis list).")
    try:
        schemas = asyncio.run(migrate.list_source_schemas(args.alias))
    except Exception as exc:  # noqa: BLE001 - sin conexion, sin PostGIS, credenciales...
        raise SystemExit(f"Error: {exc}") from exc
    _table(f"Esquemas con tablas espaciales en '{args.alias}'", ["esquema"], [[name] for name in schemas])


def postgis_tables(args) -> None:
    """`atlasgeo postgis tables <alias> [--esquema S]`: tablas con geometria de un esquema."""
    _print_tables(f"Tablas de '{args.alias}' (esquema {args.esquema})", args.alias, args.esquema)


_PREFLIGHT_EXIT = {"ok": 0, "revisar": 1, "falta_filtro": 2}


def db_preflight(args) -> None:
    """`atlasgeo preflight <base> <tabla> [--donde COND]`: geometrias invalidas del subconjunto e indices (solo lectura).

    Codigo de salida: 0 todo bien, 1 hay invalidas o no se pudo validar, 2 falta el filtro en una tabla grande."""
    import asyncio

    from atlasgeo_ai.gateway import geom_preflight, postgis

    target = {"conn": args.base} if args.base in postgis.registered_conns() else {"db": args.base}
    try:
        report = asyncio.run(geom_preflight.run({
            **target, "table": args.tabla, "schema": args.esquema, "geom_column": args.geom,
            "where": args.donde, "tabla_completa": args.tabla_completa,
        }))
    except (ValueError, RuntimeError, FileNotFoundError) as exc:
        raise SystemExit(f"Error: {exc}") from exc
    _print_preflight(report)
    raise SystemExit(_PREFLIGHT_EXIT.get(report["estado"], 1))


def _print_preflight(report: dict) -> None:
    rows = report.get("filas_aprox_tabla")
    print(f"\nVerificacion previa: {report['tabla']}  ({report['motor']})")
    print(f"  Filas de la tabla (aprox.): {rows if rows is not None else 'sin estimar'}")
    idx = report["indices"]
    print(f"  Indice espacial: {idx['espacial'] or 'NO existe'}")
    for other in idx["otros"]:
        print(f"  Otro indice: {other}")
    if report["estado"] == "falta_filtro":
        print(f"\n  {report['mensaje']}\n")
        return
    sub = report["subconjunto"]
    print(f"\n  Subconjunto validado: {sub['filtro']}")
    if "validacion_error" in sub:
        print(f"  No se pudo validar: {sub['validacion_error']}\n  {sub['nota']}")
    else:
        print(f"  Filas: {sub['filas']}   invalidas: {sub['invalidas']}   nulas: {sub['geometrias_nulas']}   "
              f"vertices maximos: {sub['max_vertices'] if sub['max_vertices'] is not None else '-'}")
        for reason in sub.get("motivos", []):
            print(f"    - {reason['motivo']} ({reason['n_muestra']} en la muestra)")
    for rec in report.get("recomendaciones", []):
        print(f"\n  > {rec}")
    print()


__all__ = [
    "db_preflight",
    "postgis_extensions",
    "postgis_enable",
    "postgis_schemas",
    "postgis_tables",
    "spatialite_add",
    "spatialite_list",
    "spatialite_remove",
    "spatialite_tables",
    "postgis_add",
    "postgis_list",
    "postgis_remove",
]