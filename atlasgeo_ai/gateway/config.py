"""Registro central de servidores MCP gestionados por el gateway. Resuelve rutas desde .env (o fallbacks
relativos al repo) y expone una especificacion por servidor (comando, argumentos, cwd, env)."""

from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from atlasgeo_ai.core.config_store import PG_DEFAULT_HOST, PG_DEFAULT_PORT
from atlasgeo_ai.paths import (
    load_env,
    logs_dir,
    repo_root,
)

load_env()

BASE_DIR = repo_root()
_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Especificación de un servidor MCP backend
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ServerSpec:
    name: str
    command: str
    args: tuple[str, ...]
    cwd: Path
    env: dict[str, str] = field(default_factory=dict)
    description: str = ""
    # Habilita el servidor solo si el binario de entrada existe.
    entry_check: Path | None = None
    # Se omite del registro si es True (p. ej. falta credencial necesaria).
    requires_token: bool = False
    # Tope (s) de UNA llamada a tool de este backend (None = el global de
    # gateway.settings / ATLASGEO_<NAME>_CALL_TIMEOUT_S) y de su arranque/initialize.
    call_timeout: float | None = None
    init_timeout: float | None = None

    @property
    def ready(self) -> bool:
        if self.requires_token:
            return False
        if self.entry_check is None:
            return True
        return self.entry_check.exists()


# ---------------------------------------------------------------------------
# Rutas base compartidas (fuente inmutable en el paquete, datos en ~/.atlasgeo)
# ---------------------------------------------------------------------------

LOGS_PATH = str(logs_dir())


def _base_env() -> dict[str, str]:
    return {
        "LOGS_PATH": LOGS_PATH,
        "PYTHONPATH": str(BASE_DIR),
    }


def _python() -> str:
    return sys.executable or "python"


def _server_dir(*parts: str) -> Path:
    return BASE_DIR.joinpath("atlasgeo_ai", "builtin_mcps", *parts)


def _postgis_binding() -> tuple[str, dict[str, str]] | None:
    """Conexion a la que se ata el MCP de PostGIS: (nombre, variables POSTGRES_* para el proceso hijo) o None.

    Prioridad: 1) POSTGRES_DB/HOST del .env (se respeta tal cual); 2) la conexion elegida con ATLASGEO_POSTGIS_CONN o
    `postgis_default` del perfil; 3) la primera conexion registrada en la WebUI/CLI que NO sea de Supabase; 4) la primera.
    Asi las 14 tools de PostGIS aparecen sin editar .env. La contrasena viaja solo en el entorno del proceso hijo."""
    if os.getenv("POSTGRES_DB") or os.getenv("POSTGRES_HOST"):
        return ".env", {}
    try:
        from atlasgeo_ai.core.config_store import AtlasConfig, resolve_postgis_password
        from atlasgeo_ai.databases.postgis import is_supabase_host  # diferido: asyncpg solo si hay conexiones

        cfg = AtlasConfig()
        conns = dict(cfg.list_postgis_conns() or {})
        wanted = [os.getenv("ATLASGEO_POSTGIS_CONN", "").strip(), str(cfg.load().get("postgis_default") or "").strip()]
    except Exception:  # noqa: BLE001 - config ilegible: el MCP simplemente no se registra
        return None
    if not conns:
        return None
    names = sorted(conns)
    local = [n for n in names if not is_supabase_host(conns[n].get("host", ""))]
    name = next((w for w in wanted if w in conns), (local or names)[0])
    entry = conns[name]
    env = {
        "POSTGRES_HOST": str(entry.get("host") or PG_DEFAULT_HOST), "POSTGRES_PORT": str(entry.get("port") or PG_DEFAULT_PORT),
        "POSTGRES_USER": str(entry.get("user") or "postgres"), "POSTGRES_DB": str(entry.get("dbname") or ""),
        "POSTGRES_PASSWORD": resolve_postgis_password(entry),
    }
    return name, env


