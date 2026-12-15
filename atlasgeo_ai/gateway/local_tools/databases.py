"""Bases espaciales (SpatiaLite/GeoPackage/GDB), PostGIS registrados, migraciones y extensiones."""

from __future__ import annotations

import asyncio
import contextlib
import json
from pathlib import Path
from typing import Any

from atlasgeo_ai.gateway import global_guard
from atlasgeo_ai.databases import gdb, postgis, spatial
from atlasgeo_ai.gateway.local_tools.common import _error, _json
from atlasgeo_ai.workspaces import workspace


def _cell(value: Any) -> Any:
    """Valor JSON-serializable de una celda (tipos no basicos -> texto; bytes -> hex, p. ej. EWKB)."""
    if isinstance(value, (str, int, float, bool, type(None))):
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    return str(value)


def _rows_to_serializable(res: dict[str, Any]) -> dict[str, Any]:
    """Filas -> listas de valores en el orden de `columns`.

    SpatiaLite entrega filas como secuencias; PostGIS (asyncpg) como diccionarios {columna: valor}. Iterar un
    diccionario da sus CLAVES: antes el LLM recibia los nombres de las columnas en lugar de los valores."""
    columns = list(res.get("columns", []))
    rows: list[list[Any]] = []
    for row in res.get("rows", []):
        if isinstance(row, dict):
            values = [row.get(c) for c in columns] if columns else list(row.values())
        else:
            values = list(row)
        rows.append([_cell(c) for c in values])
    return {"columns": columns, "rows": rows, "truncated": res.get("truncated", False)}


async def _handle_spatial_dbs(args: dict[str, Any]) -> dict[str, Any]:
    detail = bool(args.get("detail", True))
    dbs = spatial.registered_dbs()
    payload: dict[str, Any] = {
        "spatialite_dll": spatial.spatialite_enabled(),
        "bases_de_datos": {},
    }
    for name, entry in sorted(dbs.items()):
        p = Path(entry["path"])
        es_gdb = gdb.is_gdb(p)
        info: dict[str, Any] = {"path": str(p), "existe": p.is_file() or es_gdb}
        if not p.exists():
            info["aviso"] = "El archivo/carpeta no existe en disco: se movio o se borro. Actualiza la ruta o quita el registro."
        elif es_gdb:
            info["tipo"] = "geodatabase (solo lectura, sin ATTACH)"
        elif p.is_dir():
            info["aviso"] = "Es una carpeta, no un archivo SpatiaLite/GeoPackage: usa db_migrate o QGIS gdal:convertformat."
        if detail and info["existe"]:
            with contextlib.suppress(Exception):
                info["tablas"] = await spatial.list_tables(str(p))
            with contextlib.suppress(Exception):
                info["capas"] = await spatial.list_layers(str(p))
        payload["bases_de_datos"][name] = info

    # Solo workspaces ACTIVOS: son los unicos cuyas BDs puede abrir spatial.resolve_db_path (confinamiento).
    for name, full in sorted(spatial.workspace_dbs().items()):
        payload["bases_de_datos"][name] = {
            "path": full,
            "existe": Path(full).is_file(),
            "workspace": name.split(":", 1)[0],
        }
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_spatial_db_schema(args: dict[str, Any]) -> dict[str, Any]:
    try:
        db_path = spatial.resolve_db_path(args["db"])
    except ValueError as exc:
        return _error(f"[gateway] {exc}")
    try:
        table = args.get("table")
        if table:
            payload = {
                "db": args["db"],
                "tabla": table,
                "esquema": await spatial.table_schema(db_path, table),
            }
        else:
            payload = {
                "db": args["db"],
                "tablas": await spatial.list_tables(db_path),
                "capas_vectoriales": await spatial.list_layers(db_path),
            }
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] spatial_db_schema fallo: {exc}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


MAX_WRITE_STATEMENTS = 20


