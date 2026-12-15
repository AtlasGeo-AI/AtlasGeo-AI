"""Registro de workflows (recetas de procesamiento) independiente de la Biblioteca y de los workspaces: el
usuario registra el archivo de su receta (Batch Process de Metashape `.xml`, modelo de QGIS `.model3`, receta
propia de AtlasGeo `.atlas.json`...) con un alias; el archivo SIGUE en su lugar y se edita en su programa. Con
una CARPETA DE WORKFLOWS (la elige el usuario, ver tools/workflow_folder.py) lo que se deja en sus subcarpetas
por programa se registra solo y ahi guarda el LLM sus recetas. AtlasGeo guarda el software, los pasos leidos y
un hash: si el archivo cambia, lo vuelve a leer y sube la version. Valida orden y dependencias antes de
ejecutar y mantiene un nodo por flujo en el cerebro (que hace, que necesita, que produce, pasos y ultima
corrida), sin nodos por paso ni por corrida."""

from __future__ import annotations

import contextlib
import hashlib
import re
import shutil
import time
from pathlib import Path
from typing import Any

from atlasgeo_ai.brain import references
from atlasgeo_ai.brain.references import Folder, Reference
from atlasgeo_ai.paths import legacy_recipes_dir as _legacy_recipes_dir
from atlasgeo_ai.paths import workflows_registry_path
from atlasgeo_ai.tools import recipes
from atlasgeo_ai.tools import workflow_formats as formats
from atlasgeo_ai.core.config_store import file_lock, read_json_or_quarantine, write_json

WORKFLOW_EXTS = formats.WORKFLOW_EXTS
SOFTWARE = formats.SOFTWARE
workflow_software = formats.software_of
read_steps = formats.read
_NAME_RE = re.compile(r"^[\w .\-()áéíóúñÁÉÍÓÚÑ]{1,60}$")
SOFTWARE_NAMES = {"metashape": "Metashape", "qgis": "QGIS", "arcgis": "ArcGIS Pro", "envi": "ENVI",
                  "atlas": "AtlasGeo"}


def registro_path() -> Path:
    return workflows_registry_path()


# Subcarpeta de la carpeta de workflows para cada programa.
SOFTWARE_DIRS = {"atlas": "atlas", "qgis": "qgis", "arcgis": "arcgis", "metashape": "metashape", "envi": "envi"}
NO_FOLDER = ("Aun no hay carpeta de workflows: pidele al usuario que la elija (WebUI > Workflows > Carpeta de "
             "workflows, o atlasgeo workflow carpeta <ruta>).")


def legacy_recipes_dir() -> Path:
    """Donde guardaba el LLM sus recetas antes de existir la carpeta de workflows (se mueven al elegirla)."""
    return _legacy_recipes_dir()


def folder() -> Path | None:
    """Carpeta de workflows que eligio el usuario (None si aun no eligio)."""
    value = _load().get("carpeta")
    return Path(value) if value else None


def recipes_dir() -> Path | None:
    """Subcarpeta `atlas` de la carpeta de workflows: ahi guarda el LLM sus recetas (`workflow_save`)."""
    base = folder()
    return base / SOFTWARE_DIRS["atlas"] if base else None


def placement(path: str | Path, software: str | None) -> dict[str, Any]:
    """Si el archivo esta en la carpeta de workflows y en la subcarpeta de su programa."""
    base = folder()
    if base is None:
        return {"en_carpeta": False}
    try:
        rel = Path(path).resolve().relative_to(base.resolve())
    except ValueError:
        return {"en_carpeta": False}
    expected = SOFTWARE_DIRS.get(software or "")
    actual = rel.parts[0] if len(rel.parts) > 1 else ""
    out: dict[str, Any] = {"en_carpeta": True}
    if expected and actual != expected:
        out["mal_ubicado"] = f"esta en '{actual or '.'}', va en '{expected}'"
    return out


def _default_alias(path: Path, info: dict[str, Any]) -> str:
    return info.get("titulo") or path.name.removesuffix(recipes.SUFFIX).removesuffix(path.suffix)


def _load() -> dict[str, Any]:
    path = registro_path()
    if not path.exists():
        return {"workflows": {}}
    data = read_json_or_quarantine(path)
    if not isinstance(data, dict) or not isinstance(data.get("workflows"), dict):
        return {"workflows": {}}
    return data


