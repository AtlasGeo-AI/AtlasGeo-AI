# ==============================================================================
# SCRIPT_ID: workflows
# DESCRIPTION: Registro de workflows (recetas de procesamiento) independiente de la Biblioteca y de los
#   workspaces: el usuario registra el archivo de su receta (Batch Process de Metashape `.xml`, modelo de QGIS
#   `.model3`) con un alias; el archivo SIGUE en su lugar y se edita en su programa. AtlasGeo guarda el software,
#   los pasos leidos y un hash: si el archivo cambia, lo vuelve a leer y sube la version. Valida orden y
#   dependencias antes de ejecutar, mantiene la ficha `workflow` en el cerebro y registra cada corrida.
# INPUTS: {"archivo": "str ruta del workflow", "nombre": "str alias"}
# OUTPUTS: {"dict": "registro, pasos del workflow"}
# DEPENDENCIES: [tools.config_store, xml.etree]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import hashlib
import json
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from atlasgeo_ai.paths import workflows_dir
from atlasgeo_ai.tools.config_store import atomic_write_text, file_lock, read_json_or_quarantine

WORKFLOW_EXTS = {".xml": "metashape", ".model3": "qgis"}
SOFTWARE = tuple(sorted(set(WORKFLOW_EXTS.values())))
_SNIFF_BYTES = 4096
_NAME_RE = re.compile(r"^[\w .\-()áéíóúñÁÉÍÓÚÑ]{1,60}$")


def workflow_software(path: Path) -> str | None:
    """Software del workflow segun extension y CONTENIDO (un .xml cualquiera no es un workflow)."""
    soft = WORKFLOW_EXTS.get(Path(path).suffix.lower())
    if soft != "metashape":
        return soft
    try:
        with open(path, "rb") as fh:
            head = fh.read(_SNIFF_BYTES).decode("utf-8", "ignore")
    except OSError:
        return None
    return "metashape" if "<batchjobs" in head else None


def registro_path() -> Path:
    return workflows_dir() / "registro.json"


def _load() -> dict[str, Any]:
    path = registro_path()
    if not path.exists():
        return {"workflows": {}}
    data = read_json_or_quarantine(path)
    if not isinstance(data, dict) or not isinstance(data.get("workflows"), dict):
        return {"workflows": {}}
    return data


def _save(data: dict[str, Any]) -> None:
    atomic_write_text(registro_path(), json.dumps(data, ensure_ascii=False, indent=2))


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _param(el: ET.Element) -> Any:
    """Parametro del .xml: texto, o dict si tiene hijos (p. ej. <projection><crs>...</crs>...</projection>)."""
    children = list(el)
    if children:
        return {c.tag: _param(c) for c in children}
    return (el.text or "").strip()


def _metashape_steps(path: Path) -> dict[str, Any]:
    """Pasos de un Batch Process: [{paso, target, params}] en orden + version de Metashape que lo guardo."""
    root = ET.parse(path).getroot()
    steps = [{"paso": job.get("name", ""), "target": job.get("target", "all"),
              "params": {child.tag: _param(child) for child in job}}
             for job in root.findall("job")]
    return {"version_software": root.get("version"), "guarda_proyecto": root.get("save_project") == "true",
            "pasos": steps}


def read_steps(path: Path, software: str) -> dict[str, Any]:
    """Pasos del workflow (Metashape). Otros programas: solo se registra el archivo hasta su adaptador (F2)."""
    try:
        if software == "metashape":
            return _metashape_steps(path)
    except (ET.ParseError, OSError) as exc:
        return {"pasos": [], "error_lectura": f"{type(exc).__name__}: {exc}"[:200]}
    return {"pasos": []}


def add(archivo: str, nombre: str = "") -> dict[str, Any]:
    path = Path(archivo or "").expanduser()
    if not str(archivo or "").strip() or not path.is_file():
        return {"estado": "no_encontrado", "error": f"No existe el archivo: {archivo}"}
    path = path.resolve()
    software = workflow_software(path)
    if software is None:
        return {"estado": "invalida", "error": f"{path.name} no es un workflow reconocido (Batch Process de Metashape "
                                              ".xml o modelo de QGIS .model3)."}
    nombre = (nombre or "").strip() or path.stem
    if not _NAME_RE.match(nombre):
        return {"estado": "invalida", "error": "Alias con caracteres no validos (max. 60)."}
    info = read_steps(path, software)
    with file_lock(registro_path()):
        reg = _load()
        if nombre in reg["workflows"]:
            return {"estado": "duplicado", "error": f"Ya hay un workflow llamado '{nombre}'."}
        if any(Path(w["path"]) == path for w in reg["workflows"].values()):
            return {"estado": "duplicado", "error": f"Ese archivo ya esta registrado ({path})."}
        reg["workflows"][nombre] = {"path": str(path), "software": software, "hash": _digest(path), "version": 1,
                                    "added_at": time.strftime("%Y-%m-%dT%H:%M:%S"), **info}
        _save(reg)
    sync_brain(nombre)
    return {"estado": "ok", "nombre": nombre, "software": software, "pasos": [s["paso"] for s in info["pasos"]],
            "path": str(path)}