async def _handle_spatial_db_write(args: dict[str, Any]) -> dict[str, Any]:
    """CRUD de SpatiaLite/GeoPackage con el mismo guardian que PostGIS: borrar o sobrescribir exige confirmacion."""
    from atlasgeo_ai.executor.sql_guard import SQLConfirmationRequired, SQLGuardError, split_statements, validate_write

    try:
        db_path = spatial.resolve_db_path(args["db"])
    except ValueError as exc:
        return _error(f"[gateway] {exc}")
    confirm = bool(args.get("confirm_destructive"))
    is_global = spatial.is_global_db(db_path)
    if is_global and not args.get("confirm_global_write"):
        return _error(global_guard.refusal("spatial_db_write", str(args["db"]), "cambiaras"))
    try:
        statements = split_statements(str(args.get("sql") or ""), "sqlite")
        if not statements:
            return _error("[gateway] spatial_db_write: el SQL esta vacio.")
        if len(statements) > MAX_WRITE_STATEMENTS:
            return _error(f"[gateway] spatial_db_write: maximo {MAX_WRITE_STATEMENTS} sentencias por llamada.")
        for stmt in statements:                      # nada se ejecuta si alguna es rechazada
            validate_write(stmt, "sqlite", confirm_destructive=confirm)
    except SQLConfirmationRequired as exc:
        return _error(
            f"[gateway] spatial_db_write NO se ejecuto: {exc.operation} borra o sobrescribe datos. Pide confirmacion "
            "explicita al usuario (que se borrara y de que tabla) y, solo si la da, repite con confirm_destructive=true."
        )
    except SQLGuardError as exc:
        return _error(f"[gateway] spatial_db_write rechazada: {exc.reason}")
    respaldo: dict[str, Any] | None = None
    if is_global:                                    # escritura global confirmada: respaldo previo + auditoria
        respaldo = await global_guard.backup(db_path)
        global_guard.audit("spatial_db_write", db=str(args["db"]), path=db_path, sql=str(args.get("sql") or ""), respaldo=respaldo)
    affected: list[int | None] = []
    for number, stmt in enumerate(statements, 1):
        try:
            res = await spatial.query(db_path, stmt, is_select=False, confirm_destructive=confirm)
        except Exception as exc:  # noqa: BLE001
            return _error(
                f"[gateway] spatial_db_write fallo en la sentencia {number} de {len(statements)}: {exc}. "
                f"Ya aplicadas: {number - 1}."
            )
        affected.append(res.get("affected"))
    payload = {"db": args["db"], "sentencias": len(statements), "filas_afectadas": affected}
    if respaldo is not None:
        payload["respaldo"] = respaldo
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]}


async def _handle_spatial_db_query(args: dict[str, Any]) -> dict[str, Any]:
    try:
        db_path = spatial.resolve_db_path(args["db"])
    except ValueError as exc:
        return _error(f"[gateway] {exc}")
    try:
        # El SQL se pasa tal cual: sql_guard (dentro de spatial.query) normaliza comentarios y valida UNA sentencia
        # de lectura; reemplazar saltos de linea aqui convertiria un `-- comentario` en un comentario que se
        # come el resto de la consulta.
        res = await spatial.query(
            db_path,
            args["sql"],
            tuple(args.get("params") or []),
            is_select=True,
            limit=args.get("limit", 20),
            attach=args.get("attach") or None,
        )
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] spatial_db_query fallo: {exc}")
    payload = _rows_to_serializable(res)
    payload["db"] = args["db"]
    payload["spatialite_disponible"] = spatial.spatialite_enabled()
    if not spatial.spatialite_enabled() and (
        "ST_" in args["sql"].upper()
    ):
        payload["aviso"] = "mod_spatialite no encontrado; ejecuta 'atlasgeo install spatialite' o define MOD_SPATIALITE."
    return {
        "isError": False,
        "content": [
            {"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}
        ],
    }


async def _handle_spatial_db_create_index(args: dict[str, Any]) -> dict[str, Any]:
    try:
        db_path = spatial.resolve_db_path(args["db"])
    except ValueError as exc:
        return _error(f"[gateway] {exc}")
    respaldo = None
    if spatial.is_global_db(db_path):
        if not args.get("confirm_global_write"):
            return _error(global_guard.refusal("spatial_db_create_index", str(args["db"]), "indexaras"))
        respaldo = await global_guard.backup(db_path)
        global_guard.audit("spatial_db_create_index", db=str(args["db"]), path=db_path, table=args.get("table"),
                           column=args.get("column"), respaldo=respaldo)
    try:
        if args.get("spatial"):
            payload = await spatial.create_spatial_index(db_path, args["table"], args["column"])
        else:
            payload = await spatial.create_index(db_path, args["table"], args["column"])
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] spatial_db_create_index fallo: {exc}")
    payload["db"] = args["db"]
    if respaldo is not None:
        payload["respaldo"] = respaldo
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_spatial_db_extent(args: dict[str, Any]) -> dict[str, Any]:
    try:
        db_path = spatial.resolve_db_path(args["db"])
    except ValueError as exc:
        return _error(f"[gateway] {exc}")
    try:
        payload = await spatial.layer_extent(db_path, args["table"], args.get("geom_column", "geom"))
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] spatial_db_extent fallo: {exc}")
    payload["db"] = args["db"]
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _focus_workspace_info() -> dict[str, Any] | None:
    """{name, path, epsg} del workspace en foco (None si la sesion no eligio uno)."""
    return await asyncio.to_thread(workspace.workspace_info, workspace.focus_workspace())


