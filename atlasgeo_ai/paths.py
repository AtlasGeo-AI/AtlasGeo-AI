# ==============================================================================
# SCRIPT_ID: atlasgeo_ai_paths
# DESCRIPTION: Gestor de rutas multiplataforma (Fase 1). Resuelve dinámicamente
#   las rutas del perfil de usuario con pathlib.Path.home() (multiplataforma:
#   Windows, Linux y macOS). Separa de forma estricta el código fuente inmutable
#   (dentro del paquete atlasgeo_ai/) de los datos dinámicos y privados del usuario
#   que viven en ~/.atlasgeo (o %USERPROFILE%\.atlasgeo en Windows).
# INPUTS: {"ATLASGEO_HOME (opcional)": "str override de la raíz del perfil"}
# OUTPUTS: {"dict[str, Path]": "mapa de rutas del perfil de usuario"}
# DEPENDENCIES: [pathlib, os]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

# Raíz del perfil de usuario (multiplataforma).
PROFILE_DIR_NAME = ".atlasgeo"

# Override opcional (tests, instalaciones portable, CI).
ENV_ATLASGEO_HOME = "ATLASGEO_HOME"

# Subcarpetas del perfil de usuario y su propósito.
PROFILE_SUBDIRS: tuple[tuple[str, str], ...] = (
    ("logs", "Historial de ejecuciones y errores del sistema"),
    ("workspace", "Área de trabajo del usuario (proyectos y catálogos)"),
    ("generated_scripts", "Scripts autogenerados y validados por el agente"),
    ("tools", "Tools reutilizables de AtlasGeo, una subcarpeta por programa (grupo AtlasGeo-AI de su toolbox)"),
    ("skills", "Habilidades y prompts personalizados del usuario"),
    ("brain_learning", "Cerebro de aprendizaje: scripts validados, memoria y docs del usuario"),
    ("graphify", "Grafo de conocimiento y skills de graphify (runtime, externo al repo)"),
    ("binarios", "Binarios descargados del sistema (mod_spatialite, etc.)"),
)

# Archivos de perfil que no son carpetas.
PROFILE_FILES: tuple[str, ...] = ("atlasgeo_config.json",)


def user_home() -> Path:
    """Raíz del perfil del usuario: Path.home()/.atlasgeo (multiplataforma)."""
    override = os.getenv(ENV_ATLASGEO_HOME, "").strip()
    if override:
        root = Path(override).expanduser()
    else:
        root = Path.home() / PROFILE_DIR_NAME
    return root.resolve()


def repo_root() -> Path:
    """Raíz del repositorio AtlasGeo AI (código fuente inmutable)."""
    return Path(__file__).resolve().parent.parent


def graphify_dir() -> Path:
    """Raíz de graphify en el perfil (~/.atlasgeo/graphify).

    Contiene el grafo (graphify-out/), los skills por cliente LLM instalados con
    `graphify install --project` (.claude/, .opencode/, .agents/, ...) y los
    archivos siempre-activos (CLAUDE.md, AGENTS.md) al mismo nivel.
    Vive en el perfil (runtime, externo al repo) porque con `uv tool install`
    AtlasGeo queda como un solo .exe y no hay repo que indexar.
    """
    return user_home() / "graphify"


def graphify_out_dir() -> Path:
    """Carpeta de salida del grafo de conocimiento del usuario
    (~/.atlasgeo/graphify/graphify-out).

    Vive dentro de graphify_dir() junto a los installs de cada cliente LLM.
    """
    return graphify_dir() / "graphify-out"


def atlasgeo_config_path() -> Path:
    """Ruta del archivo de configuración/credenciales del usuario."""
    return user_home() / "atlasgeo_config.json"


def logs_dir() -> Path:
    return user_home() / "logs"


def gateway_dir() -> Path:
    """Estado runtime del gateway compartido (~/.atlasgeo/gateway/): lock file
    del daemon (pid/puerto/hora de arranque). No versionado, se crea bajo
    demanda (no está en PROFILE_SUBDIRS porque solo existe mientras el daemon
    corre)."""
    return user_home() / "gateway"


def gateway_lock_path() -> Path:
    """Lock file informativo del daemon del gateway (pid, puerto, hora de
    arranque). Ver atlasgeo_ai/gateway/daemon.py."""
    return gateway_dir() / "daemon.json"


