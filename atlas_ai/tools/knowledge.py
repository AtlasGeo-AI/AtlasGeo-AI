# ==============================================================================
# SCRIPT_ID: cli_knowledge
# DESCRIPTION: Gestion de los DOS cerebros de AtlasAI (Fase 2).
#   Cerebro BASE  -> atlas_ai/builtin_knowledge/ (conocimiento del desarrollador,
#                    versionado en el repo).
#   Cerebro APRENDIZAJE -> ~/.atlasai/brain_learning/ (conocimiento del usuario,
#                    NO versionado).
#   MODO DESARROLLO (default): todo lo que el agente valida en el sandbox se
#     guarda en el cerebro BASE (asi se entrena el conocimiento versionado).
#   MODO PRODUCCION: el cerebro BASE es SOLO LECTURA (no guarda nada); todo lo
#     aprendido se guarda en el cerebro de APRENDIZAJE.
#   `export`/`import` mueven el cerebro BASE entrenado entre entornos.
# INPUTS: {"script_id": "str", "path": "str", "metadata": "dict"}
# OUTPUTS: {"dict": "reporte de cerebros / script guardado"}
# DEPENDENCIES: [shutil, json, zipfile, paths, config_store]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import json
import os
import re
import shutil
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from atlas_ai.paths import brain_learning_dir, builtin_knowledge_dir
from atlas_ai.tools.config_store import AtlasConfig

# Subcarpetas del cerebro de aprendizaje y su propósito.
LEARNING_SUBDIRS: tuple[tuple[str, str], ...] = (
    ("scripts", "Scripts validados en el sandbox y promovidos por el LLM"),
    ("memoria", "Lecciones aprendidas, errores frecuentes y reglas del usuario"),
    ("docs", "Documentos ingeridos (MarkItDown) y síntesis de conocimiento"),
)

# Subcarpetas del cerebro BASE (conocimiento del desarrollador).
BASE_SUBDIRS: tuple[tuple[str, str], ...] = (
    ("scripts", "Scripts validados en desarrollo y versionados"),
    ("memoria", "Lecciones aprendidas y errores frecuentes del desarrollador"),
    ("docs", "Documentos de referencia y normas"),
)


def brain_base_dir() -> Path:
    """Cerebro BASE: conocimiento del desarrollador (versionado en el repo)."""
    return builtin_knowledge_dir()


# ---------------------------------------------------------------------------
# Modo (development | production)
# ---------------------------------------------------------------------------

def get_mode() -> str:
    """Modo de guardado: 'development' (default) o 'production'.

    Prioridad: env ATLAS_AI_MODE > atlas_config.json brains.mode > 'development'.
    - development: lo aprendido se guarda en el cerebro BASE (se entrena).
    - production : el cerebro BASE es solo lectura; todo va al APRENDIZAJE.
    """
    env = os.getenv("ATLAS_AI_MODE", "").strip().lower()
    if env in ("prod", "production"):
        return "production"
    if env in ("dev", "development"):
        return "development"
    try:
        cfg = AtlasConfig().load()
        return str(cfg.get("brains", {}).get("mode", "development"))
    except Exception:  # noqa: BLE001
        return "development"


def set_mode(mode: str) -> dict[str, Any]:
    """Define el modo de guardado ('development' | 'production')."""
    mode = mode.strip().lower()
    if mode in ("prod", "production"):
        mode = "production"
    elif mode in ("dev", "development"):
        mode = "development"
    else:
        return {"estado": "modo_invalido", "valido": ["development", "production"]}
    cfg = AtlasConfig()
    data = cfg.load()
    data.setdefault("brains", {"base": "", "learning": ""})
    data["brains"]["mode"] = mode
    data["brains"]["base"] = str(brain_base_dir())
    data["brains"]["learning"] = str(brain_learning_dir())
    cfg.save(data)
    return {"estado": "modo_guardado", "modo": mode}


def writable_brain() -> str:
    """Cerebro de escritura según el modo: development->base, production->learning."""
    return "base" if get_mode() == "development" else "learning"


