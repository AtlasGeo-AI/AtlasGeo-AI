# ==============================================================================
# SCRIPT_ID: workflows
# DESCRIPTION: Registro de workflows (recetas de procesamiento) independiente de la Biblioteca y de los
#   workspaces: el usuario registra el archivo de su receta (Batch Process de Metashape `.xml`, modelo de QGIS
#   `.model3`, receta propia de AtlasGeo `.atlas.json`...) con un alias; el archivo SIGUE en su lugar y se edita en
#   su programa. Las recetas de AtlasGeo que arma el LLM se guardan en `workflows/recipes/`. AtlasGeo guarda el software,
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
from pathlib import Path
from typing import Any

from atlasgeo_ai.paths import workflows_dir
from atlasgeo_ai.tools import recipes
from atlasgeo_ai.tools import workflow_formats as formats
from atlasgeo_ai.tools.config_store import atomic_write_text, file_lock, read_json_or_quarantine

WORKFLOW_EXTS = formats.WORKFLOW_EXTS
SOFTWARE = formats.SOFTWARE
workflow_software = formats.software_of
read_steps = formats.read
_NAME_RE = re.compile(r"^[\w .\-()áéíóúñÁÉÍÓÚÑ]{1,60}$")
SOFTWARE_NAMES = {"metashape": "Metashape", "qgis": "QGIS", "arcgis": "ArcGIS Pro", "envi": "ENVI",
                  "atlas": "AtlasGeo"}


def registro_path() -> Path:
    return workflows_dir() / "registro.json"


def recipes_dir() -> Path:
    """Recetas de AtlasGeo que guarda el LLM (`workflow_save`); las que escribe el usuario quedan donde las puso."""
    return workflows_dir() / "recipes"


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


def add(archivo: str, nombre: str = "") -> dict[str, Any]:
    path = Path(archivo or "").expanduser()
    if not str(archivo or "").strip() or not path.is_file():
        return {"estado": "no_encontrado", "error": f"No existe el archivo: {archivo}"}
    path = path.resolve()
    software = workflow_software(path)
    if software is None:
        return {"estado": "invalida", "error": f"{path.name} no es un workflow reconocido (Batch Process de Metashape "
                                              ".xml, modelo de QGIS .model3, caja de ArcGIS Pro .atbx/.tbx, modelo "
                                              "de ENVI .model o receta de AtlasGeo .atlas.json)."}
    info = read_steps(path, software)
    nombre = (nombre or "").strip() or info.get("titulo") or path.name.removesuffix(recipes.SUFFIX).removesuffix(
        path.suffix)
    if not _NAME_RE.match(nombre):
        return {"estado": "invalida", "error": "Alias con caracteres no validos (max. 60)."}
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


def registered_paths(software: str | None = None) -> list[str]:
    """Rutas de los workflows registrados (sin releerlos): para que los adaptadores acepten esos archivos."""
    return [w["path"] for w in _load()["workflows"].values() if not software or w.get("software") == software]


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


def validate(nombre: str, estado: list[str] | None = None, parametros: dict[str, Any] | None = None,
             herramienta: str | None = None) -> dict[str, Any]:
    """Revisa el workflow ANTES de ejecutar. Metashape: orden y dependencias contra `estado` (productos que ya
    tiene el proyecto; por defecto solo fotos). QGIS, ArcGIS Pro y ENVI: que se lea, sus pasos y las entradas
    obligatorias que faltan en `parametros` (y en ArcGIS, que `herramienta` de la caja)."""
    data = steps(nombre)
    if data.get("error"):
        return data
    if data["software"] == "metashape":
        from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import batch

        res = batch.validate(data.get("pasos") or [], estado if estado is not None else ["fotos"])
    elif data["software"] == "atlas":
        res = validate_recipe(data, parametros)
    else:
        res = formats.validate(data, parametros, herramienta)
    return {"workflow": nombre, "software": data["software"], "version": data.get("version"), **res}


