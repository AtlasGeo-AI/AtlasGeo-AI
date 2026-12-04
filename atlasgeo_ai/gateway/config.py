# ==============================================================================
# SCRIPT_ID: gateway_config
# DESCRIPTION: Registro central de servidores MCP gestionados por el gateway.
#   Resuelve rutas desde .env (o fallbacks relativos al repo) y expone una
#   especificacion por servidor (comando, argumentos, cwd, env).
# INPUTS: {"env": "OBSIDIAN_MCP_URL, OBSIDIAN_BEARER_TOKEN, ... (opcionales)"}
# OUTPUTS: {"list[ServerSpec]": "Servidores MCP registrados"}
# DEPENDENCIES: [python-dotenv]
# ==============================================================================

from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from atlasgeo_ai.paths import (
    generated_scripts_dir,
    logs_dir,
    obsidian_vault_dir,
    repo_root,
    user_home,
)


try:
    from dotenv import load_dotenv

    load_dotenv(repo_root() / ".env")
    # Instalado con `uv tool install`/.whl, repo_root() es site-packages: el .env del usuario vive en su perfil.
    load_dotenv(user_home() / ".env")
except ImportError:  # pragma: no cover
    pass

BASE_DIR = repo_root()
_log = logging.getLogger("atlasgeo.gateway.config")


# ---------------------------------------------------------------------------
# EspecificaciÃ³n de un servidor MCP backend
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

def _obsidian_vault_path() -> str:
    """Vault de Obsidian: prioridad atlasgeo_config.json (vault_path) -> repo."""
    return str(obsidian_vault_dir())


SKILLS_PATH = str(repo_root() / "atlasgeo_ai" / "builtin_skills")
SCRIPTS_PATH = str(generated_scripts_dir())
OBSIDIAN_VAULT_PATH = _obsidian_vault_path()
LOGS_PATH = str(logs_dir())


