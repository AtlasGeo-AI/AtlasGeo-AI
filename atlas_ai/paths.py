# ==============================================================================
# SCRIPT_ID: atlas_ai_paths
# DESCRIPTION: Gestor de rutas multiplataforma (Fase 1). Resuelve dinámicamente
#   las rutas del perfil de usuario con pathlib.Path.home() (multiplataforma:
#   Windows, Linux y macOS). Separa de forma estricta el código fuente inmutable
#   (dentro del paquete atlas_ai/) de los datos dinámicos y privados del usuario
#   que viven en ~/.atlasai (o %USERPROFILE%\.atlasai en Windows).
# INPUTS: {"ATLAS_AI_HOME (opcional)": "str override de la raíz del perfil"}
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
PROFILE_DIR_NAME = ".atlasai"

# Override opcional (tests, instalaciones portable, CI).
ENV_ATLAS_HOME = "ATLAS_AI_HOME"

# Subcarpetas del perfil de usuario y su propósito.
PROFILE_SUBDIRS: tuple[tuple[str, str], ...] = (
    ("logs", "Historial de ejecuciones y errores del sistema"),
    ("workspace", "Área de trabajo del usuario (proyectos y catálogos)"),
    ("generated_scripts", "Scripts autogenerados y validados por el agente"),
    ("mcps", "Servidores MCP de terceros descargados por el usuario"),
    ("skills", "Habilidades y prompts personalizados del usuario"),
    ("brain_learning", "Cerebro de aprendizaje: scripts validados, memoria y docs del usuario"),
    ("graphify", "Grafo de conocimiento y skills de graphify (runtime, externo al repo)"),
    ("binarios", "Binarios descargados del sistema (mod_spatialite, etc.)"),
    ("reports", "Reportes PDF/HTML generados por el agente (Fase 3 - producto derivado)"),
)

# Archivos de perfil que no son carpetas.
PROFILE_FILES: tuple[str, ...] = ("atlas_config.json",)


def user_home() -> Path:
    """Raíz del perfil del usuario: Path.home()/.atlasai (multiplataforma)."""
    override = os.getenv(ENV_ATLAS_HOME, "").strip()
    if override:
        root = Path(override).expanduser()
    else:
        root = Path.home() / PROFILE_DIR_NAME
    return root.resolve()


def repo_root() -> Path:
    """Raíz del repositorio AtlasAI (código fuente inmutable)."""
    return Path(__file__).resolve().parent.parent


def graphify_dir() -> Path:
    """Raíz de graphify en el perfil (~/.atlasai/graphify).

    Contiene el grafo (graphify-out/), los skills por cliente LLM instalados con
    `graphify install --project` (.claude/, .opencode/, .agents/, ...) y los
    archivos siempre-activos (CLAUDE.md, AGENTS.md) al mismo nivel.
    Vive en el perfil (runtime, externo al repo) porque con `uv tool install`
    Atlas queda como un solo .exe y no hay repo que indexar.
    """
    return user_home() / "graphify"


def graphify_out_dir() -> Path:
    """Carpeta de salida del grafo de conocimiento del usuario
    (~/.atlasai/graphify/graphify-out).

    Vive dentro de graphify_dir() junto a los installs de cada cliente LLM.
    """
    return graphify_dir() / "graphify-out"


def profile_path() -> Path:
    r"""Raíz del perfil de usuario (~/.atlasai o %USERPROFILE%\.atlasai)."""
    return user_home()


def profile_subdirs() -> dict[str, Path]:
    """Devuelve las subcarpetas del perfil como {nombre: ruta}."""
    root = user_home()
    return {name: root / name for name, _ in PROFILE_SUBDIRS}


def atlas_config_path() -> Path:
    """Ruta del archivo de configuración/credenciales del usuario."""
    return user_home() / "atlas_config.json"


def logs_dir() -> Path:
    return user_home() / "logs"


def gateway_dir() -> Path:
    """Estado runtime del gateway compartido (~/.atlasai/gateway/): lock file
    del daemon (pid/puerto/hora de arranque). No versionado, se crea bajo
    demanda (no está en PROFILE_SUBDIRS porque solo existe mientras el daemon
    corre)."""
    return user_home() / "gateway"


def gateway_lock_path() -> Path:
    """Lock file informativo del daemon del gateway (pid, puerto, hora de
    arranque). Ver atlas_ai/gateway/daemon.py."""
    return gateway_dir() / "daemon.json"


