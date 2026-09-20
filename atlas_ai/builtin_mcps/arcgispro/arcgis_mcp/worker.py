"""Layer B -- el UNICO modulo de este MCP que importa ``arcpy``.

``arcpy`` solo existe dentro del interprete Python que trae la instalacion de
ArcGIS Pro (separado del venv donde corre AtlasAI). Por eso este modulo se
ejecuta como un proceso aparte, lanzado con el Python de
``ARCPY_PYTHON_PATH`` (ver ``bridge.py``), y se comunica con Layer A
(``server.py``) mediante un unico frame JSON por stdin y un unico frame JSON
por stdout:

    Layer A --(subprocess.communicate, un job JSON)--> Layer B (este modulo)
    Layer B --(un resultado JSON por stdout)--------> Layer A

Diseno "un worker por job" (no un proceso arcpy persistente): cada llamada de
tool lanza un interprete de ArcGIS Pro nuevo, ejecuta una unica accion y
termina. Es mas simple que mantener un pool de workers reutilizables y evita
que el estado de una licencia/entorno de arcpy se filtre entre llamadas
distintas del agente. El costo es el overhead de arrancar Python + arcpy en
cada llamada (aceptable: las tools de este MCP son operaciones de
geoprocesamiento que ya toman segundos).

El import de ``arcpy`` ocurre de forma perezosa (dentro de ``_load_arcpy``),
nunca a nivel de modulo, para que la logica de despacho de este archivo se
pueda importar y probar con un modulo ``arcpy`` falso en cualquier maquina.
"""

from __future__ import annotations

import json
import re
import sys
import traceback
from typing import Any, Callable

_IDENTIFIER_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


class ArcpyDispatchError(RuntimeError):
    """La accion solicitada no se pudo resolver contra el modulo arcpy
    (nombre invalido, toolbox/tool inexistente, etc.)."""


class ArcpyExecutionError(RuntimeError):
    """La funcion de arcpy resuelta lanzo una excepcion al ejecutarse."""


def _load_arcpy() -> Any:
    try:
        import arcpy  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "No se pudo importar 'arcpy'. worker.py debe ejecutarse con el "
            "interprete Python de la instalacion de ArcGIS Pro (variable de "
            "entorno ARCPY_PYTHON_PATH), no con el venv de AtlasAI."
        ) from exc
    return arcpy


def validate_identifier(value: Any, label: str) -> str:
    """Exige que ``value`` sea un identificador simple: letras/digitos/guion
    bajo, sin puntos ni dunders. Barrera obligatoria antes de cualquier
    ``getattr`` dinamico para evitar accesos tipo ``__class__``/``__globals__``
    o rutas con puntos escondidas en el nombre de un toolbox/tool.
    """
    if not isinstance(value, str) or not _IDENTIFIER_RE.match(value):
        raise ArcpyDispatchError(
            f"{label} invalido: {value!r}. Solo se permiten identificadores "
            "simples que cumplan ^[A-Za-z][A-Za-z0-9_]*$."
        )
    return value


def _resolve_toolbox(arcpy_module: Any, toolbox: str) -> Any:
    toolbox = validate_identifier(toolbox, "toolbox")
    submodule = getattr(arcpy_module, toolbox, None)
    if submodule is None:
        raise ArcpyDispatchError(f"El toolbox 'arcpy.{toolbox}' no existe.")
    return submodule


def _resolve_tool(toolbox_module: Any, toolbox: str, tool_name: str) -> Callable[..., Any]:
    tool_name = validate_identifier(tool_name, "tool_name")
    fn = getattr(toolbox_module, tool_name, None)
    if fn is None or not callable(fn):
        raise ArcpyDispatchError(f"'arcpy.{toolbox}.{tool_name}' no existe o no es invocable.")
    return fn


def coerce_result(result: Any) -> Any:
    """Convierte los objetos que arcpy suele devolver (p.ej. ``Result``) en
    algo serializable a JSON, sin perder la informacion util para el LLM."""
    if result is None or isinstance(result, (str, int, float, bool, list, dict)):
        return result
    get_output = getattr(result, "getOutput", None)
    if callable(get_output):
        try:
            return {"output_0": get_output(0), "repr": str(result)}
        except Exception:  # noqa: BLE001 - fallback best-effort
            return str(result)
    return str(result)


