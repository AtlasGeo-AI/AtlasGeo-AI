# ==============================================================================
# SCRIPT_ID: cli_knowledge
# DESCRIPTION: Gestion de los DOS cerebros de AtlasGeo AI.
#   Cerebro BASE  -> grafo atlasgeo_ai/brain_base/*.jsonl (conocimiento del
#                    desarrollador, versionado en el repo).
#   Cerebro APRENDIZAJE -> ~/.atlasgeo/brain_learning/ (conocimiento del usuario,
#                    NO versionado).
#   Todo lo aprendido se guarda en el cerebro de APRENDIZAJE. El BASE solo
#   recibe skills y documentos, de forma explicita y desde un checkout del repo;
#   en una instalacion del paquete es SOLO LECTURA.
#   `export`/`import` mueven el cerebro BASE entrenado entre entornos.
# INPUTS: {"destino": "str zip de export/import"}
# OUTPUTS: {"dict": "reporte de cerebros"}
# DEPENDENCIES: [zipfile, paths, config_store]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import json
import logging
import zipfile
from pathlib import Path
from typing import Any

from atlasgeo_ai.paths import brain_learning_dir
from atlasgeo_ai.tools.config_store import AtlasConfig, atomic_write_text

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Escritura
# ---------------------------------------------------------------------------


def base_writable() -> bool:
    """¿Se puede escribir el cerebro BASE? Solo desde un checkout del código (no en una instalación del paquete).

    No es un modo configurable: el BASE solo recibe skills y documentos y solo de forma explícita
    (`skill sync-brain`, `ingest --base`); todo lo aprendido va al cerebro de aprendizaje."""
    from atlasgeo_ai.paths import is_development_repo

    return is_development_repo()


def writable_brain() -> str:
    """Cerebro donde se guarda lo aprendido: siempre aprendizaje."""
    return "learning"


# ---------------------------------------------------------------------------
# Estructura
# ---------------------------------------------------------------------------

def ensure_brains() -> dict[str, Any]:
    """Asegura la estructura del cerebro de APRENDIZAJE (el BASE es un grafo versionado en el paquete). Devuelve un reporte."""
    created: list[str] = []
    root = brain_learning_dir()
    if not root.exists():
        root.mkdir(parents=True, exist_ok=True)
        created.append(str(root))
    return {
        "base": {
            "dir": "grafo atlasgeo_ai/brain_base (en el paquete)",
            "tipo": "conocimiento_desarrollador",
            "contenido": "skills y documentos",
            "versionado": True,
            "solo_lectura": not base_writable(),
        },
        "learning": {
            "dir": str(root),
            "tipo": "aprendizaje_usuario",
            "versionado": False,
            "solo_lectura": False,
        },
        "created": created,
    }


# ---------------------------------------------------------------------------
# Config / export / import
# ---------------------------------------------------------------------------

def config_brains() -> dict[str, Any]:
    """Persiste las rutas de ambos cerebros en atlasgeo_config.json (el BASE es el grafo incluido en el paquete)."""
    cfg = AtlasConfig()
    data = cfg.load()
    data["brains"] = {"base": "builtin", "learning": str(brain_learning_dir())}
    cfg.save(data)
    return data["brains"]


def export_brain(dest: str | Path) -> dict[str, Any]:
    """Exporta el cerebro BASE (grafo de skills y documentos) a un .zip.

    Si `dest` termina en .zip se crea un zip; si es una carpeta, se crea `brain_base.zip` dentro."""
    from atlasgeo_ai.brain import base_root

    graph = base_root()
    graph_files = sorted(graph.glob("*.jsonl")) if graph.is_dir() else []
    if not graph_files:
        return {"estado": "vacio", "dir": str(graph)}

    dest = Path(dest).expanduser()
    if dest.suffix.lower() != ".zip":
        dest = dest / "brain_base.zip"
    dest.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in graph_files:  # el grafo del cerebro BASE viaja bajo graph/
            zf.write(path, arcname=Path("graph") / path.name)

    return {"estado": "exportado", "destino": str(dest), "archivos": len(graph_files)}


_IMPORT_MAX_MEMBER = 100 * 1024 * 1024
_IMPORT_MAX_TOTAL = 1024 * 1024 * 1024


