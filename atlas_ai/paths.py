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
    ("graphify-out", "Grafo de conocimiento del usuario (runtime, externo al repo)"),
    ("binarios", "Binarios descargados del sistema (mod_spatialite, etc.)"),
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


def graphify_out_dir() -> Path:
    """Carpeta de salida del grafo de conocimiento del usuario (~/.atlasai/graphify-out).

    Vive en el perfil (runtime, externo al repo) porque con `uv tool install`
    Atlas queda como un solo .exe y no hay repo que indexar. El repo tiene un
    graphify-out/ de desarrollo; el grafo real del usuario se genera aquí.
    """
    return user_home() / "graphify-out"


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


def workspace_dir() -> Path:
    return user_home() / "workspace"


def generated_scripts_dir() -> Path:
    return user_home() / "generated_scripts"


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


def builtin_knowledge_dir() -> Path:
    """Cerebro BASE: conocimiento del desarrollador (código inmutable)."""
    return repo_root() / "atlas_ai" / "builtin_knowledge"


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