def _save(data: dict[str, Any]) -> None:
    write_json(registro_path(), data)


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def add(archivo: str, nombre: str = "", copiar: bool = False) -> dict[str, Any]:
    """Registra un workflow. `copiar=true` lo copia antes a la subcarpeta de su programa en la carpeta de workflows
    (sin sobrescribir) y registra la copia; sin copiar, el archivo se queda donde esta."""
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
    nombre = (nombre or "").strip() or _default_alias(path, info)
    if not _NAME_RE.match(nombre):
        return {"estado": "invalida", "error": "Alias con caracteres no validos (max. 60)."}
    copy_destination = None
    if copiar and not placement(path, software)["en_carpeta"]:
        base = folder()
        if base is None:
            return {"estado": "invalida", "error": NO_FOLDER}
        copy_destination = (base / SOFTWARE_DIRS[software] / path.name).resolve()
    with file_lock(registro_path()):
        reg = _load()
        if nombre in reg["workflows"]:
            return {"estado": "duplicado", "error": f"Ya hay un workflow llamado '{nombre}'."}
        if any(Path(w["path"]) == path for w in reg["workflows"].values()):
            return {"estado": "duplicado", "error": f"Ese archivo ya esta registrado ({path})."}
        if copy_destination is not None:
            if copy_destination.exists():
                return {"estado": "duplicado", "error": f"Ya existe {copy_destination}: renombra el archivo o registralo sin copiar."}
            copy_destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, copy_destination)
            path = copy_destination
        reg["workflows"][nombre] = {"path": str(path), "software": software, "hash": _digest(path), "version": 1,
                                    "added_at": time.strftime("%Y-%m-%dT%H:%M:%S"), **info}
        reg["ignorados"] = [i for i in reg.get("ignorados") or [] if i != str(path)]
        _save(reg)
    sync_brain(nombre)
    out = {"estado": "ok", "nombre": nombre, "software": software, "pasos": [s["paso"] for s in info["pasos"]],
           "path": str(path), **{k: v for k, v in placement(path, software).items() if v}}
    return _with_description_notice(out, info["descripcion"]) if "descripcion" in info else out


def _with_description_notice(out: dict[str, Any], description: str) -> dict[str, Any]:
    notice = references.description_notice(description, WORKFLOW_DESCRIPTION_WHERE)
    return {**out, "aviso_descripcion": notice} if notice else out


def free_alias(base: str) -> str:
    """`base`, o `base (2)`, `base (3)`... si ya hay un workflow con ese nombre."""
    names = set(_load()["workflows"])
    base = base[:54]
    if base not in names:
        return base
    n = 2
    while f"{base} ({n})" in names:
        n += 1
    return f"{base} ({n})"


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


def names() -> list[str]:
    """Alias de los workflows registrados."""
    return sorted(_load()["workflows"])


def registered_paths(software: str | None = None) -> list[str]:
    """Rutas de los workflows registrados (sin releerlos): para que los adaptadores acepten esos archivos."""
    return [w["path"] for w in _load()["workflows"].values() if not software or w.get("software") == software]


def scan() -> list[str]:
    """Registra los workflows nuevos de las subcarpetas (no los ya registrados ni los que el usuario quito)."""
    base = folder()
    if base is None or not base.is_dir():
        return []
    reg = _load()
    known = {str(Path(w["path"]).resolve()) for w in reg["workflows"].values()}
    ignored = set(reg.get("ignorados") or [])
    added = []
    for sub in SOFTWARE_DIRS.values():
        subdir = base / sub
        if not subdir.is_dir():
            continue
        for path in sorted(subdir.iterdir()):
            key = str(path.resolve())
            if not path.is_file() or key in known or key in ignored or workflow_software(path) is None:
                continue
            software = workflow_software(path)
            alias = free_alias(_default_alias(path, read_steps(path, software)))
            res = add(key, alias)
            if res.get("estado") == "ok":
                added.append(res["nombre"])
                known.add(key)
    return added


def listing(software: str | None = None, texto: str = "") -> list[dict[str, Any]]:
    scan()                 # lo nuevo en la carpeta de workflows se registra solo
    words = [w for w in (texto or "").lower().split() if w]
    out = []
    for nombre, item in sorted(_load()["workflows"].items()):
        if software and item.get("software") != software:
            continue
        estado = _refresh(nombre, item)
        haystack = " ".join([nombre, item["path"], *(s["paso"] for s in item.get("pasos", []))]).lower()
        if words and not all(w in haystack for w in words):
            continue
        row = {"nombre": nombre, "software": item.get("software"), "path": item["path"], "estado": estado,
               "version": item.get("version", 1), "pasos": [s["paso"] for s in item.get("pasos", [])],
               **placement(item["path"], item.get("software"))}
        if item.get("software") == "atlas" and estado != "no_encontrado":
            row["problemas"] = validate_recipe(item)["problemas"]
        out.append(row)
    return out


