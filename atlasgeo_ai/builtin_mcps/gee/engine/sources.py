"""De donde sale lo que se exporta o se previsualiza: un id de imagen/tabla (catalogo o asset propio) o el EXPORT de
una receta de fabrica o de un script del Code Editor. gee_export usa solo el id; gee_preview, los dos."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine.op_run_code import _run_code_impl
from atlasgeo_ai.tools import gee_catalog, gee_recipes

DEFAULT_VARIABLE = "EXPORT"
_ASSET_KINDS = {"IMAGE": "image", "TABLE": "table", "FEATURE_COLLECTION": "table", "IMAGE_COLLECTION": "image_collection"}


def source_object(ee: Any, source: str) -> tuple[Any, str | None]:
    """ee.Image / ee.FeatureCollection de un id del catalogo o de un asset propio."""
    card = gee_catalog.get_card(source)
    kind = card.get("type") if card else None
    if kind is None:
        try:
            kind = _ASSET_KINDS.get(str(ee.data.getAsset(source).get("type", "")).upper())
        except Exception:  # noqa: BLE001 - no existe o sin permiso
            return None, f"No encuentro '{source}' en el catalogo de GEE ni entre tus assets (gee_catalog / gee_list_assets)."
    if kind == "image":
        return ee.Image(source), None
    if kind == "table":
        return ee.FeatureCollection(source), None
    return None, (f"'{source}' es una coleccion ({kind}): reducela a una imagen en un script de gee_run_code "
                  f"(guarda el resultado en la variable {DEFAULT_VARIABLE}) y exporta con script_id.")


def script_object(
    script_id: str, variable: str, params: dict[str, Any] | None, bbox: Any, region: str, region_filter: str,
    timeout: float, workspace: str,
) -> tuple[Any, dict[str, Any] | None, str | None]:
    """(objeto, salida del script, error): ejecuta la receta de fabrica o el script del Code Editor y toma su
    variable `variable`. Si es un diccionario {nombre: resultado}, `variable='EXPORT.<nombre>'` elige la entrada (sin
    nombre, la primera). Un script del Code Editor (JavaScript) solo entrega EXPORT; si dibuja ese resultado con
    Map.addLayer, su simbologia vuelve en `run['vis']`."""
    variable, _, key = variable.partition(".")
    if variable != DEFAULT_VARIABLE and not gee_recipes.is_factory(script_id):
        return None, None, (f"Un script del Code Editor entrega su resultado en {DEFAULT_VARIABLE}: usa variable="
                            f"'{DEFAULT_VARIABLE}' o '{DEFAULT_VARIABLE}.<clave>'.")
    run = _run_code_impl("", "", bbox, region, region_filter, timeout, workspace, script_id, params,
                         capture=(variable,))
    if run.get("error"):
        return None, run, f"El script fallo: {run['error']}"
    obj = run.pop("captured", {}).get(variable)
    export_vis = run.pop("export_vis", None) or {}
    if obj is None:
        return None, run, f"El script '{script_id}' no dejo la variable {variable}: asigna ahi lo que quieres exportar."
    if isinstance(obj, dict):
        if not obj:
            return None, run, f"La variable {variable} del script '{script_id}' es un diccionario vacio."
        names = [str(k) for k in obj]
        if key and key not in obj:
            return None, run, f"{variable} no tiene la entrada '{key}'. Tiene: {', '.join(names)}."
        if not key:
            key = names[0]
            run.setdefault("warnings", []).append(
                f"{variable} trae varios resultados ({', '.join(names)}): se usa '{key}'. Elige otro con "
                f"variable='{variable}.<nombre>'.")
        obj = obj[key]
    if export_vis.get(key):
        run["vis"] = export_vis[key]
    return obj, run, None


def resolve(
    ee: Any, source: str, script_id: str, variable: str, params: dict[str, Any] | None, bbox: Any, region: str,
    region_filter: str, timeout: float, workspace: str,
) -> tuple[Any, dict[str, Any] | None, str | None]:
    """(objeto, salida del script o None, error) a partir de `source` o de `script_id`, exactamente uno."""
    source, script_id = (source or "").strip(), (script_id or "").strip()
    if bool(source) == bool(script_id):
        return None, None, ("Indica `source` (id de una imagen o tabla de GEE / asset propio) o `script_id` (receta de "
                            "fabrica o script del Code Editor), uno de los dos.")
    if params is not None and not isinstance(params, dict):
        return None, None, "params debe ser un objeto {nombre: valor}."
    if script_id:
        return script_object(script_id, variable or DEFAULT_VARIABLE, params, bbox, region, region_filter, timeout,
                             workspace)
    obj, err = source_object(ee, source)
    return obj, None, err