def run_generic_tool(arcpy_module: Any, params: dict) -> Any:
    """Despacha ``arcpy.<toolbox>.<tool_name>(**tool_params)``.

    ``params`` debe contener ``toolbox`` (str), ``tool_name`` (str) y
    opcionalmente ``params`` (dict) con los argumentos de la funcion. Los
    nombres se validan con :func:`validate_identifier` antes de usarse en
    ``getattr`` (nunca se pasa un valor crudo del usuario a ``getattr``).
    """
    toolbox = params.get("toolbox")
    tool_name = params.get("tool_name")
    tool_params = params.get("params") or {}

    toolbox_module = _resolve_toolbox(arcpy_module, toolbox)
    fn = _resolve_tool(toolbox_module, toolbox, tool_name)

    try:
        result = fn(**tool_params)
    except TypeError as exc:
        raise ArcpyDispatchError(
            f"Argumentos invalidos para arcpy.{toolbox}.{tool_name}: {exc}"
        ) from exc
    except Exception as exc:  # noqa: BLE001 - encapsulado en el envelope JSON
        raise ArcpyExecutionError(f"arcpy.{toolbox}.{tool_name} fallo: {exc}") from exc

    return coerce_result(result)


def list_toolbox_members(arcpy_module: Any, params: dict) -> dict:
    """Lista los submodulos de primer nivel de arcpy, o las funciones/tools
    de un submodulo especifico, para que el LLM explore antes de invocar
    ``run_generic_tool`` a ciegas."""
    toolbox = params.get("toolbox")
    if not toolbox:
        names = sorted(
            name
            for name in dir(arcpy_module)
            if not name.startswith("_") and name[:1].isalpha()
        )
        return {"toolboxes": names}

    toolbox_module = _resolve_toolbox(arcpy_module, toolbox)
    names = sorted(name for name in dir(toolbox_module) if not name.startswith("_"))
    return {"toolbox": toolbox, "members": names}


def ping(arcpy_module: Any, params: dict) -> dict:
    """Confirma que arcpy se pudo importar y reporta version basica."""
    version = None
    get_install_info = getattr(arcpy_module, "GetInstallInfo", None)
    if callable(get_install_info):
        try:
            info = get_install_info() or {}
            version = info.get("Version")
        except Exception:  # noqa: BLE001 - version es informativa, no critica
            version = None
    return {"pong": True, "arcpy_version": version}


# ---------------------------------------------------------------------------
# Tools curadas de alto valor: contrato explicito por accion (sin Pydantic,
# validacion manual). Cada handler recibe (arcpy_module, params) y devuelve
# un valor ya "coercido" a JSON.
# ---------------------------------------------------------------------------


def curated_create_feature_class(arcpy_module: Any, params: dict) -> Any:
    out_path = params["out_path"]
    geometry_type = params.get("geometry_type", "POLYGON")
    spatial_reference = params.get("spatial_reference")
    out_folder, out_name = _split_dataset_path(arcpy_module, out_path)
    kwargs: dict[str, Any] = {
        "out_path": out_folder,
        "out_name": out_name,
        "geometry_type": geometry_type,
    }
    if spatial_reference:
        kwargs["spatial_reference"] = spatial_reference
    result = arcpy_module.management.CreateFeatureclass(**kwargs)
    return coerce_result(result)


def curated_copy_dataset(arcpy_module: Any, params: dict) -> Any:
    result = arcpy_module.management.Copy(
        in_data=params["in_path"], out_data=params["out_path"]
    )
    return coerce_result(result)


def curated_delete_dataset(arcpy_module: Any, params: dict) -> Any:
    result = arcpy_module.management.Delete(in_data=params["path"])
    return coerce_result(result)


def curated_buffer_features(arcpy_module: Any, params: dict) -> Any:
    result = arcpy_module.analysis.Buffer(
        in_features=params["in_path"],
        out_feature_class=params["out_path"],
        buffer_distance_or_field=params["distance"],
    )
    return coerce_result(result)


def curated_clip_features(arcpy_module: Any, params: dict) -> Any:
    result = arcpy_module.analysis.Clip(
        in_features=params["in_path"],
        clip_features=params["clip_path"],
        out_feature_class=params["out_path"],
    )
    return coerce_result(result)


def curated_project_features(arcpy_module: Any, params: dict) -> Any:
    result = arcpy_module.management.Project(
        in_dataset=params["in_path"],
        out_dataset=params["out_path"],
        out_coor_system=params["out_coor_system"],
    )
    return coerce_result(result)