def lidar_dir() -> Path:
    """Runtime de LiDAR (~/.atlasgeo/lidar/), se crea bajo demanda (no versionado):
    `models/` guarda los modelos de clasificación ML entrenados. Las nubes/MDT no
    viven aquí: la vista previa va a la carpeta temporal (ver `lidar_staging_dir`)."""
    return user_home() / "lidar"


def lidar_models_dir() -> Path:
    return lidar_dir() / "models"


def lidar_staging_dir() -> Path:
    """Vista previa de LiDAR (resultados aún no guardados). Es TEMPORAL: vive en la
    carpeta temporal del sistema, no en el perfil; el usuario decide guardar (en su
    workspace) o descargar. Se limpia al arrancar la WebUI."""
    import tempfile

    return Path(tempfile.gettempdir()) / "atlasgeo_lidar_staging"


def envi_bridge_dir() -> Path:
    """Buzon del puente con ENVI (~/.atlasgeo/envi_bridge/): la extension "AtlasGeo Bridge" anuncia aqui que ENVI
    esta escuchando (`bridge.json` + `heartbeat`) y atiende los pedidos de `box/`. Runtime, no versionado."""
    return user_home() / "envi_bridge"


def biblioteca_dir() -> Path:
    """Biblioteca global (~/.atlasgeo/biblioteca/): `registro.json` con las carpetas que registra el usuario
    y un catalogo escaneado por carpeta (`<slug>.json`). Los datos NO se copian: viven en sus carpetas."""
    return user_home() / "biblioteca"


def workflows_dir() -> Path:
    """Registro de workflows (~/.atlasgeo/workflows/registro.json): recetas de procesamiento (Batch Process de
    Metashape, modelos de QGIS...) que el usuario registra; el archivo sigue en su lugar (no se copia)."""
    return user_home() / "workflows"


def metashape_dir() -> Path:
    """Runtime de Metashape (~/.atlasgeo/metashape/): catalogo de la API por version, indice de jobs y
    pedidos headless (`requests/`). No versionado."""
    return user_home() / "metashape"


def metashape_bridge_dir() -> Path:
    """Buzon del puente con Metashape (~/.atlasgeo/metashape_bridge/): el script AtlasGeo Bridge de tu Metashape
    anuncia aqui que esta escuchando (`bridge.json` + `heartbeat`) y atiende los pedidos de `box/`."""
    return user_home() / "metashape_bridge"


def workspace_dir() -> Path:
    return user_home() / "workspace"


def generated_scripts_dir() -> Path:
    return user_home() / "generated_scripts"


def tool_test_data_dir() -> Path:
    """Copias temporales de capas de una base registrada para probar una tool (~/.atlasgeo/tools/_test_data/): se
    borran al terminar la prueba. El registro de tools salta las carpetas que empiezan por '_'."""
    return user_home() / "tools" / "_test_data"


def tools_dir(server: str) -> Path:
    """Tools reutilizables de un programa (~/.atlasgeo/tools/<servidor>/): las carga el grupo AtlasGeo-AI de su toolbox."""
    return user_home() / "tools" / server


def human_size(size: float) -> str:
    """Tamano legible (B/KB/MB/GB). Unica implementacion (projects, reportes)."""
    size = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def user_skills_dir() -> Path:
    return user_home() / "skills"


def brain_learning_dir() -> Path:
    """Cerebro de aprendizaje del usuario (~/.atlasgeo/brain_learning/)."""
    return user_home() / "brain_learning"


def binarios_dir() -> Path:
    """Carpeta de binarios descargados del sistema (~/.atlasgeo/binarios/).

    Aquí se guarda mod_spatialite (extensión SpatiaLite para SQLite) que el
    motor de persistencia carga con conn.load_extension() de forma transparente.
    """
    return user_home() / "binarios"


def builtin_mcps_dir() -> Path:
    """MCPs de fábrica incluidos en el paquete (código inmutable)."""
    return repo_root() / "atlasgeo_ai" / "builtin_mcps"


def builtin_skills_dir() -> Path:
    """Skills de fábrica incluidos en el paquete (código inmutable)."""
    return repo_root() / "atlasgeo_ai" / "builtin_skills"


