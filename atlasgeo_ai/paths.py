"""Rutas del perfil de AtlasGeo.

Raiz del perfil: solo `.env`, `atlasgeo_config.json` (+ su `.lock`) y las carpetas de `PROFILE_SUBDIRS`:

    biblioteca/      registro de la biblioteca global (tus carpetas), modelos LiDAR y respaldos de bases
    binarios/        binarios y dependencias descargadas (mod_spatialite, cliente JS de Earth Engine)
    brain_learning/  cerebro de APRENDIZAJE (grafo, docs, metricas de uso)
    cache/           lo que se puede reconstruir (catalogos e indices descargados, papelera)
    gateway/         estado en ejecucion (daemon, procesos, sesiones, buzones de los puentes, manifiesto de rutas)
    logs/            logs por servidor y linaje
    skills/          skills del usuario
    tools/           tools del toolbox AtlasGeo-AI de cada programa
    workflows/       registro de workflows
    workspace/       registro de workspaces

UNICA fuente de las rutas del perfil del usuario (~/.atlasgeo, o ATLASGEO_HOME). Ningun modulo arma una ruta
del perfil por su cuenta: importa la funcion de aqui. Los programas externos que no pueden importar este
modulo (add-in de ArcGIS Pro, extension de ENVI, puente de Metashape, plugin de QGIS) leen las rutas ya
resueltas del manifiesto <perfil>/gateway/paths.json, que escribe `publish_layout()`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from atlasgeo_ai.core.fsutil import atomic_write_text  # solo libreria estandar: sin ciclos

PROFILE_DIR_NAME = ".atlasgeo"
# Programas con caja de herramientas AtlasGeo-AI (cada uno con su carpeta de tools en el perfil).
TOOLBOX_PROGRAMS = ("arcgispro", "metashape", "qgis", "rustgis")
ENV_ATLASGEO_HOME = "ATLASGEO_HOME"          # override de la raiz del perfil (tests, instalaciones portables, CI)
ENV_FILE_NAME = ".env"
CONFIG_FILE_NAME = "atlasgeo_config.json"

# Carpeta de AtlasGeo en "Mi unidad" de Google Drive: Colab (colab/) y Earth Engine (GEE/) guardan dentro.
DRIVE_ROOT_FOLDER = "AtlasGeo-AI"
DRIVE_COLAB_FOLDER = "colab"
DRIVE_FOLDER_MIME = "application/vnd.google-apps.folder"

PROFILE_SUBDIRS: tuple[tuple[str, str], ...] = (
    ("biblioteca", "Registro de la biblioteca global (carpetas del usuario), modelos LiDAR y respaldos de bases"),
    ("binarios", "Binarios y dependencias descargadas (mod_spatialite, cliente JS de Earth Engine)"),
    ("brain_learning", "Cerebro de aprendizaje: grafo, docs y metricas de uso"),
    ("cache", "Datos reconstruibles: catalogos e indices descargados, papelera"),
    ("gateway", "Estado en ejecucion: daemon, procesos, sesiones y buzones de los puentes"),
    ("logs", "Logs por servidor y linaje de ejecuciones"),
    ("skills", "Skills del usuario"),
    ("tools", "Tools del toolbox AtlasGeo-AI, una subcarpeta por programa"),
    ("workflows", "Registro de workflows del usuario"),
    ("workspace", "Registro de workspaces"),
)
PROFILE_FILES: tuple[str, ...] = (CONFIG_FILE_NAME,)

# Manifiesto de rutas para los programas externos: <perfil>/gateway/paths.json (ver publish_layout).
PATHS_MANIFEST_NAME = "paths.json"
LAYOUT_VERSION = 1
BRIDGE_PROGRAMS = ("arcgis", "envi", "metashape")


# ------------------------------------------------------------------------------------------------ raiz y repo

def user_home() -> Path:
    """Raiz del perfil del usuario: ATLASGEO_HOME o Path.home()/.atlasgeo (siempre absoluta)."""
    override = os.getenv(ENV_ATLASGEO_HOME, "").strip()
    root = Path(override).expanduser() if override else Path.home() / PROFILE_DIR_NAME
    return root.resolve()


# ------------------------------------------------------------------------------- carpetas personales del usuario

# Carpetas personales de lo mas a lo menos usado: identificador de Windows (CSIDL, respeta la redireccion a OneDrive
# u otra unidad) y nombres con que pueden existir bajo la carpeta del usuario.
_USER_FOLDERS: tuple[tuple[int | None, tuple[str, ...]], ...] = (
    (0x10, ("Desktop", "Escritorio")),
    (0x05, ("Documents", "Documentos")),
    (None, ("Downloads", "Descargas")),
    (0x27, ("Pictures", "Imágenes")),
    (0x0E, ("Videos", "Vídeos")),
    (None, ("OneDrive",)),
    (0x0D, ("Music", "Música")),
)
_CSIDL_PERSONAL = 0x05


def _windows_folder(csidl: int) -> Path | None:
    """Ruta real de una carpeta personal en Windows (None fuera de Windows o si no se puede resolver)."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        if ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf) == 0 and buf.value:
            return Path(buf.value)
    except (OSError, AttributeError, ValueError):
        return None
    return None


