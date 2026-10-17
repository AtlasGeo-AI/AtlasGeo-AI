# ==============================================================================
# SCRIPT_ID: cli_knowledge
# DESCRIPTION: Gestion de los DOS cerebros de AtlasAI (Fase 2).
#   Cerebro BASE  -> obsidian/AtlasAI/ (boveda Obsidian, conocimiento del
#                    desarrollador, versionado en el repo).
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

import contextlib
import json
import os
import re
import shutil
import warnings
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

# Subcarpetas del cerebro BASE (conocimiento del desarrollador). Usan la
# estructura de la bóveda Obsidian (obsidian/AtlasAI).
BASE_SUBDIRS: tuple[tuple[str, str], ...] = (
    ("Scripts", "Scripts validados en desarrollo y versionados"),
    ("Memoria", "Lecciones aprendidas y errores frecuentes del desarrollador"),
    ("Docs", "Documentos de referencia y normas"),
)


def brain_base_dir() -> Path:
    """Cerebro BASE: conocimiento del desarrollador en la bóveda Obsidian
    (obsidian/AtlasAI, versionado en el repo)."""
    return builtin_knowledge_dir()


# ---------------------------------------------------------------------------
# Modo (development | production)
# ---------------------------------------------------------------------------

_legacy_memory_warned = False


def _warn_legacy_memory_env() -> None:
    """La variable `MEMORY` es un nombre demasiado generico para el entorno: avisa una sola vez."""
    global _legacy_memory_warned
    if not _legacy_memory_warned:
        _legacy_memory_warned = True
        warnings.warn("la variable de entorno MEMORY esta obsoleta; usa ATLAS_MEMORY",
                      DeprecationWarning, stacklevel=3)


def get_mode() -> str:
    """Modo de guardado: 'development' (default en repo dev) o 'production' (default distribuido).

    Prioridad: env ATLAS_MEMORY (alias: learning=production; `MEMORY` se acepta pero esta
    obsoleto) > env ATLAS_AI_MODE > atlas_config.json brains.mode > fallback según entorno.
    - development: lo aprendido se guarda en el cerebro BASE (se entrena).
    - production : el cerebro BASE es solo lectura; todo va al APRENDIZAJE.
    """
    from atlas_ai.paths import is_development_repo

    env = os.getenv("ATLAS_MEMORY", "").strip().lower()
    if not env:
        legacy = os.getenv("MEMORY", "").strip().lower()
        if legacy:
            _warn_legacy_memory_env()
            env = legacy
    env = env or os.getenv("ATLAS_AI_MODE", "").strip().lower()
    if env in ("learning", "prod", "production"):
        return "production"
    if env in ("dev", "development"):
        return "development"
    try:
        cfg = AtlasConfig().load()
        mode = str(cfg.get("brains", {}).get("mode", ""))
        if mode in ("learning", "prod", "production"):
            return "production"
        if mode in ("dev", "development"):
            return "development"
    except Exception:  # noqa: BLE001
        pass
    return "development" if is_development_repo() else "production"


def _base_config_marker() -> str:
    """Valor de brains.base a persistir: ruta real (dev) o marcador 'builtin' (prod)."""
    if get_mode() == "production":
        return "builtin"
    return str(brain_base_dir())


def set_mode(mode: str) -> dict[str, Any]:
    """Define el modo de guardado ('development' | 'production')."""
    mode = mode.strip().lower()
    if mode in ("prod", "production", "learning"):
        mode = "production"
    elif mode in ("dev", "development"):
        mode = "development"
    else:
        return {"estado": "modo_invalido", "valido": ["development", "production"]}
    cfg = AtlasConfig()
    data = cfg.load()
    data.setdefault("brains", {"base": "", "learning": ""})
    data["brains"]["mode"] = mode
    data["brains"]["base"] = _base_config_marker()
    data["brains"]["learning"] = str(brain_learning_dir())
    cfg.save(data)
    return {"estado": "modo_guardado", "modo": mode}


def writable_brain() -> str:
    """Cerebro de escritura según el modo: development->base, production->learning."""
    return "base" if get_mode() == "development" else "learning"


# ---------------------------------------------------------------------------
# Estructura
# ---------------------------------------------------------------------------

def _brain_subdirs(brain: str) -> dict[str, Path]:
    root = brain_base_dir() if brain == "base" else brain_learning_dir()
    subs = BASE_SUBDIRS if brain == "base" else LEARNING_SUBDIRS
    # Claves normalizadas en minusculas ("scripts"): BASE usa nombres con mayuscula en disco
    # ("Scripts") y indexar por el nombre real provocaba KeyError en modo development.
    return {n.lower(): root / n for n, _ in subs}


def _brain_scripts_dir(brain: str) -> Path:
    return _brain_subdirs(brain)["scripts"]