def find_by_path(path: str | Path) -> dict[str, Any] | None:
    """El workflow registrado que es este archivo ({nombre, path, software}); None si no esta registrado."""
    try:
        target = Path(path).expanduser().resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    for nombre, item in sorted(_load()["workflows"].items()):
        try:
            if Path(item["path"]).expanduser().resolve() == target:
                return {"nombre": nombre, "path": item["path"], "software": item.get("software")}
        except (OSError, RuntimeError):
            continue
    return None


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
    target_dir = recipes_dir()
    if target_dir is None:
        return {"estado": "sin_carpeta", "error": NO_FOLDER}
    if not isinstance(recipe, dict):
        return {"estado": "invalida", "error": "La receta debe ser un objeto JSON."}
    recipe = {recipes.FORMAT_KEY: recipes.FORMAT_VERSION, **recipe, "name": nombre}
    problemas = recipes.check(recipe)
    if problemas:
        return {"estado": "invalida", "error": "La receta tiene problemas.", "problemas": problemas}
    from atlasgeo_ai.brain import slugify

    path = (target_dir / f"{slugify(nombre)}{recipes.SUFFIX}").resolve()
    current = _load()["workflows"].get(nombre)
    if current is not None:
        if Path(current["path"]).resolve() != path:
            return {"estado": "duplicado", "error": f"Ya hay un workflow '{nombre}' en {current['path']}: usa otro "
                                                    "nombre."}
        if not sobrescribir:
            return {"estado": "duplicado", "error": f"Ya hay una receta '{nombre}'. Pregunta al usuario si la "
                                                    "reemplazas y, solo si confirma, repite con overwrite=true."}
    elif path.exists():
        return {"estado": "duplicado", "error": f"Ya existe {path} sin registrar: registralo o usa otro nombre."}
    write_json(path, recipe)
    if current is None:
        return add(str(path), nombre)
    estado = _refresh(nombre, current)
    return _with_description_notice(
        {"estado": "ok", "nombre": nombre, "software": "atlas", "path": str(path), "version": current.get("version"),
         "actualizado": estado == "actualizado", "pasos": [s["paso"] for s in current.get("pasos", [])]},
        recipe.get("description", ""))


def open_recipe_file(archivo: str) -> dict[str, Any]:
    """Receta de AtlasGeo elegida como archivo (Archivo -> Abrir del editor): la registrada con esa ruta, o se
    registra donde esta (sin copiarla) para poder editarla y ejecutarla."""
    path = Path(archivo or "").expanduser()
    if not path.is_file():
        return {"error": f"No existe el archivo: {archivo}"}
    if workflow_software(path) != "atlas":
        return {"error": f"{path.name} no es una receta de AtlasGeo (.atlas.json)."}
    target = path.resolve()
    item = next((i for i in listing("atlas") if Path(i["path"]).resolve() == target), None)
    if item is None:
        added = add(str(target))
        if added.get("error"):
            return {"error": added["error"]}
        name = added["nombre"]
    else:
        name = item["nombre"]
    return {"nombre": name, **read_recipe(name)}


def file_stamp(path: str | Path) -> str:
    """Huella del archivo (fecha de modificacion + tamano): si cambia, alguien mas lo escribio."""
    try:
        st = Path(path).stat()
    except OSError:
        return ""
    return f"{st.st_mtime_ns}-{st.st_size}"


def recipe_stamp(nombre: str) -> str:
    item = _load()["workflows"].get(nombre)
    return file_stamp(item["path"]) if item else ""


def read_recipe(nombre: str) -> dict[str, Any]:
    """Receta de AtlasGeo registrada, tal como esta en su archivo (para el editor visual)."""
    item = _load()["workflows"].get(nombre)
    if item is None:
        return {"error": f"No hay un workflow llamado '{nombre}'."}
    if item.get("software") != "atlas":
        return {"error": f"'{nombre}' es un workflow de {SOFTWARE_NAMES.get(item.get('software'), '?')}: se edita "
                         "en su programa."}
    try:
        recipe = recipes.load(item["path"])
    except (OSError, recipes.RecipeError) as exc:
        return {"error": f"No se pudo leer {item['path']}: {exc}"}
    return {"nombre": nombre, "path": item["path"], "recipe": recipe, "stamp": file_stamp(item["path"])}