def _base_env() -> dict[str, str]:
    return {
        "SKILLS_PATH": SKILLS_PATH,
        "SCRIPTS_PATH": SCRIPTS_PATH,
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
        from atlasgeo_ai.tools.config_store import AtlasConfig, resolve_postgis_password

        cfg = AtlasConfig()
        conns = dict(cfg.list_postgis_conns() or {})
        wanted = [os.getenv("ATLASGEO_POSTGIS_CONN", "").strip(), str(cfg.load().get("postgis_default") or "").strip()]
    except Exception:  # noqa: BLE001 - config ilegible: el MCP simplemente no se registra
        return None
    if not conns:
        return None
    names = sorted(conns)
    local = [n for n in names if "supabase.co" not in str(conns[n].get("host", "")) and "pooler.supabase" not in str(conns[n].get("host", ""))]
    name = next((w for w in wanted if w in conns), (local or names)[0])
    entry = conns[name]
    env = {
        "POSTGRES_HOST": str(entry.get("host") or "localhost"), "POSTGRES_PORT": str(entry.get("port") or 5432),
        "POSTGRES_USER": str(entry.get("user") or "postgres"), "POSTGRES_DB": str(entry.get("dbname") or ""),
        "POSTGRES_PASSWORD": resolve_postgis_password(entry),
    }
    return name, env


def _supabase_mcp_settings() -> dict | None:
    """Config del puente Supabase (token + project_ref) o None si el usuario no la hizo (opt-in)."""
    try:
        from atlasgeo_ai.tools.config_store import AtlasConfig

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


def _arcgis_allowed_roots() -> str:
    """Raices que ve PathGuard: las de .env (ARCGIS_MCP_ALLOWED_ROOTS) MAS las carpetas de los
    workspaces registrados en AtlasGeo. Registrar un workspace es la autorizacion del usuario, asi que
    lo que hay dentro puede cargarse en ArcGIS Pro sin tocar .env. Lo que no esta registrado sigue bloqueado."""
    roots = [r for r in os.getenv("ARCGIS_MCP_ALLOWED_ROOTS", "").split(os.pathsep) if r.strip()]
    try:
        from atlasgeo_ai.tools.config_store import AtlasConfig

        for entry in AtlasConfig().list_workspaces().values():
            path = str((entry or {}).get("path", "")).strip()
            if path and Path(path).is_dir() and path not in roots:
                roots.append(path)
    except Exception:  # noqa: BLE001
        pass
    return os.pathsep.join(roots)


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


def _obsidian_creds() -> tuple[str, str]:
    """URL y token del plugin Obsidian: prioridad atlasgeo_config.json -> env.

    Obsidian es OPT-IN: sin URL explicita no hay default (antes se asumia
    http://127.0.0.1:27200/mcp). Devuelve ("", "") si no esta configurado."""
    try:
        from atlasgeo_ai.tools.config_store import AtlasConfig

        cfg = AtlasConfig().get_obsidian()
    except Exception:  # noqa: BLE001
        cfg = {}
    url = (cfg.get("url") or os.getenv("OBSIDIAN_MCP_URL", "")).strip()
    token = (cfg.get("token") or os.getenv("OBSIDIAN_BEARER_TOKEN", "")).strip()
    return url, token


# ---------------------------------------------------------------------------
# Registro maestro de servidores MCP
# ---------------------------------------------------------------------------


def get_server_registry() -> list[ServerSpec]:
    """Devuelve la tabla de servidores MCP disponibles (segÃºn rutas resueltas).

    Ampliar aquÃ­ cuando se instalen nuevos MCPs (postgis, executor, ...).
    """
    python = _python()
    base_env = _base_env()

    qgis_src = _server_dir("qgis", "src", "mcp_qgis", "server.py")
    postgis_src = _server_dir("postgis", "src", "postgis", "server.py")
    obsidian_bridge = _server_dir("mcp-obsidian", "obsidian_mcp_bridge.py")
    lidar_src = _server_dir("lidar", "server.py")
    remote_sensing_src = _server_dir("remote_sensing", "server.py")
    odm_src = _server_dir("odm", "server.py")
    gee_src = _server_dir("gee", "server.py")
    colab_src = _server_dir("colab", "server.py")
    obsidian_url, obsidian_token = _obsidian_creds()
    postgis_bind = _postgis_binding()
    postgis_ready = postgis_bind is not None

    servers = [
        ServerSpec(
            name="qgis",
            command=python,
            args=(str(qgis_src),),
            cwd=_server_dir("qgis"),
            env={**base_env, "PYTHONPATH": str(BASE_DIR) + os.pathsep + str(_server_dir("qgis"))},
            description="QGIS Desktop integration (PyQGIS + Processing)",
            entry_check=qgis_src,
        ),
        ServerSpec(
            name="obsidian",
            command=python,
            args=(str(obsidian_bridge), obsidian_url),
            cwd=_server_dir("mcp-obsidian"),
            env={**base_env, "OBSIDIAN_BEARER_TOKEN": obsidian_token,
                 "OBSIDIAN_VAULT_PATH": OBSIDIAN_VAULT_PATH},
            description="Obsidian vault solo lectura (puente stdio -> plugin; escritura con OBSIDIAN_ALLOW_WRITE=1)",
            entry_check=obsidian_bridge,
            # Opt-in: solo si el usuario configuro URL y token (sin ellos el bridge
            # saldria al instante).
            requires_token=not (obsidian_token and obsidian_url),
        ),
        ServerSpec(
            name="lidar",
            command=python,
            args=(str(lidar_src),),
            cwd=_server_dir("lidar"),
            env={**base_env, "PYTHONPATH": str(BASE_DIR) + os.pathsep + str(_server_dir("lidar"))},
            description="LiDAR: nubes de puntos LAS/LAZ (laspy) — degrada con mensaje claro si falta laspy/rasterio",
            entry_check=lidar_src,
        ),
        ServerSpec(
            name="remote_sensing",
            command=python,
            args=(str(remote_sensing_src),),
            cwd=_server_dir("remote_sensing"),
            env={**base_env, "PYTHONPATH": str(BASE_DIR) + os.pathsep + str(_server_dir("remote_sensing"))},
            description="Sensores remotos: STAC/Sentinel-2 (pystac-client + rasterio) — degrada si faltan",
            entry_check=remote_sensing_src,
        ),
        ServerSpec(
            name="odm",
            command=python,
            args=(str(odm_src),),
            cwd=_server_dir("odm"),
            env={**base_env, "PYTHONPATH": str(BASE_DIR) + os.pathsep + str(_server_dir("odm"))},
            description="Fotogrametría: cliente NodeODM/WebODM (stdlib, sin deps nuevas)",
            entry_check=odm_src,
        ),
        ServerSpec(
            name="gee",
            command=python,
            args=(str(gee_src),),
            cwd=_server_dir("gee"),
            env={**base_env, "PYTHONPATH": str(BASE_DIR) + os.pathsep + str(_server_dir("gee"))},
            description="Google Earth Engine: composites, indices y series calculados en la nube (earthengine-api; pide login con Google)",
            entry_check=gee_src,
        ),
        ServerSpec(
            name="colab",
            command=python,
            args=(str(colab_src),),
            cwd=_server_dir("colab"),
            env={**base_env, "PYTHONPATH": str(BASE_DIR) + os.pathsep + str(_server_dir("colab"))},
            description="Google Colab: Python en la maquina gratuita del usuario (analisis, estadistica, modelos, Earth Engine)",
            entry_check=colab_src,
        ),
    ]
    # MCP de PostGIS: se ata a UNA base (la del .env o una conexion registrada); sus tools no llevan `conn`.
    if postgis_ready:
        bind_name, bind_env = postgis_bind
        servers.append(
            ServerSpec(
                name="postgis",
                command=python,
                args=(str(postgis_src),),
                cwd=_server_dir("postgis"),
                env={
                    **base_env,
                    **bind_env,
                    "PYTHONPATH": str(BASE_DIR) + os.pathsep + str(_server_dir("postgis")),
                },
                description=f"PostGIS async (PostgreSQL + extension espacial) sobre la conexion '{bind_name}'",
                entry_check=postgis_src,
            )
        )

    # MCP de ArcGIS Pro: solo si el usuario define ARCPY_PYTHON_PATH en .env
    # (el intérprete de la instalación de ArcGIS Pro con arcpy). Se invoca como
    # módulo (`-m arcgis_mcp.server`, no como script) porque usa imports
    # relativos dentro del paquete `arcgis_mcp/`.
    if _arcgis_configured():
        arcgispro_dir = _server_dir("arcgispro")
        servers.append(
            ServerSpec(
                name="arcgispro",
                command=python,
                args=("-m", "arcgis_mcp.server"),
                cwd=arcgispro_dir,
                env={**base_env, "PYTHONPATH": str(BASE_DIR) + os.pathsep + str(arcgispro_dir),
                     "ARCGIS_MCP_ALLOWED_ROOTS": _arcgis_allowed_roots()},
                description="ArcGIS Pro (arcpy vía worker subprocess async por job, PathGuard)",
                entry_check=arcgispro_dir / "arcgis_mcp" / "server.py",
            )
        )

    # MCP de Metashape (fotogrametría): solo si hay una instalacion (autodetectada o del .env).
    if _metashape_configured():
        metashape_src = _server_dir("metashape", "server.py")
        servers.append(
            ServerSpec(
                name="metashape",
                command=python,
                args=(str(metashape_src),),
                cwd=_server_dir("metashape"),
                env={**base_env, "PYTHONPATH": str(BASE_DIR) + os.pathsep + str(_server_dir("metashape"))},
                description="Agisoft Metashape: tu ventana (AtlasGeo Bridge) o headless; etapas, GCP, multiespectral y API completa",
                entry_check=metashape_src,
            )
        )

    # MCP de ENVI (teledeteccion, catalogo ENVITask): solo si hay una instalacion utilizable.
    if _envi_configured():
        envi_src = _server_dir("envi", "server.py")
        servers.append(
            ServerSpec(
                name="envi",
                command=python,
                args=(str(envi_src),),
                cwd=_server_dir("envi"),
                env={**base_env, "PYTHONPATH": str(BASE_DIR) + os.pathsep + str(_server_dir("envi"))},
                description="ENVI: catalogo nativo de ENVITask (buscar/detalle/ejecutar) en tu ventana de ENVI "
                            "(extension AtlasGeo Bridge) o en una que abre AtlasGeo",
                entry_check=envi_src,
            )
        )

    # MCP de RustGIS (opcional): solo si hay rustgis-cli. Trabaja en la ventana abierta (attach) o en un proyecto propio.
    rustgis_exe = _rustgis_cli()
    if rustgis_exe:
        rustgis_src = _server_dir("rustgis", "server.py")
        servers.append(
            ServerSpec(
                name="rustgis",
                command=python,
                args=(str(rustgis_src),),
                cwd=_server_dir("rustgis"),
                env={**base_env, "PYTHONPATH": str(BASE_DIR) + os.pathsep + str(_server_dir("rustgis")),
                     "RUSTGIS_CLI_PATH": rustgis_exe},
                description="RustGIS: GIS de escritorio en Rust (trabaja en la ventana abierta o en un proyecto propio; tools rustgis_*)",
                entry_check=rustgis_src,
                init_timeout=60.0,
            )
        )

    # MCP de Supabase (servidor alojado, via puente de AtlasGeo): opt-in, solo si el usuario guardo token + proyecto.
    sb = _supabase_mcp_settings()
    if sb is not None:
        sb_src = _server_dir("supabase_remote", "server.py")
        servers.append(
            ServerSpec(
                name="supabase",
                command=python,
                args=(str(sb_src),),
                cwd=_server_dir("supabase_remote"),
                env={**base_env, "PYTHONPATH": str(BASE_DIR) + os.pathsep + str(_server_dir("supabase_remote")),
                     "SUPABASE_ACCESS_TOKEN": sb["token"], "SUPABASE_PROJECT_REF": sb["project_ref"],
                     "SUPABASE_ALLOW_WRITE": "1" if sb["allow_write"] else "0",
                     "SUPABASE_FEATURES": ",".join(sb["features"])},
                description="Supabase (MCP alojado a traves de AtlasGeo: proyecto fijado, solo lectura por defecto, sin Node)",
                entry_check=sb_src,
                init_timeout=60.0,
            )
        )

    return [s for s in servers if s.ready and not s.requires_token]