def user_documents_dir() -> Path:
    """Documentos del usuario (en Windows, donde de verdad esta aunque se haya redirigido)."""
    return _windows_folder(_CSIDL_PERSONAL) or Path.home() / "Documents"


def user_folders() -> list[Path]:
    """Carpetas personales que existen (Escritorio, Documentos, Descargas...), sin repetir, de la mas a la menos
    usada. Lo que se muestra o se recorre para encontrar los datos del usuario."""
    home = Path.home()
    out: list[Path] = []
    seen: set[Path] = set()
    for csidl, names in _USER_FOLDERS:
        real = _windows_folder(csidl) if csidl is not None else None
        for candidate in ([real] if real else []) + [home / n for n in names]:
            try:
                resolved = candidate.resolve()
            except OSError:
                continue
            if resolved not in seen and resolved.is_dir():
                seen.add(resolved)
                out.append(resolved)
    return out


def repo_root() -> Path:
    """Raiz del repositorio AtlasGeo AI (codigo fuente inmutable)."""
    return Path(__file__).resolve().parent.parent


def env_file() -> Path:
    """`.env` del perfil (rutas de programas y variables del usuario)."""
    return user_home() / ENV_FILE_NAME


def env_files() -> list[Path]:
    """`.env` que lee AtlasGeo, de menor a mayor prioridad: el del repo (desarrollo) y el del perfil del usuario.
    El de la carpeta desde donde se lanza NO se lee: un `.env` ajeno podria cambiar ejecutables o credenciales."""
    return [repo_root() / ".env", env_file()]