def curated_list_map_layers(arcpy_module: Any, params: dict) -> Any:
    project = arcpy_module.mp.ArcGISProject(params["project_path"])
    map_name = params.get("map_name")
    maps = project.listMaps(map_name) if map_name else project.listMaps()
    output = []
    for m in maps:
        output.append(
            {
                "map": m.name,
                "layers": [
                    {"name": layer.name, "is_feature_layer": bool(getattr(layer, "isFeatureLayer", False))}
                    for layer in m.listLayers()
                ],
            }
        )
    return {"maps": output}


def curated_export_layout(arcpy_module: Any, params: dict) -> Any:
    project = arcpy_module.mp.ArcGISProject(params["project_path"])
    layouts = project.listLayouts(params["layout_name"])
    if not layouts:
        raise ArcpyDispatchError(f"No se encontro el layout '{params['layout_name']}'.")
    layout = layouts[0]
    out_format = str(params.get("out_format", "PDF")).upper()
    out_path = params["out_path"]
    exporters = {
        "PDF": "exportToPDF",
        "PNG": "exportToPNG",
        "JPEG": "exportToJPEG",
        "JPG": "exportToJPEG",
        "TIFF": "exportToTIFF",
    }
    method_name = exporters.get(out_format)
    if method_name is None:
        raise ArcpyDispatchError(
            f"out_format '{out_format}' no soportado. Opciones: {', '.join(sorted(exporters))}."
        )
    getattr(layout, method_name)(out_path)
    return {"exported_to": out_path, "format": out_format}


def curated_search_tools(arcpy_module: Any, params: dict) -> dict:
    """Busca herramientas de geoprocesamiento por nombre o por su docstring en todos los toolboxes de
    primer nivel de arcpy (equivalente a ``search_geoprocessing_tools`` del MCP de QGIS)."""
    query = str(params.get("query") or "").strip().lower()
    if not query:
        raise ArcpyDispatchError("query es obligatorio.")
    matches: list[dict] = []
    for toolbox_name in dir(arcpy_module):
        if toolbox_name.startswith("_") or not toolbox_name[:1].isalpha():
            continue
        toolbox_module = getattr(arcpy_module, toolbox_name, None)
        if toolbox_module is None:
            continue
        for tool_name in dir(toolbox_module):
            if tool_name.startswith("_"):
                continue
            fn = getattr(toolbox_module, tool_name, None)
            if not callable(fn):
                continue
            doc = getattr(fn, "__doc__", "") or ""
            name_hit = query in tool_name.lower()
            if not (name_hit or query in doc.lower()):
                continue
            snippet = doc.strip().splitlines()[0][:160] if doc.strip() else ""
            matches.append({"toolbox": toolbox_name, "tool_name": tool_name, "doc": snippet, "name_match": name_hit})
    matches.sort(key=lambda m: (not m.pop("name_match"), m["toolbox"], m["tool_name"]))
    return {"query": params.get("query"), "total": len(matches), "matches": matches[:50]}


def curated_repair_data_sources(arcpy_module: Any, params: dict) -> Any:
    """Repara rutas de datos rotas en un proyecto .aprx reemplazando ``old_path`` por ``new_path`` en
    todas las capas/tablas del proyecto (``ArcGISProject.updateConnectionProperties``), y reporta las
    que sigan rotas tras el reemplazo."""
    project = arcpy_module.mp.ArcGISProject(params["project_path"])
    project.updateConnectionProperties(params["old_path"], params["new_path"])
    still_broken = []
    for m in project.listMaps():
        for layer in m.listLayers():
            if layer.supports("DATASOURCE") and getattr(layer, "isBroken", False):
                still_broken.append({"map": m.name, "layer": layer.name})
    project.save()
    return {"still_broken": still_broken, "repaired": not still_broken}


def curated_define_raster_projection(arcpy_module: Any, params: dict) -> Any:
    """Asigna un sistema de coordenadas a un raster que no tiene uno declarado (no reproyecta datos,
    solo declara el CRS correcto sobre las coordenadas existentes)."""
    arcpy_module.management.DefineProjection(params["raster_path"], params["spatial_reference"])
    return {"raster_path": params["raster_path"], "spatial_reference": params["spatial_reference"]}


