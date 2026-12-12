# ==============================================================================
# SCRIPT_ID: tools_native_registry
# DESCRIPTION: Algoritmos nativos de cada programa (QGIS native:dissolve, ArcGIS Pro analysis.PairwiseDissolve, tareas
#   de ENVI, metodos de Metashape) que el usuario usa de verdad. El gateway ve cada corrida: cuenta las que funcionan en
#   un archivo del perfil (no en el grafo) y, al llegar a PROMOTE_AFTER, sube el algoritmo al cerebro como nodo
#   `nativo` (programa > Nativos), con su nombre, descripcion y parametros en ingles (los pide el gateway a la tool
#   de detalles de su programa al subirlo, si nadie los habia pedido) y como ejecutarlo. Asi
#   el LLM lo encuentra con find_tool_for_task(nativo=...) sin volver a buscarlo, y sus errores y lecciones quedan
#   conectados a el. Nunca compite con las tools del usuario.
# INPUTS: {"call": "str tool MCP nativa", "arguments": "dict", "payload": "respuesta de la tool de detalles"}
# OUTPUTS: {"json": "~/.atlasgeo/brain_learning/native_usage.json", "cerebro": "nodo nativo al llegar a PROMOTE_AFTER"}
# DEPENDENCIES: [brain.references, tools.config_store]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from atlasgeo_ai.brain import references
from atlasgeo_ai.brain.references import Folder, Reference
from atlasgeo_ai.paths import native_usage_path
from atlasgeo_ai.tools.config_store import (
    ConfigCorruptError,
    atomic_write_text,
    file_lock,
    read_json_or_quarantine,
)

PROMOTE_AFTER = 3            # corridas que funcionaron para que un algoritmo nativo suba al cerebro
SUGGEST_TOOL_AFTER = 5       # desde aqui se sugiere guardarlo como tool propia (si siempre se usa igual)
FOLDER = "Nativos"
DESCRIPTION_CHARS = 300
PARAM_DESCRIPTION_CHARS = 80
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


@dataclass(frozen=True)
class _Call:
    """Como identifica cada tool MCP nativa al algoritmo que ejecuta y como se vuelve a llamar."""
    name_arg: str            # argumento con el nombre del algoritmo
    scope_arg: str           # caja u objeto que lo contiene ('' si el nombre ya es unico)
    scope_default: str
    params_arg: str          # argumento con los parametros del algoritmo
    run_with: str            # plantilla de `ejecutar`
    details_tool: str = ""   # tool de su programa que describe el algoritmo ('' si no hay)


CALLS = {
    "run_processing": _Call("algorithm", "", "", "parameter", "run_processing(algorithm='{name}', parameter={{...}})",
                            "get_algorithm_details"),
    "run_arcpy_tool": _Call("tool_name", "toolbox", "", "params",
                            "run_arcpy_tool(toolbox='{scope}', tool_name='{name}', params={{...}})",
                            "get_arcpy_tool_details"),
    "run_envi_task": _Call("task_name", "", "", "params", "run_envi_task(task_name='{name}', params={{...}})",
                           "get_envi_task_details"),
    "call_metashape_method": _Call("method", "object_path", "chunk", "kwargs",
                                   "call_metashape_method(object_path='{scope}', method='{name}', kwargs={{...}})",
                                   "get_metashape_api_details"),
}
# Tools de detalles: su respuesta trae el nombre y la descripcion del algoritmo. Argumentos que forman su id (unidos
# con '.': ArcGIS Pro lo pide por caja y herramienta, como run_arcpy_tool).
DETAILS = {"get_algorithm_details": ("alg_id",), "get_envi_task_details": ("task_name",),
           "get_metashape_api_details": ("name",), "get_arcpy_tool_details": ("toolbox", "tool_name")}
_OBJECT = re.compile(r"[a-z_]+")   # objeto simple de Metashape (chunk, point_cloud): su clase es Chunk, PointCloud
_OWN_TOOLBOX = "atlasgeoai"   # las tools de la caja AtlasGeo-AI son del usuario: las registra tool_registry


def usage_path() -> Path:
    return native_usage_path()


