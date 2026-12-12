# ==============================================================================
# SCRIPT_ID: views_webui_routes_connections
# DESCRIPTION: Parseo de cadenas/archivos de conexion PostGIS (/api/parse-conn) (extraido de views/webui/server.py; mismo comportamiento).
# INPUTS: {"request": "HTTP"}
# OUTPUTS: {"response": "JSON/archivo"}
# DEPENDENCIES: [fastapi]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from atlasgeo_ai.tools.config_store import PG_DEFAULT_HOST, PG_DEFAULT_PORT
from atlasgeo_ai.views.webui.routes.common import _abs, clean_path, consume_picked, stash_secret, within_workspace

router = APIRouter()


MAX_CONN_FILE_BYTES = 64 * 1024


@router.post("/api/parse-conn")
async def api_parse_conn(payload: dict[str, Any]) -> JSONResponse:
    """Lee un archivo de conexión (.pgpass o .ini/.conf/cfg) y devuelve host/port/dbname/user para
    rellenar el formulario PostGIS. Solo lectura local, nunca escribe credenciales.

    Seguridad: la ruta debe venir de un selector nativo (/api/pick-files, un solo uso) o vivir en un
    workspace; tope de 64 KB. La contraseña NO viaja al navegador: se guarda del lado servidor y se
    devuelve `conn_ref` (un solo uso) que /api/action resuelve al registrar la conexion."""
    raw = clean_path(payload.get("path"))
    path = _abs(raw)
    if not path.is_file():
        return JSONResponse({"error": "archivo no encontrado"}, status_code=404)
    if not (within_workspace(path) or consume_picked(path)):
        return JSONResponse({"error": "elige el archivo con el selector de archivos de AtlasGeo "
                                      "(o colócalo dentro de un workspace)"}, status_code=403)
    try:
        if path.stat().st_size > MAX_CONN_FILE_BYTES:
            return JSONResponse({"error": "archivo demasiado grande para ser de conexión (máx. 64 KB)"},
                                status_code=413)
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return JSONResponse({"error": f"{exc}"}, status_code=500)
    lower = path.name.lower()
    if lower.endswith(".pgpass") or "pgpass" in path.stem.lower():
        fields, kind = _parse_pgpass(text), "pgpass"
    elif lower.endswith((".ini", ".conf", ".cfg", ".txt", ".cnf")):
        fields, kind = _parse_ini_conn(text), "ini"
    else:
        return JSONResponse({"error": "tipo de archivo no soportado para una conexión"},
                            status_code=400)
    if not fields:
        return JSONResponse({"error": "no se encontraron datos de conexión en el archivo"},
                            status_code=400)
    password = fields.pop("password", "") or ""
    out: dict[str, Any] = {**fields, "password": "", "password_set": bool(password)}
    if password:
        out["conn_ref"] = stash_secret(password)
    return JSONResponse({"kind": kind, "fields": out, "path": path.name})


def _or_def(value: str, default: str) -> str:
    return default if value in ("", "*") else value


def _parse_pgpass(text: str) -> dict[str, str]:
    """Formato pgpass/pgpass.conf: host:puerto:bd:usuario:contraseña por línea."""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(":")
        if len(parts) < 5:
            continue
        host, port, dbname, user, password = parts[0], parts[1], parts[2], parts[3], ":".join(parts[4:])
        return {
            "host": _or_def(host.replace("\\:", ":").strip(), PG_DEFAULT_HOST),
            "port": _or_def(port.strip(), str(PG_DEFAULT_PORT)),
            "dbname": _or_def(dbname.strip(), "postgres"),
            "user": _or_def(user.strip(), "postgres"),
            "password": password.strip(),
        }
    return {}


def _parse_ini_conn(text: str) -> dict[str, str]:
    """INI con secciones o clave=valor sueltos (host/server, port, dbname/db, user)."""
    import configparser

    cp = configparser.ConfigParser()
    try:
        cp.read_string(text)
    except configparser.Error:
        return _parse_kv_conn(text)
    for section in cp.sections():
        d = {k.lower(): v.strip().strip('"').strip("'") for k, v in cp.items(section)}
        if not any(k in d for k in ("host", "server", "dbname", "database", "db", "user", "username")):
            continue
        return {
            "host": _or_def(d.get("host", d.get("server", "")), PG_DEFAULT_HOST),
            "port": _or_def(d.get("port", ""), str(PG_DEFAULT_PORT)),
            "dbname": _or_def(d.get("dbname", d.get("database", d.get("db", ""))), "postgres"),
            "user": _or_def(d.get("user", d.get("username", "")), "postgres"),
            "password": d.get("password", d.get("pass", "")),
        }
    return _parse_kv_conn(text)


def _parse_kv_conn(text: str) -> dict[str, str]:
    d: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "[")) or "=" not in line:
            continue
        k, v = line.split("=", 1)
        d[k.strip().lower()] = v.strip().strip('"').strip("'")
    if not any(k in d for k in ("host", "server", "dbname", "database", "db", "user", "username")):
        return {}
    return {
        "host": _or_def(d.get("host", d.get("server", "")), PG_DEFAULT_HOST),
        "port": _or_def(d.get("port", ""), str(PG_DEFAULT_PORT)),
        "dbname": _or_def(d.get("dbname", d.get("database", d.get("db", ""))), "postgres"),
        "user": _or_def(d.get("user", d.get("username", "")), "postgres"),
        "password": d.get("password", d.get("pass", "")),
    }


# ---------------------------------------------------------------------------
# Búsqueda y apertura de archivos
# ---------------------------------------------------------------------------