def curated_georeference_raster(arcpy_module: Any, params: dict) -> Any:
    """Georreferencia un raster sin coordenadas (foto/escaneo) contra puntos de control conocidos
    (``arcpy.management.Warp``), igual que la barra de herramientas Georreferenciacion de Pro.

    * ``source_control_points``/``target_control_points``: listas ``[[x, y], ...]`` en pixeles de la
      imagen de entrada y en coordenadas del mundo real respectivamente, en el mismo orden.
    * ``transform_type``: POLYORDER1 (afin, por defecto), POLYORDER2, POLYORDER3, SPLINE o ADJUST.
    """
    source_points = params["source_control_points"]
    target_points = params["target_control_points"]
    if len(source_points) != len(target_points) or len(source_points) < 3:
        raise ArcpyDispatchError("Se necesitan al menos 3 pares de puntos de control, con la misma cantidad en origen y destino.")
    source_str = ";".join(f"{x} {y}" for x, y in source_points)
    target_str = ";".join(f"{x} {y}" for x, y in target_points)
    arcpy_module.management.Warp(
        in_raster=params["in_path"],
        source_control_points=source_str,
        target_control_points=target_str,
        out_raster=params["out_path"],
        transformation_type=params.get("transform_type", "POLYORDER1"),
    )
    if params.get("spatial_reference"):
        arcpy_module.management.DefineProjection(params["out_path"], params["spatial_reference"])
    return {"out_path": params["out_path"]}


def _split_dataset_path(arcpy_module: Any, out_path: str) -> tuple[str, str]:
    """Divide una ruta completa de dataset en (carpeta/gdb, nombre), como lo
    exige ``arcpy.management.CreateFeatureclass``."""
    describe = getattr(arcpy_module, "Describe", None)
    import os as _os

    normalized = str(out_path).rstrip("/\\")
    folder, name = _os.path.split(normalized)
    if not name:
        raise ArcpyDispatchError(f"out_path invalido, falta el nombre del dataset: {out_path!r}")
    if not folder:
        raise ArcpyDispatchError(f"out_path invalido, falta la carpeta/gdb destino: {out_path!r}")
    del describe  # reservado para validaciones futuras del tipo de workspace
    return folder, name



# ---------------------------------------------------------------------------
# Proyectos .aprx sin sesion grafica: crear un proyecto en blanco y cargarle capas
# (shp, gdb, raster, LAS...). arcpy NO puede inyectar capas en una ventana de Pro ya
# abierta ("CURRENT" solo existe dentro de Pro): se escribe el .aprx y se abre en Pro.
# ---------------------------------------------------------------------------

_LAS_EXTS = (".las", ".laz", ".zlas")


def _blank_aprx(arcpy_module: Any) -> Any:
    """Blank.aprx que trae la propia instalacion de ArcGIS Pro (no hay plantillas .aptx)."""
    from pathlib import Path as _Path

    info = {}
    try:
        info = arcpy_module.GetInstallInfo() or {}
    except Exception:  # noqa: BLE001
        pass
    root = _Path(str(info.get("InstallDir") or ""))
    candidate = root / "Resources" / "ArcToolBox" / "Services" / "routingservices" / "data" / "Blank.aprx"
    if candidate.is_file():
        return candidate
    hits = list(root.glob("Resources/**/Blank.aprx")) if root.is_dir() else []
    if hits:
        return hits[0]
    raise ArcpyDispatchError("No se encontro Blank.aprx en la instalacion de ArcGIS Pro; indica un proyecto existente.")


def _open_or_create_project(arcpy_module: Any, project_path: str, create: bool = True) -> tuple[Any, bool]:
    import os as _os
    import shutil as _shutil

    if not str(project_path).lower().endswith(".aprx"):
        raise ArcpyDispatchError(f"project_path debe terminar en .aprx: {project_path!r}")
    if _os.path.isfile(project_path):
        return arcpy_module.mp.ArcGISProject(project_path), False
    if not create:
        raise ArcpyDispatchError(f"No existe el proyecto: {project_path}")
    folder = _os.path.dirname(project_path)
    _os.makedirs(folder, exist_ok=True)
    _shutil.copy2(str(_blank_aprx(arcpy_module)), project_path)
    project = arcpy_module.mp.ArcGISProject(project_path)
    stem = _os.path.splitext(_os.path.basename(project_path))[0]
    gdb = _os.path.join(folder, stem + ".gdb")
    try:
        if not _os.path.isdir(gdb):
            arcpy_module.management.CreateFileGDB(folder, stem + ".gdb")
        project.defaultGeodatabase = gdb
        project.save()
    except Exception:  # noqa: BLE001 - el proyecto sirve igual sin gdb por defecto
        pass
    return project, True