def load_env() -> None:
    """Carga los `.env` de `env_files()` con una sola regla para todo AtlasGeo (gateway, servidores MCP, CLI, WebUI):
    el del perfil manda sobre el del repo. Sin python-dotenv no hace nada (valen las variables del proceso)."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    repo, profile = env_files()
    load_dotenv(repo)
    load_dotenv(profile, override=True)


def atlasgeo_config_path() -> Path:
    """Configuracion del usuario (bases registradas, conexiones, ajustes de GEE y Colab...)."""
    return user_home() / CONFIG_FILE_NAME


# ------------------------------------------------------------------------------------------------ zonas del perfil

def biblioteca_dir() -> Path:
    """Biblioteca global: `registro.json` con las carpetas del usuario y un catalogo por carpeta (los datos NO se
    copian: viven en sus carpetas)."""
    return user_home() / "biblioteca"


def binarios_dir() -> Path:
    """Binarios descargados (mod_spatialite, que el motor carga con load_extension)."""
    return user_home() / "binarios"


def brain_learning_dir() -> Path:
    """Cerebro de aprendizaje del usuario."""
    return user_home() / "brain_learning"


def cache_dir() -> Path:
    """Datos reconstruibles: se pueden borrar sin perder nada del usuario."""
    return user_home() / "cache"


def gateway_dir() -> Path:
    """Estado en ejecucion del gateway y de lo que comparte con los programas (no versionado)."""
    return user_home() / "gateway"


ENV_LOGS_PATH = "LOGS_PATH"


def logs_dir() -> Path:
    """Carpeta de logs: ``LOGS_PATH`` (el gateway la pasa a cada servidor) o ``~/.atlasgeo/logs``. Logs por servidor,
    system.log y el linaje leen la misma, asi con el override no quedan repartidos en dos carpetas."""
    override = os.getenv(ENV_LOGS_PATH, "").strip()
    return Path(override).expanduser() if override else user_home() / "logs"


def user_skills_dir() -> Path:
    return user_home() / "skills"


def tools_root() -> Path:
    return user_home() / "tools"


def workflows_dir() -> Path:
    """Registro de workflows (recetas, modelos de QGIS, Batch Process de Metashape...): el archivo sigue en su lugar."""
    return user_home() / "workflows"


def workspace_dir() -> Path:
    return user_home() / "workspace"


# ------------------------------------------------------------------------------------------------ biblioteca

def lidar_models_dir() -> Path:
    """Modelos de clasificacion LiDAR entrenados por el usuario."""
    return biblioteca_dir() / "modelos" / "lidar"


def db_backups_dir() -> Path:
    """Respaldos automaticos de una base global antes de que el usuario autorice escribirla."""
    return biblioteca_dir() / "respaldos" / "bases"


def experts_dir() -> Path:
    """Definiciones de los expertos exportadas para clientes genericos."""
    return biblioteca_dir() / "expertos"


def documents_dir() -> Path:
    """Documentos que el usuario solo convirtio a Markdown (sin ingerirlos al cerebro)."""
    return biblioteca_dir() / "documentos"


# ------------------------------------------------------------------------------------------------ binarios

def gee_node_dir() -> Path:
    """Cliente JavaScript de Earth Engine (`@google/earthengine` instalado con npm)."""
    return binarios_dir() / "gee_node"


# ------------------------------------------------------------------------------------------------ cerebro

def brain_graph_dir() -> Path:
    return brain_learning_dir() / "graph"


def scripts_usage_path() -> Path:
    return brain_learning_dir() / "scripts" / "_uso_scripts.json"


def native_usage_path() -> Path:
    """Contador de usos de los algoritmos nativos (a las 3 corridas buenas pasan a nodo `native`)."""
    return brain_learning_dir() / "native_usage.json"


# ------------------------------------------------------------------------------------------------ cache

def trash_dir() -> Path:
    """Papelera de AtlasGeo (lo que el usuario quita desde la WebUI)."""
    return cache_dir() / "trash"


def gee_catalog_dir() -> Path:
    return cache_dir() / "gee_catalog"


def metashape_catalog_path() -> Path:
    """Catalogo de la API de Metashape (se regenera al cambiar el ejecutable)."""
    return cache_dir() / "metashape" / "catalog.json"


# ------------------------------------------------------------------------------------------------ gateway

def gateway_lock_path() -> Path:
    """Lock informativo del daemon del gateway (pid, puerto, hora de arranque)."""
    return gateway_dir() / "daemon.json"


def launched_pids_path() -> Path:
    """Procesos que AtlasGeo abrio (para cerrarlos solo a ellos)."""
    return gateway_dir() / "launched_pids.json"


def paths_manifest_path() -> Path:
    return gateway_dir() / PATHS_MANIFEST_NAME


def bridge_dir(program: str) -> Path:
    """Buzon del puente en vivo de un programa (arcgis, envi o metashape)."""
    if program not in BRIDGE_PROGRAMS:
        raise ValueError(f"puente desconocido: {program!r} (validos: {', '.join(BRIDGE_PROGRAMS)})")
    return gateway_dir() / "bridges" / program


def webui_token_path() -> Path:
    """Token de sesion de la WebUI (solo el usuario puede leerlo): sin el no se abre la pagina ni se usa la API."""
    return gateway_dir() / "webui_token"


def qgis_token_path() -> Path:
    """Token compartido entre el plugin de QGIS y el cliente MCP."""
    return gateway_dir() / "qgis_mcp_token"


def qgis_port_path() -> Path:
    """Puerto en el que escucha el plugin de QGIS (lo escribe el plugin)."""
    return gateway_dir() / "qgis_mcp.json"


def colab_runtime_dir() -> Path:
    """Sesion de Colab y sus ejecuciones (la WebUI, la CLI y el LLM comparten la misma maquina)."""
    return gateway_dir() / "colab"


def gee_runtime_dir() -> Path:
    """Seguimiento de Earth Engine: exportaciones, scripts en curso y repositorio del Code Editor."""
    return gateway_dir() / "gee"


def metashape_runtime_dir() -> Path:
    """Pedidos headless, indice de jobs y eventos de Metashape."""
    return gateway_dir() / "metashape"


# ------------------------------------------------------------------------------------------------ tools

def tools_dir(server: str) -> Path:
    """Tools reutilizables de un programa: las carga el grupo AtlasGeo-AI de su toolbox."""
    return tools_root() / server


def tool_test_data_dir() -> Path:
    """Copias temporales de capas para probar una tool; se borran al terminar. El registro salta las carpetas '_'."""
    return tools_root() / "_test_data"


# ------------------------------------------------------------------------------------------------ fuera del perfil

WORKSPACE_META_DIR_NAME = ".atlasgeo"


def workspace_meta_dir(workspace_root: str | Path) -> Path:
    """Carpeta de metadatos DENTRO de un workspace (catalogo, ajustes, contexto de GEE, eventos, jobs)."""
    return Path(workspace_root) / WORKSPACE_META_DIR_NAME


# Vista previa de LiDAR: subcarpeta junto a la nube original, DENTRO de su workspace (tools/lidar_stage.py). El escaneo
# del workspace no la cataloga: son resultados que el usuario aun no guardo.
LIDAR_PREVIEW_DIRNAME = "vista_previa_lidar"


def builtin_mcps_dir() -> Path:
    return repo_root() / "atlasgeo_ai" / "builtin_mcps"


def builtin_skills_dir() -> Path:
    return repo_root() / "atlasgeo_ai" / "builtin_skills"


def is_development_repo() -> bool:
    """True si AtlasGeo corre desde un checkout (con .git / pyproject.toml) y no desde un paquete instalado."""
    root = repo_root()
    return (root / ".git").is_dir() or (root / "pyproject.toml").is_file()


# ------------------------------------------------------------------------------------------------ utilidades

def human_size(size: float) -> str:
    """Tamano legible (B/KB/MB/GB)."""
    size = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


# --------------------------------------------------------------------------------------- archivos de cada zona
# Toda ruta de un archivo del perfil sale de aqui (test_rutas_centralizadas lo impone).


def lineage_path() -> Path:
    """Registro de linaje (Regla 3.1): una linea JSON por ejecucion."""
    return logs_dir() / "lineage.jsonl"


def activity_events_path() -> Path:
    """Eventos de las corridas (workflows, jobs, llamadas) que lee el Registro de la WebUI."""
    return logs_dir() / "workflow_events.jsonl"


def gateway_log_path() -> Path:
    return logs_dir() / "gateway.log"


def colab_login_log_path() -> Path:
    return logs_dir() / "colab_login.log"


def gee_catalog_index_path() -> Path:
    return cache_dir() / "index.json"


def gee_catalog_cards_path() -> Path:
    return cache_dir() / "cards.json"


def stac_collections_cache_path() -> Path:
    return cache_dir() / "stac_collections.json"


def stac_assets_cache_path() -> Path:
    return cache_dir() / "stac_assets.json"


def workflow_jobs_index_path() -> Path:
    """Indice de las corridas de workflows (job -> carpeta)."""
    return workflows_dir() / "jobs.json"


def workflows_registry_path() -> Path:
    return workflows_dir() / "registro.json"


def legacy_recipes_dir() -> Path:
    """Carpeta de recetas de versiones anteriores (antes de la carpeta de workflows que elige el usuario)."""
    return workflows_dir() / "recipes"


def workflow_editor_live_path() -> Path:
    return workflows_dir() / "editor_live.json"


def workflow_editor_open_path() -> Path:
    return workflows_dir() / "editor_open.json"


def workflow_catalog_cache_path() -> Path:
    return workflows_dir() / "catalog_cache.json"


def workflow_algorithms_cache_path() -> Path:
    return workflows_dir() / "algorithms_cache.json"


def biblioteca_registry_path() -> Path:
    return biblioteca_dir() / "registro.json"


def workspaces_registry_path() -> Path:
    return workspace_dir() / "workspaces.json"


def legacy_brain_scripts_dir() -> Path:
    """Copias de codigo del cerebro viejo (las quita `brain reindex`; ahi vive tambien `scripts_usage_path`)."""
    return brain_learning_dir() / "scripts"


def free_path(path: Path) -> Path:
    """`path` o, si ya existe, `<nombre>_2<ext>`, `<nombre>_3<ext>`...: los productos nunca sobrescriben (regla 3.2)."""
    path = Path(path)
    if not path.exists():
        return path
    n = 2
    while (candidate := path.with_name(f"{path.stem}_{n}{path.suffix}")).exists():
        n += 1
    return candidate


# ------------------------------------------------------------------------------------------------ manifiesto

def layout() -> dict[str, Any]:
    """Rutas que necesitan los programas externos, ya resueltas (llaves en ingles). Van con '/' (validas tambien en
    Windows): asi el JSON no lleva escapes y la extension de ENVI, sin JSON_PARSE en modo runtime, las lee tal cual."""
    return {
        "version": LAYOUT_VERSION,
        "root": user_home().as_posix(),
        "logs": logs_dir().as_posix(),
        "bridges": {p: bridge_dir(p).as_posix() for p in BRIDGE_PROGRAMS},
        "tools": {p: tools_dir(p).as_posix() for p in TOOLBOX_PROGRAMS},
        "qgis": {"token": qgis_token_path().as_posix(), "port_file": qgis_port_path().as_posix()},
    }


def publish_layout() -> Path:
    """Escribe el manifiesto de rutas (solo si cambio). Lo llaman la instalacion y el arranque del gateway."""
    target = paths_manifest_path()
    text = json.dumps(layout(), indent=2, ensure_ascii=False) + "\n"
    try:
        if target.read_text(encoding="utf-8") == text:
            return target
    except OSError:
        pass
    atomic_write_text(target, text)      # reintenta si un puente tiene paths.json abierto en ese instante
    return target


def ensure_user_environment() -> dict[str, Any]:
    """Crea la estructura del perfil si aun no existe (idempotente) y publica el manifiesto de rutas."""
    root = user_home()
    created_dirs: list[str] = []
    created_files: list[str] = []
    ensured: dict[str, str] = {"profile": str(root)}

    if not root.exists():
        root.mkdir(parents=True, exist_ok=True)
        created_dirs.append(str(root))

    for path in [root / name for name, _desc in PROFILE_SUBDIRS] + [brain_graph_dir()]:
        if not path.exists():
            path.mkdir(parents=True, exist_ok=True)
            created_dirs.append(str(path))
        ensured[str(path.relative_to(root)).replace(os.sep, "/")] = str(path)

    for fname in PROFILE_FILES:
        path = root / fname
        if not path.exists():
            path.write_text("{}\n", encoding="utf-8")      # JSON valido: un archivo vacio se leia como corrupto
            created_files.append(str(path))
        ensured[fname] = str(path)

    ensured[PATHS_MANIFEST_NAME] = str(publish_layout())
    return {"profile_dir": str(root), "ensured": ensured, "created_dirs": created_dirs, "created_files": created_files}
