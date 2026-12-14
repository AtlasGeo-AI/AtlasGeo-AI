"""Politica de ``run_qgis_code``: avisos de "ya existe una tool", rechazo de codigo delegable, ``reason`` obligatorio,
canal interno firmado del gateway y auditoria JSONL. No ejecuta nada: solo decide y registra."""

import json
import logging
import os
import re
import time
from typing import Any

from atlasgeo_ai.builtin_mcps.qgis.mcp_qgis.config import DIR_LOG

log = logging.getLogger(__name__)

AUDIT_FILE = "qgis_code.jsonl"
AUDIT_ROTATED = "qgis_code.1.jsonl"
AUDIT_MAX_BYTES = 2 * 1024 * 1024



_CODE_CALLS = {"n": 0}


def reset_code_calls() -> None:
    """Se uso una herramienta curada: el contador de llamadas de codigo vuelve a cero."""
    _CODE_CALLS["n"] = 0

_HINT_RULES = (
    (r"processing\.run\(\s*['\"]([\w:]+)['\"]", "Ese algoritmo se ejecuta con run_processing('{0}', parameter) (carga el resultado solo); no hace falta codigo."),
    (r"addMapLayer|QgsRasterLayer\(|QgsVectorLayer\(", "Para cargar capas usa load_layer_from_path / load_layers (o deja que run_processing cargue sus salidas)."),
    (r"setRenderer|QgsSingleBandPseudoColorRenderer|QgsMultiBandColorRenderer|QgsSingleBandGrayRenderer", "Para simbologia de raster usa set_raster_style (rgb, gray o pseudocolor)."),
    (r"setExtent|zoomToFeatureExtent|zoomToLayer|zoomToFullExtent", "Para centrar el mapa usa zoom_to_layer."),
    (r"bandStatistics|rasterUnitsPerPixel|\.bandCount\(", "Para tamano, bandas y estadisticas de un raster usa get_raster_info."),
    (r"saveAsImage|QgsMapRendererParallelJob", "Para guardar lo que se ve usa export_map_image."),
    (r"setLabeling|QgsPalLayerSettings|setLabelsEnabled", "Para etiquetas de una capa vectorial usa set_vector_labels."),
    (r"QgsSingleSymbolRenderer|QgsCategorizedSymbolRenderer|QgsGraduatedSymbolRenderer|loadNamedStyle", "Para simbologia de una capa vectorial (unica, categorias, graduada o un .qml) usa set_vector_symbology."),
    (r"QgsLayoutItemMapGrid", "Para una grilla o graticula en un layout usa add_qgis_map_grid."),
    (r"QgsLayoutItemLegend|QgsLayoutItemScaleBar|QgsLayoutItemPicture|QgsLayoutItemAttributeTable", "Para leyenda, norte, escala, texto o tabla en un layout usa add_qgis_layout_item."),
    (r"QgsPrintLayout|QgsLayoutExporter", "Para un mapa impreso usa create_qgis_layout (layout editable) o export_qgis_layout (PDF/PNG; con layout_name exporta uno existente)."),
    (r"QgsVectorFileWriter", "Para exportar un vector usa run_processing('native:savefeatures') o ('native:reprojectlayer' si cambia el CRS), con OUTPUT=archivo.gpkg/.shp/.geojson."),
    (r"urllib|requests\.(get|post)|urlopen", "Descargar datos no es tarea de QGIS: para imagenes usa search_stac/download_assets o gee_export; "
                                             "para archivos del usuario, el workspace (workspace_catalog)."),
    (r"\.hdr\b|ENVI", "Preparar datos para ENVI no es tarea de QGIS: usa prepare_landsat_for_envi (servidor envi)."),
)


def code_hints(code: str) -> list[str]:
    hints = []
    for pattern, text in _HINT_RULES:
        m = re.search(pattern, code)
        if m:
            hints.append(text.format(*(m.groups() or ("",))))
    _CODE_CALLS["n"] += 1
    if _CODE_CALLS["n"] >= 4:
        hints.append(f"Llevas {_CODE_CALLS['n']} llamadas de codigo: revisa search_geoprocessing_tools y las herramientas "
                     "curadas; probablemente ya existen para lo que sigues programando.")
    return hints