def validate_recipe(data: dict[str, Any], parametros: dict[str, Any] | None = None) -> dict[str, Any]:
    """Receta de AtlasGeo: llaves, tools permitidas, referencias entre pasos y entradas. Que cada tool exista y su
    programa este conectado lo comprueba el gateway (workflow_run)."""
    pasos = [p["paso"] for p in data.get("pasos") or []]
    required = [e["nombre"] for e in data.get("entradas") or [] if not e.get("opcional")]
    if data.get("error_lectura"):
        return {"valido": False, "problemas": [f"No se pudo leer el archivo: {data['error_lectura']}"], "avisos": [],
                "pasos": pasos, "entradas_obligatorias": required}
    try:
        recipe = recipes.load(data["path"])
    except (OSError, recipes.RecipeError) as exc:
        return {"valido": False, "problemas": [f"No se pudo leer el archivo: {exc}"], "avisos": [], "pasos": pasos,
                "entradas_obligatorias": required}
    problemas = recipes.check(recipe)
    if not problemas:
        problemas = recipes.bind_inputs(recipe, parametros)[1]
    return {"valido": not problemas, "problemas": problemas, "avisos": [], "pasos": pasos,
            "entradas_obligatorias": required}


def save_recipe(nombre: str, recipe: dict[str, Any], sobrescribir: bool = False) -> dict[str, Any]:
    """Guarda (y registra) la receta que arma el LLM tras una corrida exitosa. Sobrescribir solo reemplaza una
    receta guardada por AtlasGeo; nunca un archivo del usuario."""
    nombre = (nombre or "").strip()
    if not _NAME_RE.match(nombre):
        return {"estado": "invalida", "error": "Alias con caracteres no validos (max. 60)."}
    if not isinstance(recipe, dict):
        return {"estado": "invalida", "error": "La receta debe ser un objeto JSON."}
    recipe = {recipes.FORMAT_KEY: recipes.FORMAT_VERSION, **recipe, "name": nombre}
    problemas = recipes.check(recipe)
    if problemas:
        return {"estado": "invalida", "error": "La receta tiene problemas.", "problemas": problemas}
    from atlasgeo_ai.brain import slugify

    path = (recipes_dir() / f"{slugify(nombre)}{recipes.SUFFIX}").resolve()
    current = _load()["workflows"].get(nombre)
    if current is not None:
        if Path(current["path"]).resolve() != path:
            return {"estado": "duplicado", "error": f"Ya hay un workflow '{nombre}' del usuario ({current['path']}): "
                                                    "usa otro nombre."}
        if not sobrescribir:
            return {"estado": "duplicado", "error": f"Ya hay una receta '{nombre}'. Pregunta al usuario si la "
                                                    "reemplazas y, solo si confirma, repite con sobrescribir=true."}
    elif path.exists():
        return {"estado": "duplicado", "error": f"Ya existe {path} sin registrar: registralo o usa otro nombre."}
    atomic_write_text(path, json.dumps(recipe, ensure_ascii=False, indent=2))
    if current is None:
        return add(str(path), nombre)
    estado = _refresh(nombre, current)
    return {"estado": "ok", "nombre": nombre, "software": "atlas", "path": str(path), "version": current.get("version"),
            "actualizado": estado == "actualizado", "pasos": [s["paso"] for s in current.get("pasos", [])]}


def set_last_run(nombre: str, run: dict[str, Any]) -> None:
    """Ultima corrida del workflow (estado, job, error, paso fallido): la usa la politica de confirmacion."""
    with file_lock(registro_path()):
        reg = _load()
        item = reg["workflows"].get(nombre)
        if item is None:
            return
        item["ultima_corrida"] = {**run, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        _save(reg)


def last_run(nombre: str) -> dict[str, Any] | None:
    item = _load()["workflows"].get(nombre) or {}
    return item.get("ultima_corrida")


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
    """Nodo `job` de una corrida enlazado a la ficha del workflow (para saber que receta funciona en que caso) y
    `ultima_corrida` en el registro."""
    set_last_run(nombre, {"job_id": job.get("job_id"), "estado": job.get("state"), "error": job.get("error"),
                          "paso_fallido": job.get("paso_fallido"), "project": job.get("project")})
    try:
        from atlasgeo_ai.brain import get_brain

        wf_id = sync_brain(nombre) or _brain_id(nombre)
        brain = get_brain()
        software = (_load()["workflows"].get(nombre) or {}).get("software") or "?"
        calidad = (job.get("products") or {}).get("calidad") or {}
        summary = f"{job.get('state')}: workflow '{nombre}' ({SOFTWARE_NAMES.get(software, software)})"
        if job.get("project") or (job.get("products") or {}).get("project"):
            summary += f" en {job.get('project') or job['products']['project']}"
        if calidad:
            summary += f" · alineadas {calidad.get('aligned')}/{calidad.get('cameras')}"
        if job.get("error"):
            summary += f" · error: {str(job['error'])[:160]}"
        node = brain.add("job", f"workflow {nombre} {job.get('job_id')}", summary=summary,
                         tags=["workflow", software, str(job.get("state"))],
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
