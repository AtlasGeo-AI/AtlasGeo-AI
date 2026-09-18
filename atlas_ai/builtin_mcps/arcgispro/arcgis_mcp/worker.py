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