def _read() -> dict[str, Any]:
    """Contadores y detalles. Un archivo corrupto se aparta (.corrupt-<fecha>) antes de empezar de cero: asi la
    siguiente escritura no borra en silencio todo lo acumulado."""
    try:
        data = read_json_or_quarantine(usage_path())
    except (OSError, ConfigCorruptError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(data: dict[str, Any]) -> None:
    usage_path().parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(usage_path(), json.dumps(data, ensure_ascii=False, indent=1))


def identify(call: str, arguments: dict[str, Any] | None) -> tuple[str, str] | None:
    """(ref, ejecutar) del algoritmo nativo que corre esta llamada; None si no es nativa o es de la caja AtlasGeo-AI."""
    spec = CALLS.get(call)
    args = arguments or {}
    name = str(args.get(spec.name_arg) or "").strip() if spec else ""
    if not name:
        return None
    scope = str(args.get(spec.scope_arg) or spec.scope_default).strip() if spec.scope_arg else ""
    if scope.lower() == _OWN_TOOLBOX or name.lower().startswith(f"{_OWN_TOOLBOX}:"):
        return None
    return (f"{scope}.{name}" if scope else name), spec.run_with.format(name=name, scope=scope)


def _key(server: str, ref: str) -> str:
    return f"{server}|{ref.lower()}"


def _words(ref: str) -> str:
    """El id en palabras: native:dissolve -> 'native dissolve'; analysis.PairwiseDissolve -> 'analysis Pairwise
    Dissolve' (los nativos se buscan en ingles, como se llaman)."""
    return " ".join(_CAMEL.sub(" ", part) for part in re.split(r"[:._/]+", ref) if part)


def _short(text: Any, chars: int) -> str:
    return " ".join(str(text or "").split())[:chars]


def record_details(server: str, call: str, arguments: dict[str, Any] | None, payload: Any) -> str | None:
    """Guarda el nombre, la descripcion y la de cada parametro (en ingles, los del programa) que trajo la tool de
    detalles; si el algoritmo ya esta en el cerebro, actualiza su ficha. Devuelve el id de su nodo, si lo tiene."""
    parts = [str((arguments or {}).get(arg) or "").strip() for arg in DETAILS.get(call, ())]
    ref = ".".join(parts) if parts and all(parts) else ""
    if isinstance(payload, dict) and isinstance(payload.get("result"), dict):   # envoltura {status, result}
        payload = payload["result"]
    if not ref or not isinstance(payload, dict) or payload.get("error"):
        return None
    listed = payload.get("parameters") or payload.get("args") or []
    about = {"name": _short(payload.get("display_name") or payload.get("name"), DESCRIPTION_CHARS),
             "description": _short(payload.get("description"), DESCRIPTION_CHARS),
             "params": {str(p["name"]): _short(p.get("description"), PARAM_DESCRIPTION_CHARS)
                        for p in listed if isinstance(p, dict) and p.get("name")}}
    if not any(about.values()):
        return None
    with file_lock(usage_path()):
        data = _read()
        data.setdefault("details", {})[_key(server, ref)] = about
        _write(data)
    entry = _promoted(data, server, ref)
    return references.register(_reference(entry, _details(data, server, entry["ref"]))) if entry else None


def _promoted(data: dict[str, Any], server: str, ref: str) -> dict[str, Any] | None:
    """La corrida anotada del algoritmo si ya subio al cerebro (por su id o, en Metashape, por su metodo)."""
    for entry in data.get("runs", {}).values():
        same = entry["ref"].lower() == ref.lower() or entry["ref"].rsplit(".", 1)[-1].lower() == \
            ref.rsplit(".", 1)[-1].lower()
        if entry.get("server") == server and same and int(entry.get("ok", 0)) >= PROMOTE_AFTER:
            return entry
    return None


def details_request(server: str, call: str, arguments: dict[str, Any] | None) -> tuple[str, dict[str, str]] | None:
    """(tool, argumentos) para pedir el detalle de un algoritmo que ya esta en el cerebro y nadie describio; None si
    no hace falta o su programa no tiene tool de detalles."""
    found = identify(call, arguments)
    spec = CALLS.get(call)
    if found is None or not spec.details_tool:
        return None
    data = _read()
    if not _promoted(data, server, found[0]) or _details(data, server, found[0]):
        return None
    args = arguments or {}
    name = str(args.get(spec.name_arg) or "").strip()
    scope = str(args.get(spec.scope_arg) or spec.scope_default).strip() if spec.scope_arg else ""
    wanted = DETAILS[spec.details_tool]
    if len(wanted) == 2:                                  # caja y herramienta por separado (ArcGIS Pro)
        return spec.details_tool, {wanted[0]: scope, wanted[1]: name}
    if scope:                                             # Metashape: Clase.metodo
        if not _OBJECT.fullmatch(scope):
            return None
        name = f"{''.join(part.capitalize() for part in scope.split('_'))}.{name}"
    return spec.details_tool, {wanted[0]: name}


def _details(data: dict[str, Any], server: str, ref: str) -> dict[str, str]:
    """Detalles del algoritmo: por su id completo o por su nombre (Metashape los pide como 'Chunk.buildDem')."""
    found = data.get("details", {})
    return found.get(_key(server, ref)) or found.get(_key(server, ref.rsplit(".", 1)[-1])) or {}


def record_call(server: str, call: str, arguments: dict[str, Any] | None, *, error: str | None = None,
                duration_s: float | None = None) -> str | None:
    """Una corrida nativa: va al linaje y, si fallo y el algoritmo ya esta en el cerebro, su error a el. Si funciono
    suma una corrida; al llegar a PROMOTE_AFTER (y despues, para tenerlo al dia) se registra en el cerebro. Devuelve
    el id de su nodo, o None si aun no esta en el cerebro."""
    found = identify(call, arguments)
    if found is None:
        return None
    ref, run_with = found
    spec = CALLS[call]
    params = (arguments or {}).get(spec.params_arg) or {}
    references.record_run(server, ref, ok=error is None, params=params if isinstance(params, dict) else {},
                          error=error, duration_s=duration_s, kind=references.NATIVE_KIND)
    if error is not None:
        return None
    with file_lock(usage_path()):
        data = _read()
        runs = data.setdefault("runs", {})
        entry = runs.setdefault(_key(server, ref), {"server": server, "ref": ref, "ok": 0, "params": []})
        entry.update(ok=int(entry.get("ok", 0)) + 1, run_with=run_with, last=time.strftime("%Y-%m-%d"),
                     params=sorted(set(entry.get("params") or []) | set(params if isinstance(params, dict) else ())))
        _write(data)
    if entry["ok"] < PROMOTE_AFTER:
        return None
    return references.register(_reference(entry, _details(data, server, ref)))


def _reference(entry: dict[str, Any], about: dict[str, str]) -> Reference:
    server, ref = entry["server"], entry["ref"]
    name = about.get("name") or _words(ref)
    summary = f"{name}: {about['description']}" if about.get("description") else f"{name} ({server}, nativo)"
    details = [("Nativo", f"algoritmo de {server}; se busca en ingles")]
    described = about.get("params") or {}
    used = [p for p in entry.get("params") or () if described.get(p)]
    if used:
        details.append(("Parametros", "; ".join(f"{p} ({described[p]})" for p in used)))
    return Reference(
        server=server, ref=ref, kind=references.NATIVE_KIND, summary=summary, run_with=entry["run_with"],
        params=tuple(entry.get("params") or ()), keywords=tuple(_words(ref).lower().split()),
        folders=(Folder(FOLDER, FOLDER, summary=f"Algoritmos nativos de {server} que usas", tags=("nativos",),
                        keep=True),),
        details=tuple(details), meta={"suggest_tool": entry["ok"] >= SUGGEST_TOOL_AFTER})


def listing(server: str | None = None) -> list[dict[str, Any]]:
    """Algoritmos nativos anotados (en el cerebro o en camino), del mas usado al menos."""
    runs = [r for r in _read().get("runs", {}).values() if not server or r.get("server") == server]
    for r in runs:
        r["en_cerebro"] = r.get("ok", 0) >= PROMOTE_AFTER
    return sorted(runs, key=lambda r: (-int(r.get("ok", 0)), r["server"], r["ref"]))


def remove(server: str, ref: str) -> bool:
    """Quita un algoritmo nativo de la lista y del cerebro (vuelve a contar desde cero si se usa de nuevo)."""
    with file_lock(usage_path()):
        data = _read()
        gone = data.get("runs", {}).pop(_key(server, ref), None)
        _write(data)
    if gone is None:
        return False
    references.forget(server, gone["ref"], references.NATIVE_KIND)
    return True