def _dataset_for_map(arcpy_module: Any, data_path: str, project_path: str) -> str:
    """LAS/LAZ no se anaden tal cual: ArcGIS Pro los usa como LAS dataset (.lasd)."""
    import os as _os

    if not str(data_path).lower().endswith(_LAS_EXTS):
        return data_path
    lasd_dir = _os.path.join(_os.path.dirname(project_path), "lasd")
    _os.makedirs(lasd_dir, exist_ok=True)
    lasd = _os.path.join(lasd_dir, _os.path.splitext(_os.path.basename(data_path))[0] + ".lasd")
    if not _os.path.isfile(lasd):
        arcpy_module.management.CreateLasDataset(data_path, lasd)
    return lasd



_CONTAINER_EXTS = (".gpkg", ".gdb", ".sqlite", ".mdb")


def _split_container(path: str) -> tuple[str, str] | None:
    """('C:\\d\\a.gpkg', 'capa') para 'C:\\d\\a.gpkg\\capa'; ('C:\\d\\a.gpkg', '') si es el contenedor solo; None si no lo es."""
    norm = str(path).replace("/", "\\").rstrip("\\")
    low = norm.lower()
    for ext in _CONTAINER_EXTS:
        idx = low.find(ext + "\\")
        if idx >= 0:
            return norm[: idx + len(ext)], norm[idx + len(ext) + 1 :]
        if low.endswith(ext):
            return norm, ""
    return None


def _exists(arcpy_module: Any, path: str) -> bool:
    import os as _os

    if _os.path.exists(path):
        return True
    try:
        return bool(arcpy_module.Exists(path))
    except Exception:  # noqa: BLE001
        return False


def _container_datasets(arcpy_module: Any, container: str) -> list[str]:
    """Rutas de catalogo VALIDAS (las que acepta addDataFromPath, p. ej. '...\\a.gpkg\\main.capa') de las capas del contenedor."""
    import os as _os

    found: list[str] = []
    for root, _dirs, names in arcpy_module.da.Walk(container, datatype=["FeatureClass", "RasterDataset"]):
        found.extend(_os.path.join(root, n) for n in names)
    return found


def resolve_dataset_paths(arcpy_module: Any, data_paths: list) -> dict:
    """Valida y normaliza rutas de datos. Las de contenedor (.gpkg/.gdb) no existen como archivo: se resuelven
    con arcpy. 'a.gpkg' solo -> todas sus capas; 'a.gpkg\\capa' -> la ruta de catalogo exacta (con 'main.' en gpkg)."""
    resolved: list[dict] = []
    errors: list[dict] = []
    for raw in data_paths:
        split = _split_container(raw)
        if split is None:
            if _exists(arcpy_module, raw):
                resolved.append({"input": raw, "path": raw})
            else:
                errors.append({"data": raw, "error": f"No existe: {raw}"})
            continue
        container, sub = split
        if not _exists(arcpy_module, container):
            errors.append({"data": raw, "error": f"No existe el contenedor: {container}"})
            continue
        layers = _container_datasets(arcpy_module, container)
        if not sub:
            if not layers:
                errors.append({"data": raw, "error": f"El contenedor no tiene capas espaciales: {container}"})
            resolved.extend({"input": raw, "path": lp} for lp in layers)
            continue
        wanted = sub.replace("/", "\\").strip("\\").lower()

        def _matches(layer_path: str) -> bool:
            tail = layer_path[len(container) :].strip("\\").lower()
            return wanted in (tail, tail.split("main.", 1)[-1], tail.rsplit("\\", 1)[-1])

        hit = next((lp for lp in layers if _matches(lp)), None)
        if hit:
            resolved.append({"input": raw, "path": hit})
        else:
            names = sorted(lp[len(container) :].strip("\\") for lp in layers)
            errors.append({"data": raw, "error": f"No hay una capa '{sub}' en {container}. Disponibles: {names[:30]}"})
    return {"resolved": resolved, "errors": errors}


def curated_resolve_datasets(arcpy_module: Any, params: dict) -> Any:
    return resolve_dataset_paths(arcpy_module, params.get("data_paths") or [])


