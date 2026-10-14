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

from atlas_ai.paths import (
    generated_scripts_dir,
    graphify_out_dir,
    logs_dir,
    obsidian_vault_dir,
    repo_root,
)

from atlas_ai.gateway.discovery import ORIGEN_USUARIO, discover_mcps

try:
    from dotenv import load_dotenv

    load_dotenv(repo_root() / ".env")
except ImportError:  # pragma: no cover
    pass

BASE_DIR = repo_root()
_log = logging.getLogger("atlas.gateway.config")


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
    # gateway.settings / ATLAS_<NAME>_CALL_TIMEOUT_S) y de su arranque/initialize.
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
# Rutas base compartidas (fuente inmutable en el paquete, datos en ~/.atlasai)
# ---------------------------------------------------------------------------

def _obsidian_vault_path() -> str:
    """Vault de Obsidian: prioridad atlas_config.json (vault_path) -> repo."""
    return str(obsidian_vault_dir())


SKILLS_PATH = str(repo_root() / "atlas_ai" / "builtin_skills")
SCRIPTS_PATH = str(generated_scripts_dir())
OBSIDIAN_VAULT_PATH = _obsidian_vault_path()
GRAPHIFY_OUT_PATH = str(graphify_out_dir())
LOGS_PATH = str(logs_dir())


def _base_env() -> dict[str, str]:
    return {
        "SKILLS_PATH": SKILLS_PATH,
        "SCRIPTS_PATH": SCRIPTS_PATH,
        "GRAPHIFY_OUT_PATH": GRAPHIFY_OUT_PATH,
        "LOGS_PATH": LOGS_PATH,
        "PYTHONPATH": str(BASE_DIR),
    }


def _python() -> str:
    return sys.executable or "python"


def _server_dir(*parts: str) -> Path:
    return BASE_DIR.joinpath("atlas_ai", "builtin_mcps", *parts)


def _postgis_configured() -> bool:
    """Â¿Hay credenciales PostGIS explÃ­citas en .env?

    Solo se registra el MCP de PostGIS cuando el usuario define al menos
    POSTGRES_DB (o POSTGRES_HOST) en .env. Sin ellas se omite, evitando
    arrancar un proceso que intentarÃ­a conectarse a localhost/5432 sin saber
    quÃ© base usar.
    """
    return bool(os.getenv("POSTGRES_DB") or os.getenv("POSTGRES_HOST"))


