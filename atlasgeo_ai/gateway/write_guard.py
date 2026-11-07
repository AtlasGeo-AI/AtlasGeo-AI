# ==============================================================================
# SCRIPT_ID: gateway_write_guard
# DESCRIPTION: Compuerta de escrituras DESTRUCTIVAS para las rutas que no pasan por una tool propia de SQL:
#   los algoritmos de QGIS que ejecutan SQL (native:postgisexecutesql y similares), los archivos de salida
#   que run_processing sobrescribiria y export_layers_to_gpkg con overwrite. Borrar o sobrescribir (DROP, DELETE,
#   TRUNCATE, REPLACE, ALTER ... DROP, UPDATE sin WHERE, archivo existente) se rechaza hasta que el LLM
#   pregunte al usuario y repita con la confirmacion explicita. Mismo criterio que sql_guard.validate_write.
#   ArcGIS ya exige confirm=true en run_arcpy_tool / delete_dataset / delete_file.
# INPUTS: {"tool": "str", "arguments": "dict"}
# OUTPUTS: {"check": "(mensaje | None, argumentos sin la clave de confirmacion)"}
# DEPENDENCIES: [executor.sql_guard]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from pathlib import Path
from typing import Any

from atlasgeo_ai.executor.sql_guard import (
    SQLConfirmationRequired,
    SQLGuardError,
    split_statements,
    validate_read,
    validate_write,
)

CONFIRM_KEYS = ("CONFIRM_DESTRUCTIVE", "confirm_destructive")

# Tools que borran o sobrescriben y como piden confirmacion (lo muestra la WebUI junto a cada tool).
PROTECTED_TOOLS = {
    "run_processing": "SQL destructivo y salidas que ya existen: piden CONFIRM_DESTRUCTIVE",
    "export_layers_to_gpkg": "overwrite=true sobre un .gpkg existente pide confirm_destructive",
    "spatial_db_write": "DROP/DELETE/TRUNCATE/REPLACE/UPDATE sin WHERE piden confirm_destructive; en una BD GLOBAL, confirm_global_write (respaldo automatico)",
    "execute_write_query": "BD global PostGIS: TODA escritura pide confirm_global_write; DROP/DELETE/TRUNCATE/UPDATE sin WHERE ademas confirm_destructive",
    "spatial_db_create_index": "en una BD GLOBAL pide confirm_global_write (respaldo automatico)",
    "validate_and_fix_geometries": "reparar actualiza el dato original: pide confirm_destructive",
    "reproject_geometry_column": "reescribe la columna in situ: pide confirm_destructive",
    "create_standard_index": "BD global PostGIS: pide confirm_global_write", "create_spatial_index": "BD global PostGIS: pide confirm_global_write",
    "supabase_apply_migration": "BD global Supabase: pide confirm_global_write", "supabase_execute_sql": "si escribe, pide confirm_global_write",
    "db_migrate": "dry_run primero; replace pide confirm_replace",
    "enable_extension": "sin confirm_install solo muestra el plan; instalar pide confirmacion del usuario",
    "delete_dataset": "pide confirm=true", "delete_file": "pide confirm=true", "run_arcpy_tool": "operaciones destructivas piden confirm=true",
    "gee_delete_asset": "irreversible: confirmar con el usuario antes",
}
# Bases GLOBALES remotas (PostGIS/Supabase): nunca viven en un workspace, asi que CUALQUIER escritura del LLM exige
# confirm_global_write (ademas de la confirmacion destructiva propia de cada tool). Se aplica aqui, en el router, para
# cubrir tambien tools de backends externos.
GLOBAL_WRITE_FLAG = "confirm_global_write"
GLOBAL_WRITE_TOOLS = frozenset({
    "execute_write_query", "create_standard_index", "create_spatial_index",
    "validate_and_fix_geometries", "reproject_geometry_column",
    "supabase_apply_migration", "supabase_deploy_edge_function", "supabase_create_branch", "supabase_delete_branch",
    "supabase_merge_branch", "supabase_reset_branch", "supabase_rebase_branch", "supabase_update_storage_config",
    "supabase_execute_sql",
})
GLOBAL_FLAG_SCHEMA = {
    "type": "boolean", "default": False,
    "description": ("Necesario para ESCRIBIR en una BD GLOBAL (PostGIS/Supabase: no viven en un workspace). SOLO si el "
                    "usuario pidio modificar esa base y lo confirmo tras decirle cual y que cambiaras."),
}
_READ_FIRST = {"SELECT", "VALUES", "TABLE", "SHOW", "EXPLAIN"}
_TEMP_PREFIXES = ("TEMPORARY_OUTPUT", "memory:", "ogr:", "postgres", "dbname=", "SKIP_OUTPUT")


def is_sql_algorithm(algorithm: str) -> bool:
    """Algoritmos NATIVOS de QGIS que ejecutan SQL contra una base (PostGIS o SpatiaLite)."""
    alg = (algorithm or "").strip().lower()
    return alg.startswith("native:") and ("executesql" in alg or "executeandloadsql" in alg)


def _dialect(algorithm: str) -> str:
    return "sqlite" if "spatialite" in (algorithm or "").lower() else "postgres"


def _pop_confirm(mapping: dict[str, Any]) -> bool:
    ok = False
    for key in CONFIRM_KEYS:
        if key in mapping:
            ok = ok or bool(mapping.pop(key))
    return ok