def _supabase_mcp_settings() -> dict | None:
    """Config del puente Supabase (token + project_ref) o None si el usuario no la hizo (opt-in)."""
    try:
        from atlasgeo_ai.core.config_store import AtlasConfig

        sb = AtlasConfig().get_supabase_mcp()
    except Exception:  # noqa: BLE001 - config ilegible: el backend simplemente no se registra
        return None
    token = sb.get("token") or os.getenv("SUPABASE_ACCESS_TOKEN", "").strip()
    ref = sb.get("project_ref") or os.getenv("SUPABASE_PROJECT_REF", "").strip()
    if not (token and ref):
        return None
    return {"token": token, "project_ref": ref, "allow_write": bool(sb.get("allow_write")),
            "features": sb.get("features") or []}


def _arcgis_configured() -> bool:
    """¿Hay un intérprete arcpy explícito en .env?

    El MCP de ArcGIS Pro (arcgis_mcp) falla con SystemExit(1) al arrancar si
    ARCPY_PYTHON_PATH no apunta a un python.exe real con arcpy instalado (solo
    existe dentro de una instalación de ArcGIS Pro). Sin esa variable definida
    no lo registramos, para no arrancar un proceso condenado a morir en
    máquinas sin ArcGIS Pro.
    """
    return bool(os.getenv("ARCPY_PYTHON_PATH"))


def _metashape_configured() -> bool:
    """¿Hay un Metashape utilizable? METASHAPE_EXE, la instalacion en Program Files\\Agisoft o un Python con la
    rueda Metashape (METASHAPE_PYTHON_PATH). Sin ninguno no se registra el MCP (no podria hacer nada util)."""
    from atlasgeo_ai.builtin_mcps.metashape.core import install

    return install.configured()


def _rustgis_cli() -> str:
    """Ruta de rustgis-cli (RUSTGIS_CLI_PATH del instalador, o el PATH). Vacio si no hay."""
    import shutil

    exe = os.getenv("RUSTGIS_CLI_PATH", "").strip()
    if exe and Path(exe).is_file():
        return exe
    return shutil.which("rustgis-cli") or ""


def _envi_configured() -> bool:
    """¿Hay un ENVI utilizable? ENVI_IDL_EXE / ENVI_HOME del .env o autodeteccion en Program Files."""
    import glob

    exe = os.getenv("ENVI_IDL_EXE", "").strip()
    if exe and Path(exe).is_file():
        return True
    # El servidor ejecuta idlrt.exe (el mismo que abre ENVI); los demas ejecutables sirven para detectar la instalacion.
    roots = [os.getenv("ENVI_HOME", "").strip()] if os.getenv("ENVI_HOME") else []
    for pf in {os.getenv("ProgramFiles", r"C:\Program Files"), os.getenv("ProgramFiles(x86)", "")}:
        if pf:
            roots.append(str(Path(pf) / "*" / "ENVI*"))
    patterns = [str(Path(r) / "IDL*" / "bin" / "bin.x86_64" / name) for r in roots for name in ("idlrt.exe", "idl.exe", "envi_idl.exe")]
    return any(glob.glob(pat) for pat in patterns)


# ---------------------------------------------------------------------------
# Registro maestro de servidores MCP
# ---------------------------------------------------------------------------


def _builtin_spec(
    name: str, entry: tuple[str, ...], description: str, *, folder: str | None = None,
    args: tuple[str, ...] | None = None, extra_env: dict[str, str] | None = None, **kw: Any,
) -> ServerSpec:
    """Servidor incluido en AtlasGeo: corre con el Python de AtlasGeo, en su carpeta y con PYTHONPATH = repo + carpeta.
    `entry` es la ruta del archivo de entrada dentro de la carpeta; `args` lo reemplaza si se lanza como modulo."""
    server_dir = _server_dir(folder or name)
    entry_path = server_dir.joinpath(*entry)
    return ServerSpec(
        name=name, command=_python(), args=args or (str(entry_path),), cwd=server_dir,
        env={**_base_env(), **(extra_env or {}), "PYTHONPATH": str(BASE_DIR) + os.pathsep + str(server_dir)},
        description=description, entry_check=entry_path, **kw,
    )