def _brain_index(brain: str) -> Path:
    return _brain_subdirs(brain)["scripts"] / "_indice_scripts.json"


def _ensure_brain_obsidian_config() -> dict[str, Any]:
    """Clona el .obsidian del cerebro BASE al cerebro de APRENDIZAJE.

    El .obsidian (config del cliente Obsidian + plugins) viaja incrustado en el
    paquete (atlas_ai/obsidian/.obsidian) gracias al build hook, o vive en el
    repo en desarrollo (obsidian/.obsidian). Al asegurar el cerebro de
    APRENDIZAJE lo copiamos a ~/.atlasai/brain_learning/.obsidian para que
    Obsidian abra ese cerebro como vault con todos sus plugins.
    """
    target = brain_learning_dir() / ".obsidian"
    if target.exists():
        return {"estado": "ya_existia", "ruta": str(target)}
    source = builtin_knowledge_dir().parent / ".obsidian"
    if not source.is_dir():
        return {"estado": "sin_origen", "origen": str(source)}
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, target)
    return {"estado": "clonado", "ruta": str(target), "origen": str(source)}


def ensure_brains(*, include_base: bool = True) -> dict[str, Any]:
    """Asegura la estructura de ambos cerebros. Devuelve un reporte.

    `include_base=False` (lo usa `atlas-ai init`): NO crea ni escribe el cerebro BASE, aunque el modo sea
    development; una instalacion nunca debe tocar la carpeta de desarrollo.

    En producción el cerebro BASE es el INCRUSTADO en el paquete (solo lectura):
    NO se crea ni se escribe. Solo el cerebro de APRENDIZAJE se asegura.
    """
    created: list[str] = []
    mode = get_mode()
    brains: dict[str, Any] = {}
    for brain, root in (("base", brain_base_dir()), ("learning", brain_learning_dir())):
        subs = BASE_SUBDIRS if brain == "base" else LEARNING_SUBDIRS
        if brain == "base" and (mode == "production" or not include_base):
            brains[brain] = {
                "dir": "builtin (incrustado en el paquete)",
                "tipo": "conocimiento_desarrollador",
                "versionado": True,
                "solo_lectura": True,
            }
            continue
        if not root.exists():
            root.mkdir(parents=True, exist_ok=True)
            created.append(str(root))
        for name, _desc in subs:
            path = root / name
            if not path.exists():
                path.mkdir(parents=True, exist_ok=True)
                created.append(str(path))
        brains[brain] = {
            "dir": str(root),
            "tipo": "conocimiento_desarrollador" if brain == "base" else "aprendizaje_usuario",
            "versionado": brain == "base",
            "solo_lectura": False,
        }

    # Obsidian: clona el .obsidian (plugins) del cerebro BASE al APRENDIZAJE.
    obsidian_cfg = _ensure_brain_obsidian_config()
    return {
        "base": brains["base"],
        "learning": brains["learning"],
        "base_subdirs": {n: str(brain_base_dir() / n) for n, _ in BASE_SUBDIRS},
        "learning_subdirs": {n: str(brain_learning_dir() / n) for n, _ in LEARNING_SUBDIRS},
        "modo": mode,
        "created": created,
        "obsidian": obsidian_cfg,
    }


def _safe_id(script_id: str) -> str:
    return re.sub(r"[^\w\-]", "_", script_id.strip().lower()) or "script"


def _save_script(brain: str, script_id: str, src: Path, metadata: dict[str, Any] | None) -> dict[str, Any]:
    """Copia el script al cerebro indicado y lo registra en su índice."""
    ensure_brains()
    safe_id = _safe_id(script_id)
    dest_dir = _brain_scripts_dir(brain)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{safe_id}{src.suffix if src.suffix.lower() in ('.py', '.js') else '.py'}"
    if src.exists():
        shutil.copy2(src, dest)
    meta = dict(metadata or {})
    meta.setdefault("script_id", safe_id)
    meta.setdefault("origen", str(src))
    meta.setdefault("guardado_en", brain)
    meta.setdefault("guardado", datetime.now().isoformat(timespec="seconds"))
    index = _register_script_index(brain, safe_id, str(dest), meta)
    return {"estado": "guardado", "cerebro": brain, "script_id": safe_id, "destino": str(dest), "indice": index}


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
        except json.JSONDecodeError:
            # No se descarta en silencio: se conserva el original para poder recuperarlo.
            with contextlib.suppress(OSError):
                os.replace(index_path, index_path.with_name(index_path.name + ".corrupt"))
            data = {}
        except OSError:
            data = {}
        if not isinstance(data, dict):
            data = {}
    data[script_id] = meta
    index_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = index_path.with_name(index_path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, index_path)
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


# ---------------------------------------------------------------------------
# Config / export / import
# ---------------------------------------------------------------------------

