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

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:  # pragma: no cover
    pass

BASE_DIR = Path(__file__).resolve().parent.parent


def _resolve(env_name: str, default_rel: str) -> str:
    """Ruta absoluta desde .env o fallback relativo al repo (norma AGENTS.md)."""
    return str(Path(os.getenv(env_name, str(BASE_DIR / default_rel))).resolve())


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

    @property
    def ready(self) -> bool:
        if self.requires_token:
            return False
        if self.entry_check is None:
            return True
        return self.entry_check.exists()


# ---------------------------------------------------------------------------
# Rutas base compartidas (mismas que usa setup.py / mcp_servers)
# ---------------------------------------------------------------------------

SKILLS_PATH = _resolve("SKILLS_PATH", "skills")
SCRIPTS_PATH = _resolve("SCRIPTS_PATH", "generated_scripts")
OBSIDIAN_VAULT_PATH = _resolve("OBSIDIAN_VAULT_PATH", "obsidian")
GRAPHIFY_OUT_PATH = _resolve("GRAPHIFY_OUT_PATH", "graphify_out")
LOGS_PATH = _resolve("LOGS_PATH", "logs")


def _base_env() -> dict[str, str]:
    return {
        "SKILLS_PATH": SKILLS_PATH,
        "SCRIPTS_PATH": SCRIPTS_PATH,
        "OBSIDIAN_VAULT_PATH": OBSIDIAN_VAULT_PATH,
        "GRAPHIFY_OUT_PATH": GRAPHIFY_OUT_PATH,
        "LOGS_PATH": LOGS_PATH,
        "PYTHONPATH": str(BASE_DIR),
    }


def _python() -> str:
    return sys.executable or "python"


def _server_dir(*parts: str) -> Path:
    return BASE_DIR.joinpath("mcp_servers", *parts)


def _spatialite_default_db() -> str:
    """BD por defecto del MCP de SpatiaLite: SOLO si el usuario la define en .env.

    No se elige ninguna BD automáticamente (ni la primera registrada ni las de
    los workspaces): esas se consultan con las tools locales del gateway
    (spatial_db_* / workspace_catalog). Si SQLITE_DB_PATH está definido, el
    MCP del tercero trabaja sobre esa BD única; si no, se omite del registro.
    """
    return os.getenv("SQLITE_DB_PATH", "")


def _obsidian_creds() -> tuple[str, str]:
    """URL y token del plugin Obsidian: prioridad atlas_config.json -> env."""
    try:
        from cli.config_store import AtlasConfig

        cfg = AtlasConfig().get_obsidian()
    except Exception:  # noqa: BLE001
        cfg = {}
    if cfg.get("token"):
        return (cfg.get("url") or "http://127.0.0.1:27200/mcp"), cfg["token"]
    url = os.getenv("OBSIDIAN_MCP_URL", "")
    token = os.getenv("OBSIDIAN_BEARER_TOKEN", "")
    return (url or "http://127.0.0.1:27200/mcp"), token


# ---------------------------------------------------------------------------
# Registro maestro de servidores MCP
# ---------------------------------------------------------------------------


def get_server_registry() -> list[ServerSpec]:
    """Devuelve la tabla de servidores MCP disponibles (según rutas resueltas).

    Ampliar aquí cuando se instalen nuevos MCPs (postgis, graphify, executor, ...).
    """
    python = _python()
    base_env = _base_env()

    qgis_src = _server_dir("qgis", "src", "mcp_qgis", "server.py")
    spatialite_src = _server_dir("spatialite", "src", "sqlite_mcp", "server.py")
    obsidian_bridge = _server_dir("mcp-obsidian", "obsidian_mcp_bridge.py")
    obsidian_url, obsidian_token = _obsidian_creds()
    spatialite_db = _spatialite_default_db()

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
            env={**base_env, "OBSIDIAN_BEARER_TOKEN": obsidian_token},
            description="Obsidian vault read/write (puente stdio -> plugin)",
            entry_check=obsidian_bridge,
            # Sin token el bridge sale al instante; no lo registramos.
            requires_token=not obsidian_token,
        ),
    ]
    # MCP de SpatiaLite (una sola BD por proceso): solo se registra si hay una
    # SQLITE_DB_PATH explícita en .env. Sin ella, la funcionalidad espacial se
    # cubre con las tools locales del gateway (spatial_db_* / workspace_catalog),
    # que leen las BDs del proyecto directamente.
    if spatialite_db:
        servers.append(
            ServerSpec(
                name="spatialite",
                command=python,
                args=(str(spatialite_src),),
                cwd=_server_dir("spatialite"),
                env={
                    **base_env,
                    "PYTHONPATH": str(BASE_DIR) + os.pathsep + str(_server_dir("spatialite")),
                    "SQLITE_DB_PATH": spatialite_db,
                },
                description="SpatiaLite / GeoPackage / SQLite espacial (BD única de .env)",
                entry_check=spatialite_src,
            )
        )

    base_servers = [s for s in servers if s.ready and not s.requires_token]
    return base_servers + _dynamic_servers()


# ---------------------------------------------------------------------------
# MCPs dinámicos registrados vía "atlas-ai add-mcp" (Fase 5, atlas_config.json)
# ---------------------------------------------------------------------------


def _dynamic_servers() -> list[ServerSpec]:
    """Convierte los MCPs de atlas_config.json en ServerSpec para el gateway.

    'use mcp' filtra cuáles cargar: "*" carga todos los activos; una lista
    concreta solo los nombrados. Los MCPs de fábrica (qgis, spatialite, obsidian)
    siempre se cargan.
    """
    try:
        from cli.config_store import AtlasConfig
    except ImportError:  # pragma: no cover
        return []

    cfg = AtlasConfig()
    data = cfg.load()
    mcps = data.get("mcps", {})
    use = data.get("use_mcps", [])
    if not mcps:
        return []
    allow_all = "*" in use

    python = _python()
    base_env = _base_env()
    specs: list[ServerSpec] = []
    for name, entry in mcps.items():
        if not entry.get("active", True):
            continue
        if use and not allow_all and name not in use:
            continue
        path = Path(entry.get("path", ""))
        entry_path = path / entry.get("entry", "main.py")
        if not entry_path.is_file():
            continue
        specs.append(
            ServerSpec(
                name=name,
                command=python,
                args=(str(entry_path),),
                cwd=path,
                env={**base_env, "PYTHONPATH": str(BASE_DIR) + os.pathsep + str(path)},
                description=f"MCP externo registrado con atlas-ai add-mcp ({name})",
                entry_check=entry_path,
            )
        )
    return specs