def get_server_registry() -> list[ServerSpec]:
    """Tabla de servidores MCP del gateway (según rutas resueltas); un servidor nuevo se agrega aquí."""
    server = ("server.py",)
    servers = [
        _builtin_spec("qgis", ("mcp_qgis", "server.py"), "QGIS Desktop integration (PyQGIS + Processing)"),
        _builtin_spec("lidar", server,
                      "LiDAR: nubes de puntos LAS/LAZ (laspy) — degrada con mensaje claro si falta laspy/rasterio"),
        _builtin_spec("remote_sensing", server,
                      "Sensores remotos: STAC/Sentinel-2 (pystac-client + rasterio) — degrada si faltan"),
        _builtin_spec("odm", server, "Fotogrametría: cliente NodeODM/WebODM (stdlib, sin deps nuevas)"),
        _builtin_spec("gee", server, "Google Earth Engine: composites, indices y series calculados en la nube "
                                     "(earthengine-api; pide login con Google)"),
        _builtin_spec("colab", server, "Google Colab: Python en la maquina gratuita del usuario (analisis, "
                                       "estadistica, modelos, Earth Engine)"),
    ]
    # MCP de PostGIS: se ata a UNA base (la del .env o una conexion registrada); sus tools no llevan `conn`.
    postgis_bind = _postgis_binding()
    if postgis_bind is not None:
        bind_name, bind_env = postgis_bind
        servers.append(_builtin_spec(
            "postgis", server, f"PostGIS async (PostgreSQL + extension espacial) sobre la conexion '{bind_name}'",
            extra_env=bind_env))

    # MCP de ArcGIS Pro: solo si hay un Python de ArcGIS Pro con arcpy (ARCPY_PYTHON_PATH). Se lanza como modulo
    # (`-m arcgis_mcp.server`) porque usa imports relativos dentro del paquete `arcgis_mcp/`.
    if _arcgis_configured():
        servers.append(_builtin_spec(
            "arcgispro", ("arcgis_mcp", "server.py"), "ArcGIS Pro (arcpy vía worker subprocess async por job, PathGuard)",
            args=("-m", "arcgis_mcp.server")))

    # MCP de Metashape (fotogrametría): solo si hay una instalacion (autodetectada o del .env).
    if _metashape_configured():
        servers.append(_builtin_spec(
            "metashape", server,
            "Agisoft Metashape: tu ventana (AtlasGeo Bridge) o headless; etapas, GCP, multiespectral y API completa"))

    # MCP de ENVI (teledeteccion, catalogo ENVITask): solo si hay una instalacion utilizable.
    if _envi_configured():
        servers.append(_builtin_spec(
            "envi", server, "ENVI: catalogo nativo de ENVITask (buscar/detalle/ejecutar) en tu ventana de ENVI "
                            "(extension AtlasGeo Bridge) o en una que abre AtlasGeo"))

    # MCP de RustGIS (opcional): solo si hay rustgis-cli. Trabaja en la ventana abierta (attach) o en un proyecto propio.
    rustgis_exe = _rustgis_cli()
    if rustgis_exe:
        servers.append(_builtin_spec(
            "rustgis", server, "RustGIS: GIS de escritorio en Rust (trabaja en la ventana abierta o en un proyecto "
                               "propio; tools rustgis_*)",
            extra_env={"RUSTGIS_CLI_PATH": rustgis_exe}, init_timeout=60.0))

    # MCP de Supabase (servidor alojado, via puente de AtlasGeo): opt-in, solo si el usuario guardo token + proyecto.
    sb = _supabase_mcp_settings()
    if sb is not None:
        servers.append(_builtin_spec(
            "supabase", server, "Supabase (MCP alojado a traves de AtlasGeo: proyecto fijado, solo lectura por "
                                "defecto, sin Node)",
            folder="supabase_remote", init_timeout=60.0,
            extra_env={"SUPABASE_ACCESS_TOKEN": sb["token"], "SUPABASE_PROJECT_REF": sb["project_ref"],
                       "SUPABASE_ALLOW_WRITE": "1" if sb["allow_write"] else "0",
                       "SUPABASE_FEATURES": ",".join(sb["features"])}))

    return [s for s in servers if s.ready and not s.requires_token]