def learning_enabled() -> bool:
    """Compat: en production el aprendizaje SIEMPRE está activo. En development
    se guarda en el BASE (el aprendizaje no aplica)."""
    return get_mode() == "production"


def set_learning_enabled(enabled: bool) -> dict[str, Any]:
    """Compat: delegamos en el modo (dev = guarda en base, prod = guarda en learning)."""
    if enabled:
        return set_mode("production")
    return set_mode("development")


# ---------------------------------------------------------------------------
# Estructura
# ---------------------------------------------------------------------------

def _brain_subdirs(brain: str) -> dict[str, Path]:
    root = brain_base_dir() if brain == "base" else brain_learning_dir()
    subs = BASE_SUBDIRS if brain == "base" else LEARNING_SUBDIRS
    return {n: root / n for n, _ in subs}


def _brain_scripts_dir(brain: str) -> Path:
    return _brain_subdirs(brain)["scripts"]


def _brain_index(brain: str) -> Path:
    return _brain_subdirs(brain)["scripts"] / "_indice_scripts.json"


def ensure_brains() -> dict[str, Any]:
    """Asegura la estructura de ambos cerebros. Devuelve un reporte."""
    created: list[str] = []
    for brain, root in (("base", brain_base_dir()), ("learning", brain_learning_dir())):
        if not root.exists():
            root.mkdir(parents=True, exist_ok=True)
            created.append(str(root))
        subs = BASE_SUBDIRS if brain == "base" else LEARNING_SUBDIRS
        for name, _desc in subs:
            path = root / name
            if not path.exists():
                path.mkdir(parents=True, exist_ok=True)
                created.append(str(path))
    return {
        "base": {"dir": str(brain_base_dir()), "tipo": "conocimiento_desarrollador", "versionado": True},
        "learning": {"dir": str(brain_learning_dir()), "tipo": "aprendizaje_usuario", "versionado": False},
        "base_subdirs": {n: str(brain_base_dir() / n) for n, _ in BASE_SUBDIRS},
        "learning_subdirs": {n: str(brain_learning_dir() / n) for n, _ in LEARNING_SUBDIRS},
        "modo": get_mode(),
        "created": created,
    }


def _safe_id(script_id: str) -> str:
    return re.sub(r"[^\w\-]", "_", script_id.strip().lower()) or "script"


def _save_script(brain: str, script_id: str, src: Path, metadata: dict[str, Any] | None) -> dict[str, Any]:
    """Copia el script al cerebro indicado y lo registra en su índice."""
    ensure_brains()
    safe_id = _safe_id(script_id)
    dest_dir = _brain_scripts_dir(brain)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{safe_id}.py"
    if src.exists():
        shutil.copy2(src, dest)
    meta = dict(metadata or {})
    meta.setdefault("script_id", safe_id)
    meta.setdefault("origen", str(src))
    meta.setdefault("guardado_en", brain)
    meta.setdefault("guardado", datetime.now().isoformat(timespec="seconds"))
    index = _register_script_index(brain, safe_id, str(dest), meta)
    return {"estado": "guardado", "cerebro": brain, "script_id": safe_id, "destino": str(dest), "indice": index}


def promote_script(
    script_id: str,
    path: str | Path,
    metadata: dict[str, Any] | None = None,
    *,
    yes: bool = False,
) -> dict[str, Any]:
    """Guarda un script validado en el cerebro de escritura según el modo.

    development -> cerebro BASE (se entrena el conocimiento versionado).
    production  -> cerebro APRENDIZAJE (el BASE es solo lectura).
    """
    src = Path(path)
    if not src.exists():
        return {"estado": "no_encontrado", "path": str(src)}
    brain = writable_brain()
    return _save_script(brain, script_id, src, metadata)