async def _handle_db_create(args: dict[str, Any]) -> dict[str, Any]:
    """Crea (o reutiliza) una base GeoPackage/SpatiaLite/Geodatabase en outputs/ del workspace y la registra."""
    from atlasgeo_ai.tools import db_store

    target = str(args.get("target_workspace") or "").strip()
    info = await asyncio.to_thread(workspace.workspace_info, target) if target else await _focus_workspace_info()
    if info is None:
        return _error(f"[gateway] db_create: no existe el workspace '{target}'." if target else
                      "[gateway] db_create crea la base en un workspace: elige uno (workspace_select).")
    try:
        res = await asyncio.to_thread(db_store.create, str(args.get("format") or ""), str(args.get("name") or ""), info)
    except (db_store.StoreError, OSError, ValueError) as exc:
        return _error(f"[gateway] db_create: {exc}")
    return _json(res)


async def _handle_db_save_layers(args: dict[str, Any]) -> dict[str, Any]:
    """Guarda capas como tablas de una base del workspace (nunca en una base global)."""
    from atlasgeo_ai.tools import db_store

    info = await _focus_workspace_info()
    if info is None:
        return _error("[gateway] db_save_layers escribe en una base del workspace: elige uno (workspace_select).")
    try:
        res = await asyncio.to_thread(db_store.save_layers, str(args.get("db") or ""), list(args.get("layers") or []),
                                      info, confirm_destructive=bool(args.get("confirm_destructive")))
    except (db_store.StoreError, OSError, ValueError) as exc:
        return _error(f"[gateway] db_save_layers: {exc}")
    return _json(res)


async def _handle_db_extract_layer(args: dict[str, Any]) -> dict[str, Any]:
    """Subconjunto de una base registrada (local o remota) -> GeoPackage en outputs/ del workspace en foco."""
    from atlasgeo_ai.tools import layer_extract

    info = await _focus_workspace_info()
    if info is None:
        return _error("[gateway] db_extract_layer guarda la capa en un workspace: elige uno (workspace_select).")
    source = args.get("source") or ""
    name = args.get("conn") if source == "postgis" else args.get("db")
    output = ""
    if args.get("output_name"):
        output = Path(info["path"]) / layer_extract.OUTPUT_DIR / f"{layer_extract.safe_name(args['output_name'])}.gpkg"
    try:
        res = await layer_extract.extract(source, str(name or ""), str(args.get("table") or ""), info,
                                          schema=str(args.get("schema") or "public"), where=str(args.get("where") or ""),
                                          intersects=str(args.get("intersects") or ""), output=output,
                                          replace=bool(args.get("replace")))
    except (layer_extract.ExtractError, ValueError, KeyError, RuntimeError) as exc:
        return _error(f"[gateway] db_extract_layer: {exc}")
    return _json(res)


async def _handle_geometry_preflight(args: dict[str, Any]) -> dict[str, Any]:
    """Verificacion previa de solo lectura: geometrias invalidas del subconjunto + indice espacial."""
    from atlasgeo_ai.gateway import geom_preflight

    try:
        report = await geom_preflight.run(args)
    except (KeyError, ValueError, FileNotFoundError) as exc:
        return _error(f"[gateway] geometry_preflight: {exc}")
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] geometry_preflight fallo: {type(exc).__name__}: {exc}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(report, indent=2, ensure_ascii=False, default=str)}]}


async def _handle_postgis_list(args: dict[str, Any]) -> dict[str, Any]:
    conns = postgis.registered_conns()
    if not conns:
        return {
            "isError": False,
            "content": [{
                "type": "text",
                "text": (
                    "No hay conexiones PostGIS registradas. Configúralas con "
                    "'atlasgeo add-postgis <nombre> --host ... --user ... --password ... --db ...' "
                    "o en la Web UI ('atlasgeo ui')."
                ),
            }],
        }
    return {
        "isError": False,
        "content": [{"type": "text", "text": postgis.conns_to_json(conns)}],
    }


async def _handle_postgis_schema(args: dict[str, Any]) -> dict[str, Any]:
    conn = args["conn"]
    schema = args.get("schema", "public")
    try:
        table = args.get("table")
        if table:
            payload = {
                "conn": conn,
                "schema": schema,
                "tabla": table,
                "esquema": await postgis.table_schema(conn, table, schema),
            }
        else:
            payload = {
                "conn": conn,
                "schema": schema,
                "tablas": await postgis.list_tables(conn, schema),
                "capas_vectoriales": await postgis.list_layers(conn, schema),
            }
    except (KeyError, ValueError) as exc:
        return _error(f"[gateway] {exc}")
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] postgis_conn_schema fallo: {exc}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_postgis_query(args: dict[str, Any]) -> dict[str, Any]:
    conn = args["conn"]
    try:
        res = await postgis.query(
            conn,
            args["sql"],            # sql_guard (en postgis.query) normaliza comentarios y valida UNA sentencia
            tuple(args.get("params") or []),
            limit=args.get("limit", 20),
        )
    except (KeyError, ValueError) as exc:
        return _error(f"[gateway] {exc}")
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] postgis_conn_query fallo: {exc}")
    payload = _rows_to_serializable(res)
    payload["conn"] = conn
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