def lidar_dir() -> Path:
    """Runtime de LiDAR (~/.atlasai/lidar/), se crea bajo demanda (no versionado):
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

    return Path(tempfile.gettempdir()) / "atlasai_lidar_staging"


def workspace_dir() -> Path:
    return user_home() / "workspace"


def generated_scripts_dir() -> Path:
    return user_home() / "generated_scripts"


def reports_dir() -> Path:
    """Reportes PDF/HTML generados por el motor de reportes (~/.atlasai/reports/).

    Producto derivado (REGLA 3.2): nunca se sobrescriben datos originales, todo
    reporte generado por atlas_ai.reporting.ReportBuilder vive aquí.
    """
    return user_home() / "reports"


def human_size(size: float) -> str:
    """Tamano legible (B/KB/MB/GB). Unica implementacion (projects, reportes)."""
    size = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def user_mcps_dir() -> Path:
    return user_home() / "mcps"


def user_skills_dir() -> Path:
    return user_home() / "skills"


def brain_learning_dir() -> Path:
    """Cerebro de aprendizaje del usuario (~/.atlasai/brain_learning/)."""
    return user_home() / "brain_learning"


def binarios_dir() -> Path:
    """Carpeta de binarios descargados del sistema (~/.atlasai/binarios/).

    Aquí se guarda mod_spatialite (extensión SpatiaLite para SQLite) que el
    motor de persistencia carga con conn.load_extension() de forma transparente.
    """
    return user_home() / "binarios"


def builtin_mcps_dir() -> Path:
    """MCPs de fábrica incluidos en el paquete (código inmutable)."""
    return repo_root() / "atlas_ai" / "builtin_mcps"


def builtin_skills_dir() -> Path:
    """Skills de fábrica incluidos en el paquete (código inmutable)."""
    return repo_root() / "atlas_ai" / "builtin_skills"


def is_development_repo() -> bool:
    """True si Atlas corre desde un repo de desarrollo (con .git / pyproject.toml).

    Con `uv tool install` el paquete queda en site-packages y repo_root() apunta
    a esa carpeta (sin .git ni pyproject.toml): no hay repo que versionar, por lo
    que la bóveda y el cerebro BASE no deben escribirse dentro del paquete.
    """
    root = repo_root()
    return (root / ".git").is_dir() or (root / "pyproject.toml").is_file()


def obsidian_vault_dir() -> Path:
    """Bóveda de Obsidian: prioridad atlas_config.json (vault_path) ->
    repo/obsidian (desarrollo) o ~/.atlasai/obsidian (distribuido)."""
    try:
        from atlas_ai.tools.config_store import AtlasConfig

        vp = AtlasConfig().get_obsidian().get("vault_path")
        if vp:
            return Path(vp).expanduser().resolve()
    except Exception:  # noqa: BLE001
        pass
    if is_development_repo():
        return repo_root() / "obsidian"
    return brain_learning_dir()


def embedded_brain_dir() -> Path:
    """Cerebro BASE incrustado en el wheel (producción, SOLO LECTURA).

    Con `uv build` el conocimiento de obsidian/AtlasAI se empaqueta dentro del
    paquete (atlas_ai/obsidian/AtlasAI) mediante el build hook de hatch. En
    runtime se resuelve con importlib.resources para leerlo desde site-packages
    (los wheels se instalan descomprimidos, así que devuelve un Path real).
    """
    try:
        from importlib.resources import files

        return Path(files("atlas_ai").joinpath("obsidian", "AtlasAI"))
    except Exception:  # noqa: BLE001
        return repo_root() / "atlas_ai" / "obsidian" / "AtlasAI"


def builtin_knowledge_dir() -> Path:
    """Cerebro BASE: conocimiento del desarrollador.

    En desarrollo es la bóveda Obsidian del repo (obsidian/AtlasAI, escribible).
    En producción (sin repo, paquete instalado) es el cerebro INCRUSTADO en el
    wheel (solo lectura). El cerebro BASE es del desarrollador: NO sigue a
    vault_path del config (esa es la bóveda del usuario para el gateway).
    """
    if is_development_repo():
        return repo_root() / "obsidian" / "AtlasAI"
    return embedded_brain_dir()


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
            "# AtlasAI: el grafo de graphify solo indexa el conocimiento del usuario.\n"
            "# Se ignora todo el resto del perfil (~/.atlasai).\n"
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
            path.touch(exist_ok=True)
            created_files.append(str(path))
        ensured[fname] = str(path)

    return {
        "profile_dir": str(root),
        "ensured": ensured,
        "created_dirs": created_dirs,
        "created_files": created_files,
    }