def write_recipe(nombre: str, recipe: dict[str, Any], expected_stamp: str | None = None) -> dict[str, Any]:
    """Guarda la receta del editor visual: una registrada en su mismo archivo; una nueva en `<carpeta>/atlas`.
    Se puede guardar un borrador con problemas (la lista de workflows lo marca). Con `expected_stamp` (la huella del
    archivo cuando el editor lo abrio) no pisa un archivo que cambio fuera del editor: devuelve `conflict`."""
    nombre = (nombre or "").strip()
    if not _NAME_RE.match(nombre):
        return {"error": "Nombre con caracteres no validos (max. 60)."}
    if not isinstance(recipe, dict):
        return {"error": "La receta debe ser un objeto JSON."}
    recipe = {recipes.FORMAT_KEY: recipes.FORMAT_VERSION, **recipe, "name": nombre}
    current = _load()["workflows"].get(nombre)
    if current is not None and current.get("software") != "atlas":
        return {"error": f"Ya hay un workflow '{nombre}' de {SOFTWARE_NAMES.get(current.get('software'), '?')}: "
                         "usa otro nombre."}
    if current is not None:
        path = Path(current["path"])
        if expected_stamp is not None and file_stamp(path) != expected_stamp:
            return {"error": f"'{nombre}' cambio fuera del editor desde que lo abriste.", "conflict": True,
                    "stamp": file_stamp(path)}
    else:
        target_dir = recipes_dir()
        if target_dir is None:
            return {"error": NO_FOLDER}
        from atlasgeo_ai.brain import slugify

        path = target_dir / f"{slugify(nombre)}{recipes.SUFFIX}"
        if path.exists():
            return {"error": f"Ya existe {path}: usa otro nombre."}
    write_json(path, recipe)
    if current is None:
        res = add(str(path), nombre)
        if res.get("error"):
            return res
    else:
        _refresh(nombre, current)
    return {"estado": "ok", "nombre": nombre, "path": str(path), "problemas": recipes.check(recipe),
            "stamp": file_stamp(path)}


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


# ---- cerebro: un nodo por flujo (workflows -> subcarpeta -> flujo), sin nodos por paso ni por corrida -------------
BRAIN_SERVER = "workflows"
# Solo las recetas de AtlasGeo tienen donde decir que hacen; en los demas formatos el nodo resume sus pasos.
WORKFLOW_DESCRIPTION_WHERE = "campo `description` de la receta"
BRAIN_MAX_STEPS = 12          # pasos que se listan en la ficha (el flujo completo esta en su archivo)
_DONE = "done"


def _subfolder(item: dict[str, Any]) -> str:
    """Subcarpeta del flujo dentro de la carpeta de workflows (o la de su programa si esta fuera de ella)."""
    base = folder()
    if base is not None:
        try:
            rel = Path(item["path"]).resolve().relative_to(base.resolve())
            if len(rel.parts) > 1:
                return rel.parts[0]
        except ValueError:
            pass
    return SOFTWARE_DIRS.get(item.get("software") or "", item.get("software") or "otros")


def brain_reference(nombre: str, item: dict[str, Any]) -> Reference:
    """Todo lo del flujo dentro de su nodo: que hace, que necesita, que produce, pasos y servidores que usa."""
    software = item.get("software") or ""
    pasos = [s["paso"] for s in item.get("pasos", [])]
    servidores = list(dict.fromkeys(s["servidor"] for s in item.get("pasos", []) if s.get("servidor")))
    shown = " -> ".join(pasos[:BRAIN_MAX_STEPS]) + (" -> ..." if len(pasos) > BRAIN_MAX_STEPS else "")
    programa = SOFTWARE_NAMES.get(software, software)
    sub = _subfolder(item)
    last = item.get("ultima_corrida") or {}
    details = [("Programa", programa), ("Pasos", shown or "-")]
    if servidores:
        details.append(("Servidores", ", ".join(servidores)))
    if last.get("estado"):
        details.append(("Ultima corrida", f"{last['estado']} ({last.get('at', '')})"))
    return Reference(
        server=BRAIN_SERVER, ref=nombre, kind="workflow", under_mcp=False,
        summary=item.get("descripcion") or f"Workflow de {programa}: {shown or 'sin pasos'}",
        run_with=f"workflow_run(name='{nombre}', parameters={{...}})",
        params=tuple(e["nombre"] for e in item.get("entradas") or [] if e.get("nombre")),
        outputs=tuple(o["nombre"] for o in item.get("salidas") or [] if o.get("nombre")),
        keywords=tuple(dict.fromkeys([software, *servidores])),
        folders=(Folder(BRAIN_SERVER, "workflows", summary="Workflows del usuario", keep=True),
                 Folder(f"{BRAIN_SERVER}/{sub}", sub, summary=f"Workflows en la subcarpeta {sub}")),
        details=tuple(details), title=nombre, source=item["path"],
        meta={"path": item["path"], "software": software, "version": item.get("version", 1)})