MAX_COLUMNS_SHOWN = 12


def compact_migration_report(report: dict[str, Any], *, detail: bool = False) -> dict[str, Any]:
    """Informe de db_migrate apto para el contexto del LLM. Una tabla de 79 columnas ocupaba miles de tokens listando
    cada columna como objeto: ahora son "nombre:tipo" en una cadena (hasta 12), y en la ejecucion REAL (el plan ya se
    mostro) solo el numero de columnas. `detail=True` devuelve el informe completo."""
    if detail:
        return report
    real = report.get("dry_run") is False
    for table in report.get("tablas", []):
        cols = table.get("columnas")
        if not isinstance(cols, list):
            continue
        table["n_columnas"] = len(cols)
        if real:
            table.pop("columnas", None)
            continue
        shown = [
            f"{c['origen']}:{c['tipo']}" if c.get("origen") == c.get("destino") else f"{c['origen']}→{c['destino']}:{c['tipo']}"
            for c in cols[:MAX_COLUMNS_SHOWN]
        ]
        extra = len(cols) - len(shown)
        table["columnas"] = ", ".join(shown) + (f" (+{extra} mas)" if extra > 0 else "")
    return report


async def _handle_db_migrate(args: dict[str, Any]) -> dict[str, Any]:
    """Migra una BD espacial registrada a una conexion PostGIS (p. ej. Supabase). Python puro, por lotes."""
    from atlasgeo_ai.gateway import migrate

    try:
        report = await migrate.migrate(
            args["source"], args["target"],
            tables=args.get("tables") or None,
            where=args.get("where") or None,
            columns=args.get("columns") or None,
            schema=args.get("schema") or None,
            source_schema=args.get("source_schema") or "public",
            if_exists=args.get("if_exists") or "fail",
            dry_run=args.get("dry_run", True) is not False,
            confirm_replace=bool(args.get("confirm_replace")),
            confirm_global_write=bool(args.get("confirm_global_write")),
            enable_rls=args.get("enable_rls", True) is not False,
            limit_rows=args.get("limit_rows"),
            install_postgis=bool(args.get("install_postgis")),
        )
    except migrate.MigrationError as exc:
        return _error(f"[gateway] db_migrate: {exc}")
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] db_migrate fallo: {type(exc).__name__}: {exc}")
    report = compact_migration_report(report, detail=bool(args.get("detalle_columnas")))
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(report, ensure_ascii=False, default=str)}]}


async def _handle_enable_extension(args: dict[str, Any]) -> dict[str, Any]:
    """Estado / plan / instalacion de una extension espacial de la lista cerrada (pg_extensions.ALLOWED)."""
    from atlasgeo_ai.gateway import migrate, pg_extensions

    conn = str(args.get("conn") or "").strip()
    if not conn:
        return _error("[gateway] enable_extension: falta 'conn' (nombre de una conexion PostGIS: postgis_conn_list).")
    ext = args.get("extension")
    ui = ("El usuario tambien puede instalarla con un clic en la WebUI (Bases de datos > Extensiones) o con "
          f"`atlasgeo postgis extensions {conn}`.")
    try:
        if not ext:
            st = await pg_extensions.extension_status(conn)
            out: Any = {
                "conn": conn, "postgis": st["postgis"],
                "extensiones": [{"name": e["name"], "instalada": e["installed"], "version": e["version"],
                                 "disponible_en_servidor": e["available"], "para_que": e["desc"]}
                                for e in st["extensions"]],
                "nota": "Solo lectura. Para instalar: enable_extension(conn, extension) muestra el plan; con la "
                        "confirmacion del usuario repite con confirm_install=true. " + ui,
            }
        else:
            name = pg_extensions.check_name(ext)
            st = await pg_extensions.extension_status(conn)
            item = next(e for e in st["extensions"] if e["name"] == name)
            if item["installed"]:
                out = {"conn": conn, "extension": name, "estado": "ya instalada", "version": item["version"]}
            elif not bool(args.get("confirm_install")):
                out = {
                    "conn": conn, "extension": name, "estado": "plan (NO se instalo nada)",
                    "disponible_en_servidor": item["available"], "sql": item["sql"], "para_que": item["desc"],
                    "siguiente_paso": "Muestra este plan al usuario y, solo con su confirmacion explicita, repite con "
                                      "confirm_install=true. " + ui,
                }
            else:
                out = await pg_extensions.install_extension(conn, name)
    except migrate.MigrationError as exc:
        return _error(f"[gateway] enable_extension: {exc}")
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] enable_extension fallo: {type(exc).__name__}: {exc}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, default=str)}]}