def _refresh(nombre: str, item: dict[str, Any]) -> str:
    """Estado del archivo; si cambio, lo vuelve a leer y sube la version (el usuario lo edito en su programa)."""
    path = Path(item["path"])
    if not path.is_file():
        return "no_encontrado"
    digest = _digest(path)
    if digest == item.get("hash"):
        return "ok"
    with file_lock(registro_path()):
        reg = _load()
        current = reg["workflows"].get(nombre)
        if current is None:
            return "no_registrado"
        current.update(hash=digest, version=int(current.get("version", 1)) + 1,
                       modified_at=time.strftime("%Y-%m-%dT%H:%M:%S"), **read_steps(path, current["software"]))
        _save(reg)
        item.update(current)
    sync_brain(nombre)
    return "actualizado"


def listing(software: str | None = None, texto: str = "") -> list[dict[str, Any]]:
    words = [w for w in (texto or "").lower().split() if w]
    out = []
    for nombre, item in sorted(_load()["workflows"].items()):
        if software and item.get("software") != software:
            continue
        estado = _refresh(nombre, item)
        haystack = " ".join([nombre, item["path"], *(s["paso"] for s in item.get("pasos", []))]).lower()
        if words and not all(w in haystack for w in words):
            continue
        out.append({"nombre": nombre, "software": item.get("software"), "path": item["path"], "estado": estado,
                    "version": item.get("version", 1), "pasos": [s["paso"] for s in item.get("pasos", [])]})
    return out


def info(nombre: str) -> dict[str, Any]:
    item = _load()["workflows"].get(nombre)
    if item is None:
        return {"estado": "no_registrado", "error": f"No hay un workflow llamado '{nombre}'."}
    estado = _refresh(nombre, item)
    return {"nombre": nombre, "estado": estado, **{k: v for k, v in item.items() if k != "hash"}}


def steps(nombre: str) -> dict[str, Any]:
    """Pasos vigentes del workflow (se releen si el archivo cambio)."""
    data = info(nombre)
    if data.get("error"):
        return data
    if data["estado"] == "no_encontrado":
        return {"error": f"El archivo del workflow '{nombre}' ya no existe: {data['path']}"}
    return data


def validate(nombre: str, estado: list[str] | None = None) -> dict[str, Any]:
    """Revisa orden y dependencias ANTES de ejecutar (horas de proceso). `estado` = productos que ya tiene el
    proyecto (por defecto solo fotos)."""
    from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import batch

    data = steps(nombre)
    if data.get("error"):
        return data
    if data["software"] != "metashape":
        return {"error": f"La validacion de workflows de {data['software']} llega con su adaptador."}
    res = batch.validate(data.get("pasos") or [], estado if estado is not None else ["fotos"])
    return {"workflow": nombre, "version": data.get("version"), **res}


# ---- cerebro: ficha del workflow e historial de corridas -----------------------------------------------------
def _brain_id(nombre: str) -> str:
    from atlasgeo_ai.brain import slugify

    return f"workflow:{slugify(nombre)}"


def sync_brain(nombre: str) -> str | None:
    """Crea/actualiza la ficha `workflow` en el cerebro de APRENDIZAJE (apunta al archivo; no lo guarda)."""
    item = _load()["workflows"].get(nombre)
    if item is None:
        return None
    try:
        from atlasgeo_ai.brain import get_brain

        pasos = [s["paso"] for s in item.get("pasos", [])]
        node = get_brain().add("workflow", nombre, node_id=_brain_id(nombre), source=item["path"],
                               summary=f"{item['software']} v{item.get('version', 1)}: " + " -> ".join(pasos),
                               tags=["workflow", item["software"]],
                               meta={"path": item["path"], "software": item["software"],
                                     "version": item.get("version", 1), "pasos": pasos})
        return node["id"]
    except Exception:  # noqa: BLE001 - el cerebro es una ayuda: nunca impide registrar o ejecutar
        return None


def record_run(nombre: str, job: dict[str, Any]) -> str | None:
    """Nodo `job` de una corrida enlazado a la ficha del workflow (para saber que receta funciona en que caso)."""
    try:
        from atlasgeo_ai.brain import get_brain

        wf_id = sync_brain(nombre) or _brain_id(nombre)
        brain = get_brain()
        calidad = (job.get("products") or {}).get("calidad") or {}
        summary = (f"{job.get('state')}: workflow '{nombre}' en {(job.get('products') or {}).get('project', '?')}"
                   f" · alineadas {calidad.get('aligned')}/{calidad.get('cameras')}")
        node = brain.add("job", f"workflow {nombre} {job.get('job_id')}", summary=summary,
                         tags=["workflow", "metashape", str(job.get("state"))],
                         meta={"job_id": job.get("job_id"), "estado": job.get("state"), "error": job.get("error"),
                               "paso_fallido": job.get("paso_fallido"), "calidad": calidad,
                               "reporte": (job.get("products") or {}).get("reporte_atlasgeo")})
        brain.link(node["id"], wf_id, "uses")
        return node["id"]
    except Exception:  # noqa: BLE001
        return None


def remove(nombre: str) -> dict[str, Any]:
    with file_lock(registro_path()):
        reg = _load()
        if reg["workflows"].pop(nombre, None) is None:
            return {"estado": "no_registrado", "error": f"No hay un workflow llamado '{nombre}'."}
        _save(reg)
    return {"estado": "ok", "nombre": nombre, "nota": "Solo se quito del registro; el archivo sigue intacto."}
