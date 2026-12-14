"""Layer B -- el UNICO modulo de este MCP que importa ``arcpy``.

``arcpy`` solo existe dentro del interprete Python que trae la instalacion de
ArcGIS Pro (separado del venv donde corre AtlasGeo AI). Por eso este modulo se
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

import inspect
import json
import logging
import os
import re
import shutil
import sys
import traceback
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)

_IDENTIFIER_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")

# Modulos de la libreria estandar que un toolbox/tool de arcpy NO debe ser (``arcpy.management.os`` etc.).
_STDLIB_FALLBACK = frozenset({
    "os", "sys", "subprocess", "shutil", "builtins", "importlib", "ctypes", "socket", "io", "pathlib", "posixpath",
    "ntpath", "nt", "posix", "signal", "pickle", "marshal", "tempfile", "glob", "json", "re", "functools", "itertools",
    "collections", "types", "inspect", "runpy", "code", "codeop", "webbrowser", "urllib", "http", "ftplib", "smtplib",
    "multiprocessing", "threading", "asyncio", "operator", "typing", "copy", "warnings", "traceback", "logging",
    "time", "datetime", "random", "math", "string", "platform", "getpass", "pty", "pdb", "winreg", "msvcrt",
})
_STDLIB = frozenset(getattr(sys, "stdlib_module_names", ())) | _STDLIB_FALLBACK

# Extension de licencia que exige cada toolbox (se pide antes y se devuelve en `finally`).
_TOOLBOX_EXTENSIONS = {"sa": "Spatial", "ddd": "3D", "ia": "ImageAnalyst", "na": "Network"}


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
            f"No se pudo importar 'arcpy' en {sys.executable} ({type(exc).__name__}: {exc}). "
            "Verifica que ARCPY_PYTHON_PATH apunte al python.exe de la instalacion de ArcGIS Pro "
            "(p. ej. envs\\arcgispro-py3\\python.exe), no al venv de AtlasGeo AI, y que Pro tenga licencia activa."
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


def _owner_root(obj: Any) -> str:
    """Modulo raiz que define `obj` (``__name__`` si es modulo; si no, ``__module__``). '' si no se sabe."""
    name = obj.__name__ if inspect.ismodule(obj) else getattr(obj, "__module__", None)
    return str(name or "").split(".")[0]


def _resolve_toolbox(arcpy_module: Any, toolbox: str) -> Any:
    toolbox = validate_identifier(toolbox, "toolbox")
    submodule = getattr(arcpy_module, toolbox, None)
    if submodule is None:
        raise ArcpyDispatchError(f"El toolbox 'arcpy.{toolbox}' no existe.")
    # Debe ser un modulo/namespace propio de arcpy, no un modulo del sistema reexportado (os, sys, subprocess...).
    if _owner_root(submodule) in _STDLIB:
        raise ArcpyDispatchError(f"'arcpy.{toolbox}' no es un toolbox de arcpy (es el modulo '{_owner_root(submodule)}').")
    return submodule


def _resolve_tool(toolbox_module: Any, toolbox: str, tool_name: str) -> Callable[..., Any]:
    tool_name = validate_identifier(tool_name, "tool_name")
    fn = getattr(toolbox_module, tool_name, None)
    if fn is None or not callable(fn) or inspect.ismodule(fn):
        raise ArcpyDispatchError(f"'arcpy.{toolbox}.{tool_name}' no existe o no es invocable.")
    if _owner_root(fn) in _STDLIB:
        raise ArcpyDispatchError(
            f"'arcpy.{toolbox}.{tool_name}' no es una funcion de arcpy (viene de '{_owner_root(fn)}')."
        )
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


def _clean(text: Any) -> str:
    """Texto de arcpy sin las marcas BOM que antepone a cada linea de un traceback de una caja de Python."""
    return str(text).replace("﻿", "")


def _gp_messages(arcpy_module: Any, severity: int | None = None) -> str:
    """Mensajes del ultimo geoproceso (``severity=2`` solo errores). '' si arcpy no los expone."""
    getter = getattr(arcpy_module, "GetMessages", None)
    if not callable(getter):
        return ""
    try:
        return _clean((getter() if severity is None else getter(severity)) or "").strip()
    except Exception:  # noqa: BLE001 - los mensajes son informativos
        return ""


def _extensions_for(toolbox: str, requested: Any) -> list[str]:
    """Extensiones a pedir: las indicadas por el llamador + la que implica el toolbox (sa -> Spatial...)."""
    names: list[str] = []
    for ext in list(requested or []):
        if isinstance(ext, str) and ext.strip() and ext.strip() not in names:
            names.append(ext.strip())
    implied = _TOOLBOX_EXTENSIONS.get(toolbox)
    if implied and implied not in names:
        names.append(implied)
    return names


_ONE_SHOT_PROCESS = False      # lo activa main(): el subprocess vive solo lo que dura un job


def _is_lazy_raster(result: Any) -> bool:
    """``arcpy.Raster`` temporal (resultado de ``arcpy.sa``): tiene ``save`` y no es un ``Result`` de geoproceso."""
    return callable(getattr(result, "save", None)) and not callable(getattr(result, "getOutput", None))


def _persist_lazy_raster(result: Any, out_raster: Any, toolbox: str, tool_name: str) -> Any:
    """Guarda el ``Raster`` temporal en ``out_raster``; el llamador suelta la referencia ANTES de devolver la licencia.

    Devolver la extension (``CheckInExtension``) con un ``Raster`` de algebra de mapas aun vivo provoca una violacion de
    acceso (0xC0000005) que mata el worker sin dejar JSON. Sin ``out_raster`` se rechaza con un mensaje claro.
    """
    if not out_raster:
        raise ArcpyExecutionError(
            f"arcpy.{toolbox}.{tool_name} devuelve un raster temporal: indica donde guardarlo con el parametro "
            "'out_raster' (ruta dentro de un workspace permitido)."
        )
    try:
        result.save(str(out_raster))
    except Exception as exc:  # encapsulado en el envelope JSON
        raise ArcpyExecutionError(f"arcpy.{toolbox}.{tool_name}: no se pudo guardar el raster en {out_raster!r}: {exc}") from exc
    return {"out_raster": str(out_raster)}


# Contenedores donde arcpy escribe "dentro" (la capa no es un archivo): su carpeta no se crea.
_CONTAINER_RE = re.compile(r"\.(gdb|gpkg|sde|sqlite)([\\/]|$)", re.IGNORECASE)


def _ensure_output_folders(tool_params: dict) -> None:
    """Crea la carpeta de cada salida (`out_*`) que aun no existe: arcpy no la crea y falla con ERROR 000210. Las
    rutas ya pasaron por PathGuard en el servidor; no se toca nada dentro de una .gdb o un .gpkg."""
    for key, value in tool_params.items():
        if not key.lower().startswith("out") or not isinstance(value, str) or not value.strip():
            continue
        if _CONTAINER_RE.search(value) or not (os.path.isabs(value) or value.startswith("\\\\")):
            continue
        folder = os.path.dirname(value)
        if folder and not os.path.isdir(folder):
            os.makedirs(folder, exist_ok=True)


def run_generic_tool(arcpy_module: Any, params: dict) -> Any:
    """Despacha ``arcpy.<toolbox>.<tool_name>(**tool_params)``.

    ``params`` debe contener ``toolbox`` (str), ``tool_name`` (str) y
    opcionalmente ``params`` (dict) con los argumentos de la funcion y ``extensions`` (list[str]) con
    licencias a reservar (se deducen tambien del toolbox: sa->Spatial, ddd->3D, ia->ImageAnalyst). Las carpetas de
    las salidas que faltan se crean. Los
    nombres se validan con :func:`validate_identifier` antes de usarse en
    ``getattr`` (nunca se pasa un valor crudo del usuario a ``getattr``).
    """
    toolbox = params.get("toolbox")
    tool_name = params.get("tool_name")
    tool_params = params.get("params") or {}

    toolbox_module = _resolve_toolbox(arcpy_module, toolbox)
    fn = _resolve_tool(toolbox_module, toolbox, tool_name)

    checked_out: list[str] = []
    check_out = getattr(arcpy_module, "CheckOutExtension", None)
    check_in = getattr(arcpy_module, "CheckInExtension", None)
    try:
        for ext in _extensions_for(toolbox, params.get("extensions")):
            if not callable(check_out):
                break
            status = check_out(ext)
            if str(status) not in ("CheckedOut", "AlreadyInitialized"):
                raise ArcpyExecutionError(f"No se pudo reservar la extension '{ext}': {status}")
            checked_out.append(ext)

        # Las funciones de algebra de mapas (``arcpy.sa``) devuelven un ``Raster`` temporal que se evalua en
        # diferido: ``out_raster`` (opcional, no es argumento de la funcion) indica donde guardarlo.
        tool_params = dict(tool_params)
        out_raster = tool_params.pop("out_raster", None) if toolbox == "sa" else None
        _ensure_output_folders({**tool_params, **({"out_raster": out_raster} if out_raster else {})})
        try:
            result = fn(**tool_params)
            if _is_lazy_raster(result):
                lazy, result = result, None
                try:
                    result = _persist_lazy_raster(lazy, out_raster, toolbox, tool_name)
                finally:
                    del lazy       # sin referencias vivas al Raster antes de CheckInExtension
        except ArcpyExecutionError:
            raise
        except TypeError as exc:
            raise ArcpyDispatchError(
                f"Argumentos invalidos para arcpy.{toolbox}.{tool_name}: {exc}"
            ) from exc
        except Exception as exc:  # encapsulado en el envelope JSON
            detail = _gp_messages(arcpy_module, 2)
            raise ArcpyExecutionError(
                f"arcpy.{toolbox}.{tool_name} fallo: {_clean(exc)}" + (f" | GetMessages(2): {detail}" if detail else "")
            ) from exc
        messages = _gp_messages(arcpy_module)
    finally:
        # En el worker de un solo job NO se devuelve la licencia: ``arcpy.CheckInExtension`` provoca una violacion de
        # acceso (0xC0000005) en ArcGIS Pro 3.3 que mata el proceso sin dejar JSON, y la licencia se libera al salir.
        if callable(check_in) and not _ONE_SHOT_PROCESS:
            for ext in checked_out:
                try:
                    check_in(ext)
                except Exception:  # noqa: BLE001 - devolver la licencia es best-effort
                    log.debug("devolver la licencia es best-effort", exc_info=True)

    coerced = coerce_result(result)
    if not messages:
        return coerced
    if isinstance(coerced, dict):
        return {**coerced, "messages": messages}
    return {"result": coerced, "messages": messages}


def _safe_getattr(obj: Any, name: str) -> Any:
    """getattr que nunca lanza: algunas propiedades de arcpy fallan segun licencia/entorno."""
    try:
        return getattr(obj, name, None)
    except Exception:  # noqa: BLE001 - una propiedad rota no debe abortar el listado/busqueda
        return None


def list_toolbox_members(arcpy_module: Any, params: dict) -> dict:
    """Lista los toolboxes (submodulos de primer nivel de arcpy) o las funciones/tools de uno.

    Por defecto, sin ``toolbox``, solo devuelve NOMBRES de toolboxes (modulos propios de arcpy). Con ``toolbox``
    devuelve sus miembros; ``prefix`` filtra por prefijo (sin distinguir mayusculas) y ``limit`` acota la
    cantidad (``total`` y ``truncated`` indican si hubo recorte).
    """
    toolbox = params.get("toolbox")
    prefix = str(params.get("prefix") or "").strip().lower()
    try:
        limit = int(params.get("limit") or 0)
    except (TypeError, ValueError):
        limit = 0

    def _finish(names: list[str]) -> tuple[list[str], dict]:
        if prefix:
            names = [n for n in names if n.lower().startswith(prefix)]
        total = len(names)
        if limit > 0:
            names = names[:limit]
        return names, {"total": total, "truncated": total > len(names)}

    if not toolbox:
        candidates = [n for n in dir(arcpy_module) if not n.startswith("_") and n[:1].isalpha()]
        modules = [
            n for n in candidates
            if inspect.ismodule(_safe_getattr(arcpy_module, n)) and n not in _STDLIB
        ]
        names, meta = _finish(sorted(modules or [n for n in candidates if n not in _STDLIB]))
        return {"toolboxes": names, **meta}

    toolbox_module = _resolve_toolbox(arcpy_module, toolbox)
    names, meta = _finish(sorted(n for n in dir(toolbox_module) if not n.startswith("_")))
    return {"toolbox": toolbox, "members": names, **meta}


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


_GPKG_RE = re.compile(r"^(?P<gpkg>.*?\.gpkg)(?:[\\/].*)?$", re.IGNORECASE)

_WRITE_HINTS = {
    "000210": "el destino no se pudo crear",
    "000208": "el destino no se pudo crear",
    "010672": "el destino no admite enteros de 64 bits (los shapefile no los soportan; un GeoPackage de origen trae `fid`/OBJECTID de 64 bits)",
    "002809": "un campo (p. ej. OBJECTID de un GeoPackage) no es compatible con el destino",
}


def _prepare_output(arcpy_module: Any, out_path: Any) -> None:
    """Si el destino cae dentro de un .gpkg que aun no existe, lo crea (ArcGIS no crea el .gpkg solo al escribir
    ``<gpkg>/capa``: falla con ERROR 000210)."""
    match = _GPKG_RE.match(str(out_path or ""))
    if not match:
        return
    gpkg = match.group("gpkg")
    if os.path.exists(gpkg):
        return
    os.makedirs(os.path.dirname(gpkg) or ".", exist_ok=True)
    arcpy_module.management.CreateSQLiteDatabase(gpkg, "GEOPACKAGE")


def _explain_write_error(exc: Exception, out_path: Any) -> Exception:
    """Anade al error de escritura de arcpy una pista accionable sobre el formato de destino."""
    text = str(exc)
    code = next((c for c in _WRITE_HINTS if c in text), None)
    if code is None:
        return exc
    target = str(out_path or "")
    advice = ("Escribe el resultado en una geodatabase (.gdb) o en un GeoPackage (.gpkg); evita shapefile (.shp) "
              "cuando el origen viene de un GeoPackage.")
    return ArcpyExecutionError(f"{text.strip()} | Destino {target!r}: {_WRITE_HINTS[code]}. {advice}")


def _write_output(arcpy_module: Any, out_path: Any, call: Callable[[], Any]) -> Any:
    """Prepara el destino (crea el .gpkg si falta), ejecuta ``call`` y devuelve su resultado coercido a JSON."""
    _prepare_output(arcpy_module, out_path)
    try:
        return coerce_result(call())
    except Exception as exc:  # se re-lanza con una pista, o tal cual
        wrapped = _explain_write_error(exc, out_path)
        if wrapped is exc:
            raise
        raise wrapped from exc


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
    return _write_output(arcpy_module, out_path, lambda: arcpy_module.management.CreateFeatureclass(**kwargs))


def curated_copy_dataset(arcpy_module: Any, params: dict) -> Any:
    _prepare_output(arcpy_module, params["out_path"])
    try:
        result = arcpy_module.management.Copy(in_data=params["in_path"], out_data=params["out_path"])
        return coerce_result(result)
    except Exception as exc:  # se reintenta por conversion solo si es el limite de Copy
        if "000979" not in str(exc):          # "Cannot copy between different workspaces"
            raise
        first_error = exc
    if not params.get("convert"):
        raise ArcpyExecutionError(
            f"{first_error} | Copy de ArcGIS no cruza workspaces. Opciones: db_migrate (GeoPackage/PostGIS <-> gdb), "
            "QGIS gdal:convertformat, o repite copy_dataset con convert=true para la conversion nativa de arcpy."
        ) from first_error
    # Conversion opcional (convert=true): segun el tipo de dato.
    src, dst = params["in_path"], params["out_path"]
    try:
        kind = str(getattr(arcpy_module.Describe(src), "dataType", "") or "")
        if kind in ("FeatureClass", "FeatureLayer", "ShapeFile"):
            result = arcpy_module.conversion.ExportFeatures(src, dst)
        elif kind in ("Table", "TableView"):
            result = arcpy_module.conversion.ExportTable(src, dst)
        elif kind in ("RasterDataset", "RasterLayer", "RasterBand"):
            result = arcpy_module.management.CopyRaster(src, dst)
        else:
            raise first_error
    except Exception as exc:
        wrapped = _explain_write_error(exc, dst)
        raise ArcpyExecutionError(f"Copy fallo ({first_error}) y la conversion alternativa tambien: {wrapped}") from exc
    return coerce_result(result)


def _gpkg_layer_name(name: str) -> str:
    """Nombre valido de capa en un GeoPackage: letras, digitos y _, sin empezar por digito."""
    clean = re.sub(r"[^A-Za-z0-9_]+", "_", str(name)).strip("_") or "capa"
    return clean if not clean[0].isdigit() else f"c_{clean}"


def curated_export_layers_to_gpkg(arcpy_module: Any, params: dict) -> Any:
    """Escribe varias clases de entidad como capas de UN solo GeoPackage (`<gpkg>\\main.<capa>`)."""
    gpkg = params["gpkg_path"]
    if params.get("overwrite") and os.path.exists(gpkg):
        arcpy_module.management.Delete(gpkg)
    if not os.path.exists(gpkg):
        os.makedirs(os.path.dirname(gpkg) or ".", exist_ok=True)
        arcpy_module.management.CreateSQLiteDatabase(gpkg, "GEOPACKAGE")
    written: list[str] = []
    errors: list[dict] = []
    for item in params.get("items") or []:
        name = _gpkg_layer_name(item.get("name") or os.path.splitext(os.path.basename(str(item["path"])))[0])
        try:
            # Sin prefijo ``main.``: con el prefijo, la 2.a capa que se anade a un GPKG ya existente falla (ERROR 000210).
            arcpy_module.conversion.ExportFeatures(item["path"], f"{gpkg}\\{name}")
            written.append(name)
        except Exception as exc:  # noqa: BLE001 - una capa mala no tumba las demas
            errors.append({"item": name, "error": str(exc)})
    status = "ok" if written and not errors else ("parcial" if written else "error")
    return {"status": status, "gpkg": gpkg, "layers": written, "errors": errors}


def curated_delete_dataset(arcpy_module: Any, params: dict) -> Any:
    result = arcpy_module.management.Delete(in_data=params["path"])
    return coerce_result(result)


def curated_buffer_features(arcpy_module: Any, params: dict) -> Any:
    return _write_output(arcpy_module, params["out_path"], lambda: arcpy_module.analysis.Buffer(
        in_features=params["in_path"],
        out_feature_class=params["out_path"],
        buffer_distance_or_field=params["distance"],
    ))


def curated_clip_features(arcpy_module: Any, params: dict) -> Any:
    return _write_output(arcpy_module, params["out_path"], lambda: arcpy_module.analysis.Clip(
        in_features=params["in_path"],
        clip_features=params["clip_path"],
        out_feature_class=params["out_path"],
    ))


def curated_project_features(arcpy_module: Any, params: dict) -> Any:
    return _write_output(arcpy_module, params["out_path"], lambda: arcpy_module.management.Project(
        in_dataset=params["in_path"],
        out_dataset=params["out_path"],
        out_coor_system=params["out_coor_system"],
    ))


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


def _index_cache_file(arcpy_module: Any) -> Path | None:
    """Archivo de cache del indice de herramientas, por version de arcpy. None si no hay version."""
    version = None
    try:
        version = (arcpy_module.GetInstallInfo() or {}).get("Version")
    except Exception:  # noqa: BLE001
        log.debug("_index_cache_file: fallo no critico ignorado", exc_info=True)
    if not version:
        return None
    override = os.environ.get("ATLASGEO_ARCPY_INDEX_CACHE_DIR", "").strip()
    if override:
        base = Path(override)
    else:
        from atlasgeo_ai.paths import cache_dir

        base = cache_dir()
    safe = re.sub(r"[^0-9A-Za-z._-]", "_", str(version))
    return base / f"arcpy_tools_index_{safe}.json"


def _build_tool_index(arcpy_module: Any) -> list[dict]:
    """Indice plano [{toolbox, tool_name, doc}] de las funciones de los toolboxes de primer nivel."""
    index: list[dict] = []
    for toolbox_name in dir(arcpy_module):
        if toolbox_name.startswith("_") or not toolbox_name[:1].isalpha() or toolbox_name in _STDLIB:
            continue
        toolbox_module = _safe_getattr(arcpy_module, toolbox_name)
        if toolbox_module is None:
            continue
        try:
            members = dir(toolbox_module)
        except Exception:  # noqa: BLE001
            continue
        for tool_name in members:
            if tool_name.startswith("_"):
                continue
            fn = _safe_getattr(toolbox_module, tool_name)
            if fn is None or not callable(fn):
                continue
            try:
                doc = (getattr(fn, "__doc__", "") or "").strip()
            except Exception:  # noqa: BLE001
                doc = ""
            index.append({"toolbox": toolbox_name, "tool_name": tool_name, "doc": doc[:600]})
    return index


def _load_tool_index(arcpy_module: Any) -> list[dict]:
    cache = _index_cache_file(arcpy_module)
    if cache is not None and cache.is_file():
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            if isinstance(data, list) and data:
                return data
        except (OSError, ValueError):
            pass
    index = _build_tool_index(arcpy_module)
    if cache is not None and index:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache.with_suffix(".tmp")
            tmp.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
            tmp.replace(cache)
        except OSError:
            pass
    return index


def curated_search_tools(arcpy_module: Any, params: dict) -> dict:
    """Busca herramientas de geoprocesamiento por nombre o por su docstring en todos los toolboxes de
    primer nivel de arcpy (equivalente a ``search_geoprocessing_tools`` del MCP de QGIS). El indice se
    cachea en disco por version de arcpy (la primera busqueda en frio es lenta)."""
    query = str(params.get("query") or "").strip().lower()
    if not query:
        raise ArcpyDispatchError("query es obligatorio.")
    matches: list[dict] = []
    for entry in _load_tool_index(arcpy_module):
        # Cache en disco corrupta o de otra version: las entradas raras se saltan en vez de romper la busqueda.
        if not isinstance(entry, dict) or not isinstance(entry.get("tool_name"), str) or not isinstance(entry.get("toolbox"), str):
            continue
        doc = entry.get("doc") if isinstance(entry.get("doc"), str) else ""
        name_hit = query in entry["tool_name"].lower()
        if not (name_hit or query in doc.lower()):
            continue
        snippet = doc.splitlines()[0][:160] if doc else ""
        matches.append({"toolbox": entry["toolbox"], "tool_name": entry["tool_name"], "doc": snippet,
                        "name_match": name_hit})
    matches.sort(key=lambda m: (not m.pop("name_match"), m["toolbox"], m["tool_name"]))
    return {"query": params.get("query"), "total": len(matches), "matches": matches[:50]}


# Docstring de una herramienta de arcpy: "Tool_toolbox(params)\n\n  descripcion\n\n INPUTS:\n  param (Tipo):\n      texto"
# (obligatorio entre parentesis, opcional entre llaves: "dissolve_field {Field}:"); el texto va mas indentado.
_DOC_SECTION = re.compile(r"^\s*(INPUTS|OUTPUTS|DERIVED OUTPUTS)\s*:\s*$", re.I)
_DOC_PARAM = re.compile(r"^(\s*)([A-Za-z]\w*)\s*(?:\(([^)]*)\)|\{([^}]*)\})\s*:\s*$")
TOOL_DESCRIPTION_CHARS = 800
PARAM_DESCRIPTION_CHARS = 300


def parse_tool_doc(doc: str) -> dict[str, Any]:
    """Firma, descripcion y parametros (nombre, tipo, si es entrada o salida y descripcion) del docstring de arcpy."""
    lines = (doc or "").strip().splitlines()
    usage = lines[0].strip() if lines else ""
    description: list[str] = []
    params: list[dict[str, Any]] = []
    section = ""
    indent = -1                                       # sangria de los parametros (la del primero)
    for line in lines[1:]:
        header = _DOC_SECTION.match(line)
        if header:
            section = "OUTPUT" if "OUTPUT" in header.group(1).upper() else "INPUT"
            continue
        param = _DOC_PARAM.match(line) if section else None
        if param and indent in (-1, len(param.group(1))):
            indent = len(param.group(1))
            params.append({"name": param.group(2), "type": (param.group(3) or param.group(4) or "").strip(),
                           "direction": section, "required": param.group(3) is not None, "description": ""})
        elif section and params and line.strip():
            params[-1]["description"] = f"{params[-1]['description']} {line.strip()}".strip()
        elif not section and line.strip():
            description.append(line.strip())
    for p in params:
        p["description"] = p["description"][:PARAM_DESCRIPTION_CHARS]
    return {"usage": usage, "description": " ".join(description)[:TOOL_DESCRIPTION_CHARS], "parameters": params}


def curated_tool_details(arcpy_module: Any, params: dict) -> dict:
    """Que hace una herramienta de arcpy y sus parametros (de su propia documentacion), para llamarla bien con
    run_arcpy_tool (equivalente a ``get_algorithm_details`` del MCP de QGIS)."""
    toolbox = params.get("toolbox")
    tool_name = params.get("tool_name")
    fn = _resolve_tool(_resolve_toolbox(arcpy_module, toolbox), toolbox, tool_name)
    details = parse_tool_doc(getattr(fn, "__doc__", "") or "")
    return {"toolbox": toolbox, "tool_name": tool_name, "name": f"{toolbox}.{tool_name}", **details,
            "run_with": f"run_arcpy_tool(toolbox='{toolbox}', tool_name='{tool_name}', params={{...}})"}


def _layer_sources(project: Any) -> dict[str, str]:
    """{mapa/capa: dataSource} de las capas/tablas del proyecto (para detectar si el reemplazo cambio algo)."""
    sources: dict[str, str] = {}
    for m in project.listMaps():
        for layer in m.listLayers():
            try:
                if layer.supports("DATASOURCE"):
                    sources[f"{m.name}/{layer.name}"] = str(getattr(layer, "dataSource", ""))
            except Exception:  # noqa: BLE001
                continue
    return sources


def curated_repair_data_sources(arcpy_module: Any, params: dict) -> Any:
    """Repara rutas de datos rotas en un proyecto .aprx reemplazando ``old_path`` por ``new_path`` en
    todas las capas/tablas del proyecto (``ArcGISProject.updateConnectionProperties``), y reporta las
    que sigan rotas tras el reemplazo. Guarda SOLO si alguna fuente de datos cambio."""
    project = arcpy_module.mp.ArcGISProject(params["project_path"])
    before = _layer_sources(project)
    project.updateConnectionProperties(params["old_path"], params["new_path"])
    still_broken = []
    for m in project.listMaps():
        for layer in m.listLayers():
            if layer.supports("DATASOURCE") and getattr(layer, "isBroken", False):
                still_broken.append({"map": m.name, "layer": layer.name})
    changed = _layer_sources(project) != before
    if changed:
        project.save()
    return {"still_broken": still_broken, "repaired": not still_broken, "changed": changed, "saved": changed}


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
    normalized = str(out_path).rstrip("/\\")
    folder, name = os.path.split(normalized)
    if not name:
        raise ArcpyDispatchError(f"out_path invalido, falta el nombre del dataset: {out_path!r}")
    if not folder:
        raise ArcpyDispatchError(f"out_path invalido, falta la carpeta/gdb destino: {out_path!r}")
    return folder, name


# ---------------------------------------------------------------------------
# Proyectos .aprx sin sesion grafica: crear un proyecto en blanco y cargarle capas
# (shp, gdb, raster, LAS...). arcpy NO puede inyectar capas en una ventana de Pro ya
# abierta ("CURRENT" solo existe dentro de Pro): se escribe el .aprx y se abre en Pro.
# ---------------------------------------------------------------------------

_LAS_EXTS = (".las", ".laz", ".zlas")


def _blank_aprx(arcpy_module: Any) -> Any:
    """Blank.aprx que trae la propia instalacion de ArcGIS Pro (no hay plantillas .aptx)."""
    info = {}
    try:
        info = arcpy_module.GetInstallInfo() or {}
    except Exception:  # noqa: BLE001
        log.debug("_blank_aprx: fallo no critico ignorado", exc_info=True)
    root = Path(str(info.get("InstallDir") or ""))
    candidate = root / "Resources" / "ArcToolBox" / "Services" / "routingservices" / "data" / "Blank.aprx"
    if candidate.is_file():
        return candidate
    hits = list(root.glob("Resources/**/Blank.aprx")) if root.is_dir() else []
    if hits:
        return hits[0]
    raise ArcpyDispatchError("No se encontro Blank.aprx en la instalacion de ArcGIS Pro; indica un proyecto existente.")


def _open_or_create_project(arcpy_module: Any, project_path: str, create: bool = True) -> tuple[Any, bool]:
    if not str(project_path).lower().endswith(".aprx"):
        raise ArcpyDispatchError(f"project_path debe terminar en .aprx: {project_path!r}")
    if os.path.isfile(project_path):
        return arcpy_module.mp.ArcGISProject(project_path), False
    if not create:
        raise ArcpyDispatchError(f"No existe el proyecto: {project_path}")
    folder = os.path.dirname(project_path)
    os.makedirs(folder, exist_ok=True)
    shutil.copy2(str(_blank_aprx(arcpy_module)), project_path)
    project = arcpy_module.mp.ArcGISProject(project_path)
    stem = os.path.splitext(os.path.basename(project_path))[0]
    gdb = os.path.join(folder, stem + ".gdb")
    try:
        if not os.path.isdir(gdb):
            arcpy_module.management.CreateFileGDB(folder, stem + ".gdb")
        project.defaultGeodatabase = gdb
        project.save()
    except Exception:  # noqa: BLE001 - el proyecto sirve igual sin gdb por defecto
        log.debug("el proyecto sirve igual sin gdb por defecto", exc_info=True)
    return project, True


def _dataset_for_map(arcpy_module: Any, data_path: str, project_path: str) -> str:
    """LAS/LAZ no se anaden tal cual: ArcGIS Pro los usa como LAS dataset (.lasd)."""
    if not str(data_path).lower().endswith(_LAS_EXTS):
        return data_path
    lasd_dir = os.path.join(os.path.dirname(project_path), "lasd")
    os.makedirs(lasd_dir, exist_ok=True)
    lasd = os.path.join(lasd_dir, os.path.splitext(os.path.basename(data_path))[0] + ".lasd")
    if not os.path.isfile(lasd):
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
    if os.path.exists(path):
        return True
    try:
        return bool(arcpy_module.Exists(path))
    except Exception:  # noqa: BLE001
        return False


def _container_datasets(arcpy_module: Any, container: str) -> list[str]:
    """Rutas de catalogo VALIDAS (las que acepta addDataFromPath, p. ej. '...\\a.gpkg\\main.capa') de las capas del contenedor."""
    found: list[str] = []
    for root, _dirs, names in arcpy_module.da.Walk(container, datatype=["FeatureClass", "RasterDataset"]):
        found.extend(os.path.join(root, n) for n in names)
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


_MODEL_ALIAS = "atlaswf"     # alias propio al importar la caja: no choca con los toolboxes de arcpy
_TOOLBOX_SUFFIXES = (".atbx", ".tbx", ".pyt")
_PLACEHOLDER_OUTPUT = r"memory\atlasgeoai_{}"    # salida de prueba de una tool sin destino indicado (en RAM)


def curated_run_toolbox_tool(arcpy_module: Any, params: dict) -> dict:
    """Ejecuta una herramienta (modelo de ModelBuilder o script) de una caja del usuario (.atbx/.tbx) o de la caja
    AtlasGeo-AI (.pyt) TAL CUAL: ``arcpy.ImportToolbox(caja, alias)`` y ``<alias>.<herramienta>(**params)``. El
    servidor ya valido las rutas; ``alias`` es opcional (por defecto uno propio que no choca con arcpy)."""
    toolbox = str(params.get("toolbox") or "")
    tool = validate_identifier(params.get("tool"), "tool")
    alias = validate_identifier(params.get("alias") or _MODEL_ALIAS, "alias")
    if not toolbox.lower().endswith(_TOOLBOX_SUFFIXES):
        raise ArcpyDispatchError(f"No es una caja de herramientas ({', '.join(_TOOLBOX_SUFFIXES)}): {toolbox!r}")
    try:
        module = arcpy_module.ImportToolbox(toolbox, alias)
    except Exception as exc:  # encapsulado en el envelope JSON
        raise ArcpyExecutionError(f"ArcGIS Pro no pudo importar la caja {toolbox}: {exc}") from exc
    fn = getattr(module, tool, None) or getattr(arcpy_module, f"{tool}_{alias}", None)
    if fn is None or not callable(fn):
        names = sorted(n for n in dir(module) if not n.startswith("_")) if module is not None else []
        raise ArcpyDispatchError(f"La caja no tiene la herramienta '{tool}'. Tiene: {names}")
    try:
        result = fn(**dict(params.get("params") or {}))
    except TypeError as exc:
        raise ArcpyDispatchError(f"Parametros invalidos para {tool}: {exc}") from exc
    except Exception as exc:
        detail = _gp_messages(arcpy_module, 2)
        raise ArcpyExecutionError(f"{tool} fallo: {_clean(exc)}" + (f" | GetMessages(2): {detail}" if detail else "")) from exc
    return {"tool": tool, "toolbox": toolbox, "result": coerce_result(result), "messages": _gp_messages(arcpy_module)}


def _describe_parameter(parameter: Any) -> dict:
    return {"name": parameter.name, "description": parameter.displayName, "type": parameter.datatype,
            "optional": parameter.parameterType != "Required", "direction": parameter.direction}


def validate_atlasgeo_tool(arcpy_module: Any, params: dict) -> dict:
    """Valida una tool nueva de la caja AtlasGeo-AI antes de instalarla: ``toolbox`` es una copia de la caja en una
    carpeta temporal junto al ``.py`` de la tool. La carga con la misma regla que la caja (``load_tools``), lee sus
    parametros y la ejecuta con los de prueba; una salida obligatoria sin valor va a ``memory``."""
    import runpy

    toolbox = Path(str(params.get("toolbox") or ""))
    name = validate_identifier(params.get("tool"), "tool")
    loaded = runpy.run_path(str(toolbox))
    tool_class = next((t for t in loaded["TOOLS"] if t.__name__ == name), None)
    if tool_class is None:
        error = loaded["ERRORS"].get(f"{name}.py", f"la caja no tiene la herramienta {name}")
        raise ArcpyDispatchError(error)
    definitions = list(tool_class().getParameterInfo() or [])
    values = dict(params.get("parameters") or {})
    inputs = [d for d in definitions if d.direction == "Input"]
    missing = [d.name for d in inputs if d.parameterType == "Required" and d.name not in values]
    unknown = sorted(set(values) - {d.name for d in definitions})
    if missing or unknown:
        raise ArcpyDispatchError(f"parametros de prueba incompletos o desconocidos: faltan {missing}, sobran {unknown}"
                                 f"; acepta {[_describe_parameter(d) for d in inputs]}")
    for d in definitions:
        if d.direction == "Output" and d.parameterType == "Required":
            values.setdefault(d.name, _PLACEHOLDER_OUTPUT.format(d.name))
    run = curated_run_toolbox_tool(arcpy_module, {"toolbox": str(toolbox), "tool": name, "alias": params.get("alias"),
                                                  "params": values})
    tool = tool_class()
    return {
        "status": "ok", "name": name, "display_name": getattr(tool, "label", name),
        "group": getattr(tool, "group", "") or "",
        "description": getattr(tool, "description", "") or getattr(tool, "label", name),
        "parameters": [_describe_parameter(d) for d in inputs],
        "outputs": [_describe_parameter(d) for d in definitions if d.direction == "Output"],
        "result": run["result"], "messages": run["messages"],
    }


def run_code(arcpy_module: Any, params: dict) -> dict:
    """run_arcpy_code sin ventana: el codigo (ya revisado por server.py) corre aqui, con `project` (.aprx) opcional.
    Lo que imprime se captura (no ensucia el frame JSON de stdout)."""
    from arcgis_mcp import code_runner

    code = params.get("code")
    if not isinstance(code, str) or not code.strip():
        raise ArcpyDispatchError("run_code necesita 'code'.")
    project = arcpy_module.mp.ArcGISProject(params["project"]) if params.get("project") else None
    # Un fallo del codigo vuelve como resultado ({ok: False, error, traceback, output}), igual que en vivo.
    return code_runner.run(code, params.get("args") or {}, arcpy_module, project=project)


_ACTIONS: dict[str, Callable[[Any, dict], Any]] = {
    "ping": ping,
    "run_code": run_code,
    "list_toolbox_members": list_toolbox_members,
    "run_generic_tool": run_generic_tool,
    "curated:create_feature_class": curated_create_feature_class,
    "curated:copy_dataset": curated_copy_dataset,
    "curated:export_layers_to_gpkg": curated_export_layers_to_gpkg,
    "curated:delete_dataset": curated_delete_dataset,
    "curated:buffer_features": curated_buffer_features,
    "curated:clip_features": curated_clip_features,
    "curated:project_features": curated_project_features,
    "curated:list_map_layers": curated_list_map_layers,
    "curated:export_layout": curated_export_layout,
    "curated:add_layers_to_project": curated_add_layers_to_project,
    "curated:resolve_datasets": curated_resolve_datasets,
    "curated:search_tools": curated_search_tools,
    "curated:tool_details": curated_tool_details,
    "curated:repair_data_sources": curated_repair_data_sources,
    "curated:define_raster_projection": curated_define_raster_projection,
    "curated:georeference_raster": curated_georeference_raster,
    "curated:run_toolbox_tool": curated_run_toolbox_tool,
    "validate_atlasgeo_tool": validate_atlasgeo_tool,
}


def process_job(arcpy_module: Any, job: dict) -> dict:
    """Ejecuta un job ya deserializado y devuelve el envelope de resultado
    (sin escribir a stdout). Separado de :func:`main` para poder probarse
    directamente con un modulo arcpy falso."""
    if not isinstance(job, dict):
        return {"ok": False, "error": {"type": "JobDecodeError", "message": "El job debe ser un objeto JSON."}}
    action = job.get("action")
    handler = _ACTIONS.get(action) if isinstance(action, str) else None
    if handler is None:
        return {
            "ok": False,
            "error": {
                "type": "UnknownAction",
                "message": f"Accion desconocida: {action!r}. Disponibles: {sorted(_ACTIONS)}",
            },
        }

    params = job.get("params") or {}
    if not isinstance(params, dict):
        return {"ok": False, "error": {"type": "JobDecodeError", "message": "params debe ser un objeto JSON."}}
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
    # Consola de Windows: sin esto stdin/stdout usan cp1252 y las rutas/atributos con acentos o enie se corrompen.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    global _ONE_SHOT_PROCESS
    _ONE_SHOT_PROCESS = True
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