def register_validated(
    script_id: str,
    path: str | Path,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Registra un script ya validado en el cerebro de escritura según el modo.

    En development se copia al cerebro BASE; en production al APRENDIZAJE.
    """
    src = Path(path)
    if not src.exists():
        return {"estado": "no_encontrado", "path": str(src)}
    brain = writable_brain()
    return _save_script(brain, script_id, src, metadata)


def _register_script_index(brain: str, script_id: str, path: str, meta: dict[str, Any]) -> str:
    """Registra la ficha del script en el índice del cerebro indicado."""
    index_path = _brain_index(brain)
    data: dict[str, Any] = {}
    if index_path.exists():
        try:
            data = json.loads(index_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            data = {}
    data[script_id] = meta
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return str(index_path)


def list_scripts(brain: str | None = None) -> dict[str, dict[str, Any]]:
    """Lista los scripts del cerebro indicado (default: el de escritura)."""
    brain = brain or writable_brain()
    index_path = _brain_index(brain)
    if not index_path.exists():
        return {}
    try:
        data = json.loads(index_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def list_learning_scripts() -> dict[str, dict[str, Any]]:
    """Compat: scripts del cerebro de APRENDIZAJE."""
    return list_scripts("learning")


# ---------------------------------------------------------------------------
# Config / export / import
# ---------------------------------------------------------------------------

def config_brains() -> dict[str, Any]:
    """Persiste las rutas y el modo de ambos cerebros en atlas_config.json."""
    cfg = AtlasConfig()
    data = cfg.load()
    data["brains"] = {
        "base": str(brain_base_dir()),
        "learning": str(brain_learning_dir()),
        "mode": get_mode(),
    }
    cfg.save(data)
    return data["brains"]


def export_brain(dest: str | Path) -> dict[str, Any]:
    """Exporta el cerebro BASE entrenado (el que se 'sube' a producción).

    En development es donde se guarda lo aprendido, así que es el que se
    empaqueta para desplegar. Si `dest` termina en .zip se crea un zip; si es
    una carpeta, se copian los archivos tal cual.
    """
    base = brain_base_dir()
    if not base.exists() or not any(base.rglob("*")):
        return {"estado": "vacio", "dir": str(base)}

    dest = Path(dest).expanduser()
    if dest.suffix.lower() != ".zip":
        dest = dest / "brain_base.zip"
    dest.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in base.rglob("*"):
            if path.is_file():
                zf.write(path, arcname=path.relative_to(base))

    return {"estado": "exportado", "destino": str(dest), "archivos": sum(1 for _ in base.rglob("*") if _.is_file())}


def import_brain(src: str | Path) -> dict[str, Any]:
    """Importa un cerebro BASE entrenado (.zip) a este entorno.

    Fusiona sobre lo existente en atlas_ai/builtin_knowledge/ sin borrar nada.
    En producción ese BASE queda como base de solo lectura.
    """
    src = Path(src).expanduser()
    if not src.exists():
        return {"estado": "no_encontrado", "path": str(src)}
    if not zipfile.is_zipfile(src):
        return {"estado": "no_zip", "path": str(src)}

    ensure_brains()
    base = brain_base_dir()
    imported = 0
    with zipfile.ZipFile(src) as zf:
        for member in zf.namelist():
            name = Path(member)
            if name.suffix in ("", ".md", ".json", ".py", ".txt") and not member.endswith("/"):
                target = base / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(member))
                imported += 1
    return {"estado": "importado", "origen": str(src), "archivos": imported}


def status() -> dict[str, Any]:
    """Estado de ambos cerebros + modo + cerebro de escritura."""
    def _count(path: Path) -> int:
        if not path.exists():
            return 0
        return sum(1 for p in path.rglob("*") if p.is_file())
    base = brain_base_dir()
    learning = brain_learning_dir()
    mode = get_mode()
    return {
        "modo": mode,
        "escritura": writable_brain(),
        "base": {
            "dir": str(base),
            "existe": base.exists(),
            "archivos": _count(base),
            "tipo": "conocimiento_desarrollador",
            "solo_lectura": mode == "production",
        },
        "learning": {
            "dir": str(learning),
            "existe": learning.exists(),
            "archivos": _count(learning),
            "tipo": "aprendizaje_usuario",
        },
    }


__all__ = [
    "brain_base_dir",
    "ensure_brains",
    "status",
    "promote_script",
    "register_validated",
    "list_scripts",
    "list_learning_scripts",
    "config_brains",
    "learning_enabled",
    "set_learning_enabled",
    "get_mode",
    "set_mode",
    "writable_brain",
    "export_brain",
    "import_brain",
]