def _check_sql(algorithm: str, sql: str, confirm: bool) -> str | None:
    dialect = _dialect(algorithm)
    try:
        statements = split_statements(sql, dialect)
        for stmt in statements:
            first = stmt.split(None, 1)[0].upper() if stmt.split() else ""
            if first in _READ_FIRST:
                validate_read(stmt, dialect)
            elif first == "WITH":
                try:
                    validate_write(stmt, dialect, confirm_destructive=confirm)
                except SQLConfirmationRequired:
                    raise
                except SQLGuardError:
                    validate_read(stmt, dialect)          # WITH que solo lee
            else:
                validate_write(stmt, dialect, confirm_destructive=confirm)
    except SQLConfirmationRequired as exc:
        return (
            f"[WRITE-GUARD] '{algorithm}' NO se ejecuto: {exc.operation} borra o sobrescribe datos. Pide confirmacion "
            "explicita al usuario (di que se borrara y en que tabla) y, solo si la da, repite la llamada con "
            "parameter.CONFIRM_DESTRUCTIVE=true. Alternativa sin borrar: crea una tabla nueva o actualiza con WHERE."
        )
    except SQLGuardError as exc:
        return f"[WRITE-GUARD] '{algorithm}' NO se ejecuto: {exc.reason}"
    return None


def _existing_outputs(params: dict[str, Any]) -> list[str]:
    found: list[str] = []
    for key, value in params.items():
        if not str(key).upper().startswith("OUTPUT") or not isinstance(value, str) or not value.strip():
            continue
        text = value.strip()
        if text.startswith(_TEMP_PREFIXES) or text.upper().startswith(_TEMP_PREFIXES):
            continue
        path = text.split("|", 1)[0]
        try:
            if Path(path).is_file():
                found.append(path)
        except OSError:
            continue
    return found


def _is_read_sql(args: dict[str, Any]) -> bool:
    """supabase_execute_sql sirve para leer y para escribir: solo lo que valida como lectura queda libre."""
    try:
        for stmt in split_statements(str(args.get("query") or args.get("sql") or ""), "postgres"):
            validate_read(stmt, "postgres")
        return True
    except SQLGuardError:
        return False


def _check_global(tool: str, args: dict[str, Any]) -> str | None:
    confirm = bool(args.pop(GLOBAL_WRITE_FLAG, False))
    if tool == "supabase_execute_sql" and _is_read_sql(args):
        return None
    if tool == "validate_and_fix_geometries" and not args.get("confirm_destructive"):
        return None                                   # sin confirm_destructive solo cuenta invalidas: no escribe
    if not confirm:
        return (
            f"[WRITE-GUARD] '{tool}' NO se ejecuto: modifica una BD GLOBAL (PostGIS/Supabase, fuera de cualquier workspace) "
            "y no se toca salvo que el usuario lo pida. Si lo pidio, dile que base y que cambiaras y, solo con su "
            "confirmacion explicita, repite con confirm_global_write=true. Para analizar sin modificarla, usa solo consultas "
            "de lectura o trae un subconjunto al workspace."
        )
    from atlasgeo_ai.gateway import global_guard

    global_guard.audit("global_remote_write", tool=tool, sql=args.get("query") or args.get("sql"),
                       args={k: v for k, v in args.items() if k not in ("query", "sql")})
    return None


def with_global_flag(tool: Any) -> Any:
    """Copia de la tool con ``confirm_global_write`` en su esquema, para que el LLM sepa que existe."""
    if getattr(tool, "name", None) not in GLOBAL_WRITE_TOOLS:
        return tool
    try:
        schema = dict(tool.inputSchema or {"type": "object"})
        props = dict(schema.get("properties") or {})
        props.setdefault(GLOBAL_WRITE_FLAG, GLOBAL_FLAG_SCHEMA)
        return tool.model_copy(update={"inputSchema": {**schema, "properties": props}})
    except Exception:  # noqa: BLE001 - nunca romper el registro por un aviso
        return tool


def check(tool: str, arguments: dict[str, Any] | None) -> tuple[str | None, dict[str, Any]]:
    """(mensaje de rechazo | None, argumentos limpios). La clave de confirmacion nunca llega al backend."""
    args = dict(arguments or {})
    if tool in GLOBAL_WRITE_TOOLS:
        return _check_global(tool, args), args
    if tool == "run_processing":
        params = dict(args.get("parameter") or {})
        confirm = _pop_confirm(params)
        args["parameter"] = params
        algorithm = str(args.get("algorithm") or "")
        if is_sql_algorithm(algorithm):
            return _check_sql(algorithm, str(params.get("SQL") or ""), confirm), args
        existing = [] if confirm else _existing_outputs(params)
        if existing:
            return (
                f"[WRITE-GUARD] '{algorithm}' NO se ejecuto: la salida {existing[0]!r} ya existe y se sobrescribiria "
                "(el archivo anterior se pierde). Elige otro nombre, o pregunta al usuario y, solo si confirma, repite "
                "con parameter.CONFIRM_DESTRUCTIVE=true."
            ), args
        return None, args
    if tool == "export_layers_to_gpkg":
        confirm = _pop_confirm(args)
        gpkg = str(args.get("gpkg_path") or "")
        if args.get("overwrite") and not confirm and gpkg and Path(gpkg).is_file():
            return (
                f"[WRITE-GUARD] export_layers_to_gpkg NO se ejecuto: overwrite=true reemplazaria {gpkg!r}, que ya existe. "
                "Pregunta al usuario y, solo si confirma, repite con confirm_destructive=true (o usa overwrite=false para "
                "anadir capas)."
            ), args
        return None, args
    return None, args