def _supabase_mcp_settings() -> dict | None:
    """Config del puente Supabase (token + project_ref) o None si el usuario no la hizo (opt-in)."""
    try:
        from atlas_ai.tools.config_store import AtlasConfig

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
    workspaces registrados en Atlas. Registrar un workspace es la autorizacion del usuario, asi que
    lo que hay dentro puede cargarse en ArcGIS Pro sin tocar .env. Lo que no esta registrado sigue bloqueado."""
    roots = [r for r in os.getenv("ARCGIS_MCP_ALLOWED_ROOTS", "").split(os.pathsep) if r.strip()]
    try:
        from atlas_ai.tools.config_store import AtlasConfig

        for entry in AtlasConfig().list_workspaces().values():
            path = str((entry or {}).get("path", "")).strip()
            if path and Path(path).is_dir() and path not in roots:
                roots.append(path)
    except Exception:  # noqa: BLE001
        pass
    return os.pathsep.join(roots)


def _metashape_configured() -> bool:
    """¿Hay un Metashape utilizable definido en .env?

    METASHAPE_PYTHON_PATH (python con el módulo Metashape) o METASHAPE_EXE
    (metashape.exe, modo headless). Sin ninguno no se registra el MCP: el
    servidor no puede hacer nada útil y solo ocuparía un proceso.
    """
    return bool(os.getenv("METASHAPE_PYTHON_PATH") or os.getenv("METASHAPE_EXE"))


def _envi_configured() -> bool:
    """¿Hay un ENVI utilizable? ENVI_IDL_EXE / ENVI_HOME del .env o autodeteccion en Program Files."""
    import glob

    exe = os.getenv("ENVI_IDL_EXE", "").strip()
    if exe and Path(exe).is_file():
        return True
    roots = [os.getenv("ENVI_HOME", "").strip()] if os.getenv("ENVI_HOME") else []
    patterns = [str(Path(r) / "IDL*" / "bin" / "bin.x86_64" / "envi_idl.exe") for r in roots]
    for pf in {os.getenv("ProgramFiles", r"C:\Program Files"), os.getenv("ProgramFiles(x86)", "")}:
        if pf:
            patterns.append(str(Path(pf) / "*" / "ENVI*" / "IDL*" / "bin" / "bin.x86_64" / "envi_idl.exe"))
    return any(glob.glob(pat) for pat in patterns)


def _obsidian_creds() -> tuple[str, str]:
    """URL y token del plugin Obsidian: prioridad atlas_config.json -> env.

    Obsidian es OPT-IN: sin URL explicita no hay default (antes se asumia
    http://127.0.0.1:27200/mcp). Devuelve ("", "") si no esta configurado."""
    try:
        from atlas_ai.tools.config_store import AtlasConfig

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

    Ampliar aquÃ­ cuando se instalen nuevos MCPs (postgis, graphify, executor, ...).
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
    obsidian_url, obsidian_token = _obsidian_creds()
    postgis_ready = _postgis_configured()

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
    ]
    # MCP de PostGIS: solo si el usuario define credenciales en .env.
    if postgis_ready:
        servers.append(
            ServerSpec(
                name="postgis",
                command=python,
                args=(str(postgis_src),),
                cwd=_server_dir("postgis"),
                env={
                    **base_env,
                    "PYTHONPATH": str(BASE_DIR) + os.pathsep + str(_server_dir("postgis")),
                },
                description="PostGIS async (PostgreSQL + extensiÃ³n espacial)",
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

    # MCP de Metashape (fotogrametría): solo si el usuario configura su intérprete/ejecutable.
    if _metashape_configured():
        metashape_src = _server_dir("metashape", "server.py")
        servers.append(
            ServerSpec(
                name="metashape",
                command=python,
                args=(str(metashape_src),),
                cwd=_server_dir("metashape"),
                env={**base_env, "PYTHONPATH": str(BASE_DIR) + os.pathsep + str(_server_dir("metashape"))},
                description="Agisoft Metashape: pipeline fotogramétrico en segundo plano (worker en subproceso)",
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
                description="ENVI: catalogo nativo de ENVITask (buscar/detalle/ejecutar) en headless",
                entry_check=envi_src,
            )
        )

    # MCP de Supabase (servidor alojado, via puente de Atlas): opt-in, solo si el usuario guardo token + proyecto.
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
                description="Supabase (MCP alojado a traves de Atlas: proyecto fijado, solo lectura por defecto, sin Node)",
                entry_check=sb_src,
                init_timeout=60.0,
            )
        )

    base_servers = [s for s in servers if s.ready and not s.requires_token]
    try:
        dynamic = _dynamic_servers()
    except Exception as exc:  # noqa: BLE001 - config corrupta/ilegible: NO tumba el registro entero
        _log.warning(f"[gateway] MCPs dinamicos omitidos (config ilegible): {type(exc).__name__}: {exc}")
        dynamic = []
    # Nombres homonimos (usuario vs builtin): gana el builtin, con aviso.
    taken = {s.name for s in base_servers}
    unique: list[ServerSpec] = []
    for spec in dynamic:
        if spec.name in taken:
            _log.warning(
                f"[gateway] el MCP del usuario '{spec.name}' se ignora: ya existe un backend "
                "integrado con ese nombre (renombralo para usarlo)."
            )
            continue
        taken.add(spec.name)
        unique.append(spec)
    return base_servers + unique