def curated_add_layers_to_project(arcpy_module: Any, params: dict) -> Any:
    import os as _os

    project_path = params["project_path"]
    data_paths = params.get("data_paths") or []
    if not data_paths:
        raise ArcpyDispatchError("data_paths esta vacio: indica al menos una capa/dataset.")
    project, created = _open_or_create_project(arcpy_module, project_path, bool(params.get("create_project", True)))
    map_name = params.get("map_name")
    maps = project.listMaps(map_name) if map_name else project.listMaps()
    target = maps[0] if maps else project.createMap(map_name or "Mapa")
    names = params.get("layer_names") or []
    added: list[dict] = []
    resolution = resolve_dataset_paths(arcpy_module, data_paths)
    errors: list[dict] = list(resolution["errors"])
    per_input: dict[str, int] = {}
    for item in resolution["resolved"]:
        per_input[item["input"]] = per_input.get(item["input"], 0) + 1
    custom = {path: (names[i] if i < len(names) else "") for i, path in enumerate(data_paths)}
    for item in resolution["resolved"]:
        try:
            layer = target.addDataFromPath(_dataset_for_map(arcpy_module, item["path"], project_path))
            wanted_name = custom.get(item["input"]) if per_input[item["input"]] == 1 else ""
            if wanted_name:
                layer.name = wanted_name
            added.append({"data": item["path"], "layer": layer.name})
        except Exception as exc:  # noqa: BLE001 - una capa mala no debe tirar las demas
            errors.append({"data": item["path"], "error": str(exc)})
    if added:
        project.save()
    return {"project": project_path, "created_project": created, "map": target.name, "added": added, "errors": errors}


_ACTIONS: dict[str, Callable[[Any, dict], Any]] = {
    "ping": ping,
    "list_toolbox_members": list_toolbox_members,
    "run_generic_tool": run_generic_tool,
    "curated:create_feature_class": curated_create_feature_class,
    "curated:copy_dataset": curated_copy_dataset,
    "curated:delete_dataset": curated_delete_dataset,
    "curated:buffer_features": curated_buffer_features,
    "curated:clip_features": curated_clip_features,
    "curated:project_features": curated_project_features,
    "curated:list_map_layers": curated_list_map_layers,
    "curated:export_layout": curated_export_layout,
    "curated:add_layers_to_project": curated_add_layers_to_project,
    "curated:resolve_datasets": curated_resolve_datasets,
    "curated:search_tools": curated_search_tools,
    "curated:repair_data_sources": curated_repair_data_sources,
    "curated:define_raster_projection": curated_define_raster_projection,
    "curated:georeference_raster": curated_georeference_raster,
}


def process_job(arcpy_module: Any, job: dict) -> dict:
    """Ejecuta un job ya deserializado y devuelve el envelope de resultado
    (sin escribir a stdout). Separado de :func:`main` para poder probarse
    directamente con un modulo arcpy falso."""
    action = job.get("action")
    handler = _ACTIONS.get(action)
    if handler is None:
        return {
            "ok": False,
            "error": {
                "type": "UnknownAction",
                "message": f"Accion desconocida: {action!r}. Disponibles: {sorted(_ACTIONS)}",
            },
        }

    params = job.get("params") or {}
    try:
        result = handler(arcpy_module, params)
        return {"ok": True, "result": result}
    except (ArcpyDispatchError, ArcpyExecutionError, KeyError) as exc:
        return {"ok": False, "error": {"type": type(exc).__name__, "message": str(exc)}}
    except Exception as exc:  # noqa: BLE001 - nunca dejar un traceback crudo sin capturar
        return {
            "ok": False,
            "error": {"type": type(exc).__name__, "message": str(exc)},
            "traceback": traceback.format_exc(),
        }


def _emit(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, default=str, ensure_ascii=False))
    sys.stdout.write("\n")
    sys.stdout.flush()


def main() -> None:
    """Punto de entrada del subprocess: lee un job JSON de stdin, lo ejecuta
    y escribe el resultado JSON en stdout. Nunca deja escapar una excepcion
    sin convertirla antes en un envelope JSON (Regla 1.1 de captura de traza)."""
    raw = sys.stdin.read()
    try:
        job = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError as exc:
        _emit({"ok": False, "error": {"type": "JobDecodeError", "message": str(exc)}})
        return

    try:
        arcpy_module = _load_arcpy()
    except Exception as exc:  # noqa: BLE001
        _emit({"ok": False, "error": {"type": "ArcpyImportError", "message": str(exc)}})
        return

    _emit(process_job(arcpy_module, job))


if __name__ == "__main__":
    main()