# --- Rechazo de codigo que ya tiene herramienta -------------------------------------------------------------
# Un fragmento corto y SIN logica propia (bucles, condiciones, edicion, red...) cuyo unico contenido es algo que ya
# resuelve una herramienta curada no se ejecuta: se devuelve el nombre de la herramienta a usar. Desactivable con
# ATLASGEO_QGIS_STRICT=0.
_BLOCK_RULES = (
    (r"processing\.run\(", "run_processing"),
    (r"addMapLayer|QgsRasterLayer\(|QgsVectorLayer\(", "load_layer_from_path / load_layers"),
    (r"QgsSingleBandPseudoColorRenderer|QgsMultiBandColorRenderer|QgsSingleBandGrayRenderer", "set_raster_style"),
    (r"setExtent|zoomToFeatureExtent|zoomToLayer|zoomToFullExtent", "zoom_to_layer"),
    (r"bandStatistics|rasterUnitsPerPixel|\.bandCount\(", "get_raster_info"),
    (r"saveAsImage|QgsMapRendererParallelJob", "export_map_image"),
    (r"setLabeling|QgsPalLayerSettings|setLabelsEnabled", "set_vector_labels"),
    (r"QgsSingleSymbolRenderer|QgsCategorizedSymbolRenderer|QgsGraduatedSymbolRenderer|loadNamedStyle", "set_vector_symbology"),
    (r"QgsLayoutItemMapGrid", "add_qgis_map_grid"),
    (r"QgsLayoutItemLegend|QgsLayoutItemScaleBar|QgsLayoutItemPicture|QgsLayoutItemAttributeTable", "add_qgis_layout_item"),
    (r"QgsPrintLayout|QgsLayoutExporter", "create_qgis_layout / export_qgis_layout"),
    (r"QgsVectorFileWriter", "run_processing('native:savefeatures' / 'native:reprojectlayer', OUTPUT=archivo)"),
)
_LOGIC = (
    r"\bfor\b|\bwhile\b|\bdef\b|\bclass\b|\bif\b|\btry\b|getFeatures|QgsExpression|startEditing|\bedit\(|addFeature|"
    r"changeAttributeValue|dataProvider\(\)\.(add|change|delete)|urllib|requests\.|open\(|gdal\.|ogr\.|osr\.|numpy|"
    r"\bnp\.|QgsProcessingFeedback|QgsCoordinateTransform"
)
_MAX_DELEGABLE_LINES = 15
_MIN_REASON_CHARS = 25
_MIN_REASON_WORDS = 5


def strict_mode() -> bool:
    return os.getenv("ATLASGEO_QGIS_STRICT", "1").strip().lower() not in ("0", "false", "no", "off")


def delegable_tools(code: str) -> list[str]:
    """Herramientas curadas que ya cubren este fragmento (vacio si es codigo con logica propia o largo)."""
    lines = [ln.strip() for ln in code.splitlines()]
    body = [ln for ln in lines if ln and not ln.startswith("#") and not re.match(r"(import|from)\s", ln)]
    if not body or len(body) > _MAX_DELEGABLE_LINES:
        return []
    text = "\n".join(body)
    if re.search(_LOGIC, text):
        return []
    memory = re.search(r"['\"]memory['\"]", text) is not None      # crear una capa temporal si es legitimo
    tools: list[str] = []
    for pattern, tool in _BLOCK_RULES:
        if tool.startswith("load_layer") and memory:
            continue
        if re.search(pattern, text) and tool not in tools:
            tools.append(tool)
    return tools


def reason_problem(reason: str) -> str | None:
    r = " ".join((reason or "").split())
    if len(r) < _MIN_REASON_CHARS or len(r.split()) < _MIN_REASON_WORDS:
        return (
            "Falta `reason`: explica en una frase (>= 5 palabras) que herramienta probaste (run_processing, "
            "set_raster_style, set_vector_symbology, set_vector_labels, export_qgis_layout...) y que le falta para esta tarea."
        )
    return None


def audit(event: str, **fields: Any) -> None:
    """Una linea JSON por rechazo o ejecucion: asi se ve que herramienta curada falta realmente."""
    try:
        DIR_LOG.mkdir(parents=True, exist_ok=True)
        row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event, **fields}
        target = DIR_LOG / AUDIT_FILE
        if target.is_file() and target.stat().st_size > AUDIT_MAX_BYTES:   # se guardan dos: el actual y el anterior
            os.replace(target, target.with_name(AUDIT_ROTATED))
        with open(target, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 - la auditoria nunca debe romper la herramienta
        log.debug("la auditoria nunca debe romper la herramienta", exc_info=True)


def is_internal_call(code: str, reason: str) -> bool:
    """Canal interno del gateway para saltarse los filtros de `run_qgis_code` (firma en `tools.internal_call`).

    * Con `ATLASGEO_INTERNAL_KEY` en el entorno del backend (lo fija el gateway, el LLM no lo ve): solo vale
      `reason = "gateway:<hmac>: ..."` con la firma del codigo; un `gateway:` en texto libre NO cuenta.
    * Sin esa variable el prefijo `gateway:` sin firma NO cuenta: el gateway actual siempre firma. Solo para un
      gateway antiguo se puede reactivar con ATLASGEO_QGIS_LEGACY_GATEWAY=1 (se audita como inseguro).
    """
    from atlasgeo_ai.tools import internal_call

    state = internal_call.check(code, reason)
    if state == internal_call.BAD_SIGNATURE:
        audit("internal_signature_invalid", reason=(reason or "").strip()[:80])
    if state != internal_call.LEGACY:
        return state == internal_call.SIGNED
    if os.environ.get("ATLASGEO_QGIS_LEGACY_GATEWAY", "0").strip().lower() not in ("1", "true", "yes", "on"):
        return False
    audit("internal_legacy_prefix", reason=(reason or "").strip()[:80])
    return True