# ---------------------------------------------------------------------------
# MCPs dinÃ¡micos (Fase 4: descubrimiento hÃ­brido).
#   Origen config  : registrados vÃ­a "atlas-ai add-mcp" (atlas_config.json).
#   Origen directorio: carpetas presentes en ~/.atlasai/mcps/ (manuales o
#   registradas). Se fusionan: la metadata del config tiene prioridad y el
#   filtro 'use mcp' solo aplica a los MCPs de terceros.
# ---------------------------------------------------------------------------


def _dynamic_servers() -> list[ServerSpec]:
    """Convierte MCPs de terceros (config + escaneo de ~/.atlasai/mcps/) en
    ServerSpec para el gateway.

    'use mcp' filtra cuÃ¡les cargar: "*" carga todos los activos; una lista
    concreta solo los nombrados. Los MCPs de fÃ¡brica (qgis, obsidian, ...)
    siempre se cargan.
    """
    try:
        from atlas_ai.tools.config_store import AtlasConfig

        data = AtlasConfig().load()
        config_mcps = data.get("mcps", {})
        use = data.get("use_mcps", [])
    except Exception as exc:  # noqa: BLE001 - ImportError o ConfigCorruptError: solo se omiten los dinamicos
        _log.warning(f"[gateway] no se pudo leer la config de MCPs dinamicos: {type(exc).__name__}: {exc}")
        config_mcps = {}
        use = []

    allow_all = "*" in use

    # Inventario por directorio: MCPs de terceros presentes en ~/.atlasai/mcps/.
    scanned = {
        name: meta
        for name, meta in discover_mcps().items()
        if meta.get("origen") == ORIGEN_USUARIO
    }

    # FusiÃ³n: prioridad a la metadata registrada en config (path/entry/active).
    names = sorted(set(config_mcps) | set(scanned))
    python = _python()
    base_env = _base_env()
    specs: list[ServerSpec] = []
    for name in names:
        meta = dict(config_mcps.get(name, {}))
        if not meta.get("active", True):
            continue
        if use and not allow_all and name not in use:
            continue
        scan = scanned.get(name, {})
        path = Path(meta.get("path") or scan.get("path", ""))
        entry = meta.get("entry") or scan.get("entry", "main.py")
        entry_path = path / entry
        # Si el entry configurado no existe se usa el real detectado por discovery
        # (p. ej. repos anidados). La reparacion PERSISTENTE es un paso explicito:
        # ver repair_mcp_entries() (una funcion de lectura no escribe el config).
        if not entry_path.is_file() and scan.get("entry"):
            entry_path = path / scan["entry"]
        if not entry_path.is_file():
            continue
        specs.append(
            ServerSpec(
                name=name,
                command=python,
                args=(str(entry_path),),
                cwd=path,
                env={**base_env, "PYTHONPATH": str(BASE_DIR) + os.pathsep + str(path)},
                description=f"MCP externo (descubierto en {path})",
                entry_check=entry_path,
            )
        )
    return specs


def repair_mcp_entries() -> list[str]:
    """Paso EXPLICITO de auto-reparacion: si el ``entry`` configurado de un MCP
    registrado ya no existe pero discovery encontro el real, lo persiste en
    atlas_config.json. Devuelve los nombres reparados. Lo invoca el arranque /
    ``atlas_reload``; ``get_server_registry()`` nunca escribe."""
    from atlas_ai.tools.config_store import AtlasConfig

    cfg = AtlasConfig()
    data = cfg.load()
    config_mcps = data.get("mcps", {}) or {}
    if not config_mcps:
        return []
    scanned = {
        name: meta
        for name, meta in discover_mcps().items()
        if meta.get("origen") == ORIGEN_USUARIO
    }
    repaired: list[str] = []
    for name, meta in config_mcps.items():
        scan = scanned.get(name, {})
        if not scan.get("entry"):
            continue
        path = Path(meta.get("path") or scan.get("path", ""))
        configured = meta.get("entry") or scan.get("entry", "main.py")
        if (path / configured).is_file() or not (path / scan["entry"]).is_file():
            continue
        data.setdefault("mcps", {}).setdefault(name, {})["entry"] = scan["entry"]
        repaired.append(name)
    if repaired:
        cfg.save(data)
    return repaired
