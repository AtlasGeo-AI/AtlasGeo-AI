# ==============================================================================
# SCRIPT_ID: gateway_workflow_fields
# DESCRIPTION: Como muestra el editor visual de workflows cada campo de una tool (solo presentacion: ni la tool ni
#   la receta cambian). Oculta lo que la receta ya maneja o no debe ir en ella, pasa a "Avanzado" lo tecnico,
#   ofrece listas cerradas donde el esquema solo dice "texto" y decide a que se puede enlazar cada campo:
#   resultados de otra caja y entradas de la receta (datos), solo entradas (opciones cerradas) o nada (codigo).
# INPUTS: {"tool": "nombre de la tool", "schema": "inputSchema"}
# OUTPUTS: {"schema": "el mismo esquema con ui/link/enum/labels por campo"}
# DEPENDENCIES: [tools.recipes]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlasgeo_ai.tools.recipes import CODE_TOOLS, CONFIRM_KEYS

UI_HIDDEN, UI_ADVANCED, UI_CODE = "hidden", "advanced", "code"
LINK_ALL, LINK_INPUTS, LINK_NONE = "all", "inputs", "none"

# Lo pone la receta o la sesion, o no debe repetirse sin el usuario: workspace y sesion, el motivo de un codigo
# interno, editar/guardar el script (en una receta ya esta validado), reemplazar salidas (la receta lo da con
# confirm_overwrite al ejecutar) y las confirmaciones que solo da el usuario en el momento.
HIDDEN_FIELDS = frozenset({
    "workspace", "session_pid", "reason", "edit", "save", "overwrite", "confirm_overwrite", "validate_only", "force",
    "confirm_geographic",
}) | CONFIRM_KEYS
# Tecnicos: con su valor por defecto casi siempre basta.
ADVANCED_FIELDS = frozenset({
    "timeout", "load_outputs", "limit", "offset", "gui", "show", "odm_url", "stac_url", "sample_size", "max_points",
    "as_job", "detail",
})
_CODE_FIELD_TOOLS = frozenset(CODE_TOOLS) | {"gee_push_script"}

_METASHAPE_TARGET = {"enum": ["auto", "live", "headless"], "ui": UI_ADVANCED,
                     "labels": {"auto": "Automatico", "live": "Ventana abierta", "headless": "Sin ventana"}}
_METASHAPE_QUALITY = {"enum": ["low", "medium", "high", "ultra"]}
_METASHAPE_TOOLS = (
    "call_metashape_method", "metashape_calibrate_reflectance", "metashape_create_project", "metashape_detect_markers",
    "metashape_export_bands", "metashape_export_index", "metashape_import_markers", "metashape_import_raster",
    "metashape_project_info", "metashape_quality", "metashape_run_stage", "metashape_run_workflow", "process_photos",
    "run_metashape_code",
)

# Opciones cerradas que el esquema de la tool solo declara como texto. Cada lista repite la validacion o la
# documentacion de su servidor (servidor entre parentesis); un test comprueba que cada valor siga apareciendo ahi.
FIELD_CHOICES: dict[str, dict[str, dict[str, Any]]] = {
    "gee_run_code": {"lang": {"enum": ["py", "js"], "labels": {"py": "Python", "js": "JavaScript"}}},     # (gee)
    "classify_ground": {"engine": {"enum": ["auto", "pdal", "laspy"]},                                     # (lidar)
                        "pdal_method": {"enum": ["smrf", "pmf", "csf"]}},
    "generate_dem": {"surface": {"enum": ["dtm", "dsm"], "labels": {"dtm": "Terreno (DTM)", "dsm": "Superficie (DSM)"}}},
    "set_raster_style": {"mode": {"enum": ["rgb", "gray", "pseudocolor"]}},                                # (qgis)
    "export_qgis_layout": {"orientation": {"enum": ["landscape", "portrait"],
                                           "labels": {"landscape": "Horizontal", "portrait": "Vertical"}}},
    "show_message": {"level": {"enum": ["info", "warning", "error", "success"]}},
    "apply_cloud_mask": {"mask_type": {"enum": ["auto", "scl", "qa_pixel", "fmask"]}},                     # (remote_sensing)
    "load_layers_in_arcgis": {"mode": {"enum": ["auto", "live", "project"]}},                              # (arcgispro)
    "add_map_surround": {"surround_type": {"enum": ["legend", "north_arrow", "scale_bar", "table"]}},
    "add_map_grid": {"grid_type": {"enum": ["measured", "graticule"]}},
    "spatial_join": {"relationship": {"enum": ["ST_Intersects", "ST_Contains", "ST_Within", "ST_Touches",  # (postgis)
                                               "ST_Crosses"]}},
    "metashape_run_stage": {"stage": {"enum": ["add_photos", "align", "optimize", "depth_maps", "point_cloud", "mesh",
                                               "texture", "tiled_model", "dem", "orthomosaic", "classify_ground",
                                               "export"]},
                            "quality": _METASHAPE_QUALITY},                                                # (metashape)
    "process_photos": {"quality": _METASHAPE_QUALITY},
    "metashape_import_raster": {"raster_type": {"enum": ["orthomosaic", "dem"]}},
}
for _tool in _METASHAPE_TOOLS:
    FIELD_CHOICES.setdefault(_tool, {})["target"] = _METASHAPE_TARGET


def field_ui(tool: str, field: str, spec: dict[str, Any], extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """Pistas de presentacion de UN campo: ui (hidden/advanced/code), link (all/inputs/none), enum y labels."""
    out = {**spec, **(FIELD_CHOICES.get(tool, {}).get(field) or {}), **(extra or {})}
    if field in HIDDEN_FIELDS:
        out["ui"] = UI_HIDDEN
    elif field == "code" and tool in _CODE_FIELD_TOOLS:
        out["ui"] = UI_CODE
    elif field in ADVANCED_FIELDS:
        out.setdefault("ui", UI_ADVANCED)
    if out.get("ui") == UI_CODE:
        out["link"] = LINK_NONE
    elif "enum" in out or spec.get("type") == "boolean":
        out["link"] = LINK_INPUTS                # una opcion cerrada puede preguntarse al ejecutar, no venir de una caja
    else:
        out.setdefault("link", LINK_ALL)
    return out


def with_field_ui(tool: str, schema: dict[str, Any], extra: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """El esquema de la tool con las pistas de presentacion de cada campo (`extra`: las del catalogo de GEE)."""
    props = {name: field_ui(tool, name, spec, (extra or {}).get(name)) for name, spec in (schema.get("properties") or {}).items()}
    hidden = {name for name, spec in props.items() if spec.get("ui") == UI_HIDDEN}
    return {**schema, "properties": props, "required": [r for r in schema.get("required") or [] if r not in hidden]}