def _graph_problem(fname: str, data: bytes) -> str | None:
    """Motivo por el que un archivo del grafo del zip no puede ir al BASE (None si es valido).

    El BASE solo guarda skills y documentos (y sus conceptos y secciones): un nodo de otro tipo (leccion, error,
    script...) es conocimiento del usuario y no se publica."""
    from atlasgeo_ai.brain.brain import BASE_TYPES

    for n, line in enumerate(data.decode("utf-8", errors="replace").split("\n"), start=1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            return f"{fname}:{n}: registro ilegible"
        if not isinstance(rec, dict):
            return f"{fname}:{n}: registro que no es un objeto"
        if fname == "nodes.jsonl" and not rec.get("deleted") and not rec.get("patch") \
                and rec.get("type") not in BASE_TYPES:
            return f"{fname}:{n}: nodo de tipo '{rec.get('type')}' (el BASE solo admite {', '.join(sorted(BASE_TYPES))})"
    return None


def import_brain(src: str | Path) -> dict[str, Any]:
    """Importa un cerebro BASE entrenado (.zip, de `atlasgeo brains export`) a este entorno.

    REEMPLAZA el grafo BASE por el del zip (es como se publica el BASE entrenado en produccion). Antes de tocar
    nada valida que el grafo solo traiga skills y documentos: si no, no importa nada. Solo se leen los archivos
    `graph/*.jsonl`; el resto del zip se ignora. El grafo se escribe de forma atomica.
    """
    from atlasgeo_ai.brain import base_root

    src = Path(src).expanduser()
    if not src.exists():
        return {"estado": "no_encontrado", "path": str(src)}
    if not zipfile.is_zipfile(src):
        return {"estado": "no_zip", "path": str(src)}

    graph: dict[str, bytes] = {}
    rejected: list[str] = []
    total = 0
    with zipfile.ZipFile(src) as zf:
        for info in zf.infolist():
            posix = info.filename.replace("\\", "/")
            if not (posix.startswith("graph/") and posix.endswith(".jsonl") and posix.count("/") == 1):
                continue
            total += info.file_size
            if info.file_size > _IMPORT_MAX_MEMBER or total > _IMPORT_MAX_TOTAL:
                rejected.append(info.filename)
                continue
            graph[Path(posix).name] = zf.read(info)
    if not graph:
        return {"estado": "rechazado", "origen": str(src), "motivo": "el zip no trae el grafo (graph/*.jsonl)"}
    for fname, data in graph.items():
        why = _graph_problem(fname, data)
        if why:
            return {"estado": "rechazado", "origen": str(src), "motivo": why}
    for fname, data in graph.items():
        atomic_write_text(base_root() / fname, data.decode("utf-8", errors="replace"),
                          newline="")   # sin traducir \n a \r\n en Windows
    if rejected:
        return {"estado": "importado", "origen": str(src), "archivos": len(graph),
                "rechazados": rejected[:20], "aviso": f"{len(rejected)} archivo(s) del grafo rechazado(s) por tamaño"}
    return {"estado": "importado", "origen": str(src), "archivos": len(graph)}


def drop_legacy_external_notes() -> list[str]:
    """Quita de la config la clave `external_notes` (fuente "conectar notas", retirada) y devuelve
    las rutas que tenia para que el usuario pueda subirlas al cerebro con `atlasgeo ingest <carpeta>`."""
    cfg = AtlasConfig()
    data = cfg.load()
    legacy = [str(p) for p in data.get("external_notes") or []]
    if "external_notes" in data:
        data.pop("external_notes", None)
        cfg.save(data)
    return legacy


def status() -> dict[str, Any]:
    """Estado de ambos cerebros (el BASE solo guarda skills y documentos; lo aprendido va a APRENDIZAJE)."""
    learning = brain_learning_dir()
    graph: dict[str, Any] = {}
    try:
        from atlasgeo_ai.brain import get_brain

        st = get_brain().stats()
        graph = {"aprendizaje": st["learning"]["nodes"], "base": st["base"]["nodes"]}
    except Exception:  # noqa: BLE001
        log.debug("status: fallo no critico ignorado", exc_info=True)
    learning_files = sum(1 for p in learning.rglob("*") if p.is_file()) if learning.exists() else 0
    return {
        "grafo": graph,
        "escritura": writable_brain(),
        "base": {
            "dir": "grafo atlasgeo_ai/brain_base (en el paquete)",
            "tipo": "conocimiento_desarrollador",
            "contenido": "skills y documentos",
            "solo_lectura": not base_writable(),
        },
        "learning": {
            "dir": str(learning),
            "existe": learning.exists(),
            "archivos": learning_files,
            "tipo": "aprendizaje_usuario",
        },
    }


__all__ = [
    "ensure_brains",
    "status",
    "config_brains",
    "base_writable",
    "writable_brain",
    "export_brain",
    "import_brain",
]