def sync_brain(nombre: str) -> str | None:
    """Crea/actualiza el nodo del workflow en el cerebro de APRENDIZAJE (apunta al archivo; no lo guarda)."""
    item = _load()["workflows"].get(nombre)
    if item is None:
        return None
    try:
        return references.register(brain_reference(nombre, item))
    except Exception:  # noqa: BLE001 - el cerebro es una ayuda: nunca impide registrar o ejecutar
        return None


def sync_all_brain() -> dict[str, Any]:
    """Pone el cerebro al dia con el registro: registra los flujos y quita del cerebro los que perdieron su archivo
    (vuelven al reaparecer el archivo)."""
    present = []
    for nombre, item in _load()["workflows"].items():
        if Path(item["path"]).is_file():
            references.register(brain_reference(nombre, item))
            present.append(nombre)
    _new, removed = references.reconcile(BRAIN_SERVER, present)
    return {"workflows": len(present), "removed": len(removed)}


def record_run(nombre: str, job: dict[str, Any]) -> str | None:
    """Guarda la ultima corrida en el registro y en el nodo del flujo, y la anota en el linaje (Regla 3.1): parametros,
    duracion y estado. Si fallo, su error va al cerebro conectado al workflow, como el de una tool."""
    state = job.get("state")
    set_last_run(nombre, {"job_id": job.get("job_id"), "estado": state, "error": job.get("error"),
                          "paso_fallido": job.get("paso_fallido"), "project": job.get("project")})
    node = sync_brain(nombre)
    with contextlib.suppress(Exception):   # el linaje es bitacora: nunca rompe el cierre de la corrida
        _record_lineage(nombre, job)
    return node


def _record_lineage(nombre: str, job: dict[str, Any]) -> None:
    state = str(job.get("state") or "")
    error = job.get("error")
    if job.get("paso_fallido"):
        error = f"paso {job['paso_fallido']}: {error or 'sin detalle'}"
    if state in ("done", "error"):
        references.record_run(BRAIN_SERVER, nombre, ok=state == "done", params=job.get("params"), error=error,
                              duration_s=job.get("duration_s"), kind="workflow")
        return
    from atlasgeo_ai.brain import lineage  # cancelado/detenido: solo bitacora, no es un error que aprender

    lineage.record(nombre, state or "desconocido", server=BRAIN_SERVER, params=job.get("params") or {},
                   duration_s=job.get("duration_s"))


def remove(nombre: str) -> dict[str, Any]:
    with file_lock(registro_path()):
        reg = _load()
        item = reg["workflows"].pop(nombre, None)
        if item is None:
            return {"estado": "no_registrado", "error": f"No hay un workflow llamado '{nombre}'."}
        nota = "Solo se quito del registro; el archivo sigue intacto."
        if placement(item["path"], item.get("software"))["en_carpeta"]:
            # Sigue en la carpeta de workflows: sin esto el escaneo lo volveria a registrar.
            reg["ignorados"] = sorted({*(reg.get("ignorados") or []), str(Path(item["path"]).resolve())})
            nota += (" Sigue en tu carpeta de workflows y no se volvera a registrar solo: borralo o muevelo si ya no "
                     "lo quieres, o registralo de nuevo con workflow add.")
        _save(reg)
    with contextlib.suppress(Exception):     # quitado con AtlasGeo: su nodo se borra
        references.forget(BRAIN_SERVER, nombre, "workflow")
    return {"estado": "ok", "nombre": nombre, "nota": nota}