def config_brains() -> dict[str, Any]:
    """Persiste las rutas y el modo de ambos cerebros en atlas_config.json.

    En producción el cerebro BASE es el incrustado en el paquete (solo lectura):
    se guarda el marcador 'builtin' en vez de una ruta absoluta vacía del perfil.
    """
    cfg = AtlasConfig()
    data = cfg.load()
    data["brains"] = {
        "base": _base_config_marker(),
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
        from atlas_ai.brain import base_root

        graph = base_root()
        if graph.is_dir():  # el grafo del cerebro BASE viaja bajo graph/
            for path in graph.glob("*.jsonl"):
                zf.write(path, arcname=Path("graph") / path.name)
        for path in base.rglob("*"):
            # Logs es linaje runtime (bitacora de ejecuciones), no conocimiento
            # del cerebro: se excluye del paquete del cerebro BASE.
            if path.is_file() and not path.relative_to(base).parts[0].startswith("Logs"):
                zf.write(path, arcname=path.relative_to(base))

    return {"estado": "exportado", "destino": str(dest), "archivos": sum(1 for _ in base.rglob("*") if _.is_file())}


_IMPORT_MAX_MEMBER = 100 * 1024 * 1024
_IMPORT_MAX_TOTAL = 1024 * 1024 * 1024


def import_brain(src: str | Path) -> dict[str, Any]:
    """Importa un cerebro BASE entrenado (.zip) a este entorno.

    Fusiona sobre lo existente en obsidian/AtlasAI/ sin borrar nada.
    En producción ese BASE queda como base de solo lectura.
    """
    src = Path(src).expanduser()
    if not src.exists():
        return {"estado": "no_encontrado", "path": str(src)}
    if not zipfile.is_zipfile(src):
        return {"estado": "no_zip", "path": str(src)}

    ensure_brains()
    base = brain_base_dir()
    base_resolved = base.resolve()
    imported = 0
    rejected: list[str] = []
    total = 0
    with zipfile.ZipFile(src) as zf:
        from atlas_ai.brain import base_root

        for info in zf.infolist():
            member = info.filename
            if member.endswith("/"):
                continue
            # Anti zip-slip: nada de rutas absolutas, unidades ni componentes "..".
            posix = member.replace("\\", "/")
            name = Path(posix)
            if (
                posix.startswith("/")
                or name.is_absolute()
                or name.drive
                or ".." in posix.split("/")
            ):
                rejected.append(member)
                continue
            total += info.file_size
            if info.file_size > _IMPORT_MAX_MEMBER or total > _IMPORT_MAX_TOTAL:
                rejected.append(member)
                continue
            if name.parts and name.parts[0] == "graph" and name.suffix == ".jsonl":
                target = base_root() / name.name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(member))
                imported += 1
                continue
            if name.suffix in ("", ".md", ".json", ".py", ".txt"):
                target = (base / name).resolve()
                if not target.is_relative_to(base_resolved):
                    rejected.append(member)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(member))
                imported += 1
    if rejected:
        return {"estado": "importado", "origen": str(src), "archivos": imported,
                "rechazados": rejected[:20], "aviso": f"{len(rejected)} miembro(s) rechazado(s) por ruta insegura o tamaño"}
    return {"estado": "importado", "origen": str(src), "archivos": imported}


def drop_legacy_external_notes() -> list[str]:
    """Quita de la config la clave `external_notes` (fuente "conectar notas", retirada) y devuelve
    las rutas que tenia para que el usuario pueda importarlas con `brains import-obsidian`."""
    cfg = AtlasConfig()
    data = cfg.load()
    legacy = [str(p) for p in data.get("external_notes") or []]
    if "external_notes" in data:
        data.pop("external_notes", None)
        cfg.save(data)
    return legacy


def status() -> dict[str, Any]:
    """Estado de ambos cerebros + modo + cerebro de escritura."""
    def _count(path: Path) -> int:
        if not path.exists():
            return 0
        return sum(1 for p in path.rglob("*") if p.is_file())
    base = brain_base_dir()
    learning = brain_learning_dir()
    mode = get_mode()
    base_dir = "builtin (incrustado en el paquete)" if mode == "production" else str(base)
    graph: dict[str, Any] = {}
    try:
        from atlas_ai.brain import get_brain

        st = get_brain().stats()
        graph = {"aprendizaje": st["learning"]["nodes"], "base": st["base"]["nodes"]}
    except Exception:  # noqa: BLE001
        pass
    return {
        "modo": mode,
        "grafo": graph,
        "escritura": writable_brain(),
        "base": {
            "dir": base_dir,
            "existe": base.exists() if mode == "development" else True,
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
    "register_validated",
    "list_scripts",
    "config_brains",
    "get_mode",
    "set_mode",
    "writable_brain",
    "export_brain",
    "import_brain",
]
