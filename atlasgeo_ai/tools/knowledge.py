# ==============================================================================
# SCRIPT_ID: cli_knowledge
# DESCRIPTION: Gestion de los DOS cerebros de AtlasGeo AI (Fase 2).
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
import zipfile
from pathlib import Path
from typing import Any

from atlasgeo_ai.paths import brain_learning_dir, builtin_knowledge_dir
from atlasgeo_ai.tools.config_store import AtlasConfig, atomic_write_text

# Subcarpetas del cerebro de aprendizaje y su propósito.
LEARNING_SUBDIRS: tuple[tuple[str, str], ...] = (
    ("memoria", "Lecciones aprendidas, errores frecuentes y reglas del usuario"),
    ("docs", "Documentos ingeridos (MarkItDown) y síntesis de conocimiento"),
)

# Subcarpetas de los archivos auxiliares del cerebro BASE (en el perfil, no en el repo).
BASE_SUBDIRS: tuple[tuple[str, str], ...] = (
    ("Scripts", "Scripts validados en desarrollo y versionados"),
    ("Memoria", "Lecciones aprendidas y errores frecuentes del desarrollador"),
    ("Docs", "Documentos de referencia y normas"),
)


def brain_base_dir() -> Path:
    """Archivos auxiliares del cerebro BASE (en el perfil, no en el repo). El conocimiento BASE es el grafo
    atlasgeo_ai/brain_base/*.jsonl, que viaja en el paquete."""
    return builtin_knowledge_dir()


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

def _brain_subdirs(brain: str) -> dict[str, Path]:
    root = brain_base_dir() if brain == "base" else brain_learning_dir()
    subs = BASE_SUBDIRS if brain == "base" else LEARNING_SUBDIRS
    # Claves normalizadas en minusculas ("scripts"): BASE usa nombres con mayuscula en disco
    # ("Scripts") y indexar por el nombre real provocaba KeyError.
    return {n.lower(): root / n for n, _ in subs}


def _brain_scripts_dir(brain: str) -> Path:
    return _brain_subdirs(brain)["scripts"]





def ensure_brains() -> dict[str, Any]:
    """Asegura la estructura del cerebro de APRENDIZAJE (el BASE es un grafo versionado en el paquete). Devuelve un reporte."""
    created: list[str] = []
    root = brain_learning_dir()
    if not root.exists():
        root.mkdir(parents=True, exist_ok=True)
        created.append(str(root))
    for name, _desc in LEARNING_SUBDIRS:
        path = root / name
        if not path.exists():
            path.mkdir(parents=True, exist_ok=True)
            created.append(str(path))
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
        "learning_subdirs": {n: str(root / n) for n, _ in LEARNING_SUBDIRS},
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

    base = brain_base_dir()
    graph = base_root()
    graph_files = sorted(graph.glob("*.jsonl")) if graph.is_dir() else []
    files = []
    if base.exists():
        # Logs es linaje runtime (bitacora de ejecuciones), no conocimiento: se excluye.
        files = [p for p in base.rglob("*") if p.is_file() and not p.relative_to(base).parts[0].startswith("Logs")]
    if not graph_files and not files:
        return {"estado": "vacio", "dir": str(graph)}

    dest = Path(dest).expanduser()
    if dest.suffix.lower() != ".zip":
        dest = dest / "brain_base.zip"
    dest.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in graph_files:  # el grafo del cerebro BASE viaja bajo graph/
            zf.write(path, arcname=Path("graph") / path.name)
        for path in files:
            zf.write(path, arcname=path.relative_to(base))

    return {"estado": "exportado", "destino": str(dest), "archivos": len(graph_files) + len(files)}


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

    REEMPLAZA el grafo BASE por el del zip (es como se publica el BASE entrenado en produccion) y agrega sus
    archivos. Antes de tocar nada valida que el grafo solo traiga skills y documentos: si no, no importa nada.
    El grafo se escribe de forma atomica. En una instalación del paquete ese BASE queda de solo lectura.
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
        from atlasgeo_ai.brain import base_root

        graph: dict[str, bytes] = {}
        for info in zf.infolist():
            posix = info.filename.replace("\\", "/")
            if posix.startswith("graph/") and posix.endswith(".jsonl") and posix.count("/") == 1 \
                    and info.file_size <= _IMPORT_MAX_MEMBER:
                graph[Path(posix).name] = zf.read(info)
        for fname, data in graph.items():
            why = _graph_problem(fname, data)
            if why:
                return {"estado": "rechazado", "origen": str(src), "motivo": why}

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
                if name.name in graph:
                    atomic_write_text(base_root() / name.name, graph[name.name].decode("utf-8", errors="replace"),
                                      newline="")   # sin traducir \n a \r\n en Windows
                    imported += 1
                else:
                    rejected.append(member)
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
    """Estado de ambos cerebros (el BASE solo guarda skills y documentos; lo aprendido va a APRENDIZAJE)."""
    learning = brain_learning_dir()
    graph: dict[str, Any] = {}
    try:
        from atlasgeo_ai.brain import get_brain

        st = get_brain().stats()
        graph = {"aprendizaje": st["learning"]["nodes"], "base": st["base"]["nodes"]}
    except Exception:  # noqa: BLE001
        pass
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
    "brain_base_dir",
    "ensure_brains",
    "status",
    "config_brains",
    "base_writable",
    "writable_brain",
    "export_brain",
    "import_brain",
]