def is_development_repo() -> bool:
    """True si AtlasGeo corre desde un repo de desarrollo (con .git / pyproject.toml).

    Con `uv tool install` el paquete queda en site-packages y repo_root() apunta
    a esa carpeta (sin .git ni pyproject.toml): no hay repo que versionar, por lo
    que la bóveda y el cerebro BASE no deben escribirse dentro del paquete.
    """
    root = repo_root()
    return (root / ".git").is_dir() or (root / "pyproject.toml").is_file()


def obsidian_vault_dir() -> Path:
    """Bóveda de notas del gateway: atlasgeo_config.json (vault_path) -> cerebro de APRENDIZAJE del perfil.
    Nunca dentro del repo: el proyecto se compila y se distribuye sin carpetas runtime."""
    try:
        from atlasgeo_ai.tools.config_store import AtlasConfig

        vp = AtlasConfig().get_obsidian().get("vault_path")
        if vp:
            return Path(vp).expanduser().resolve()
    except Exception:  # noqa: BLE001
        pass
    return brain_learning_dir()


def builtin_knowledge_dir() -> Path:
    """Archivos auxiliares del cerebro BASE (el conocimiento en sí es el grafo atlasgeo_ai/brain_base/*.jsonl).

    Viven en el perfil (~/.atlasgeo/brain_base_dev), NUNCA en el repo ni dentro del paquete: el proyecto se compila y
    se distribuye sin carpetas de datos.
    """
    return user_home() / "brain_base_dev"


def ensure_user_environment() -> dict[str, Any]:
    """Crea la estructura del perfil de usuario si aún no existe (idempotente).

    Devuelve un reporte con la raíz del perfil, las rutas aseguradas y un
    listado de lo que se creó realmente (carpetas/archivos nuevos).
    """
    root = user_home()
    created_dirs: list[str] = []
    created_files: list[str] = []
    ensured: dict[str, str] = {}

    if not root.exists():
        root.mkdir(parents=True, exist_ok=True)
        created_dirs.append(str(root))
    ensured["profile"] = str(root)

    for name, _desc in PROFILE_SUBDIRS:
        path = root / name
        if not path.exists():
            path.mkdir(parents=True, exist_ok=True)
            created_dirs.append(str(path))
        ensured[name] = str(path)

    # graphify: subcarpeta del grafo + migración del layout antiguo.
    old_out = root / "graphify-out"
    new_out = graphify_out_dir()
    if not new_out.exists():
        if old_out.exists():
            new_out.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(old_out), str(new_out))
            created_dirs.append(str(new_out))
        else:
            new_out.mkdir(parents=True, exist_ok=True)
            created_dirs.append(str(new_out))
    ensured["graphify/graphify-out"] = str(new_out)

    # .graphifyignore: rastrear solo los scripts, MCPs y skills del usuario.
    gi_path = root / ".graphifyignore"
    if not gi_path.exists():
        gi_path.write_text(
            "# AtlasGeo AI: el grafo de graphify solo indexa el conocimiento del usuario.\n"
            "# Se ignora todo el resto del perfil (~/.atlasgeo).\n"
            "/*\n"
            "!generated_scripts/\n"
            "!mcps/\n"
            "!skills/\n",
            encoding="utf-8",
        )
        created_files.append(str(gi_path))
    ensured[".graphifyignore"] = str(gi_path)

    # Subcarpetas del cerebro de aprendizaje (scripts validados, memoria, docs).
    for sub in ("scripts", "memoria", "docs"):
        path = root / "brain_learning" / sub
        if not path.exists():
            path.mkdir(parents=True, exist_ok=True)
            created_dirs.append(str(path))
        ensured[f"brain_learning/{sub}"] = str(path)

    for fname in PROFILE_FILES:
        path = root / fname
        if not path.exists():
            # JSON valido desde el inicio: un archivo vacio lo leia el cargador como "corrupto".
            path.write_text("{}\n", encoding="utf-8")
            created_files.append(str(path))
        ensured[fname] = str(path)

    return {
        "profile_dir": str(root),
        "ensured": ensured,
        "created_dirs": created_dirs,
        "created_files": created_files,
    }
