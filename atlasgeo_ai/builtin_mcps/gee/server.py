# ==============================================================================
# SCRIPT_ID: gee_mcp_server
# DESCRIPTION: Servidor MCP de Google Earth Engine (GEE). El calculo (composites sin nubes,
#   indices, series de tiempo) ocurre en los servidores de Google; a la laptop solo llega
#   el resultado (un GeoTIFF recortado o una tabla). Region por bbox o por poligono de un
#   archivo del usuario; vista previa en mapa antes de descargar; cada analisis se guarda
#   como receta reutilizable con su codigo (JavaScript del Code Editor y Python).
#   Requiere `earthengine-api`, sesion de Google y un ID de proyecto registrado.
# INPUTS: {"bbox|region": "WGS84 o archivo de poligonos", "sensor": "str", "date_start/date_end": "ISO 8601"}
# OUTPUTS: {"dict": "ruta del GeoTIFF, estadisticas, serie de tiempo, teselas de vista previa o codigo"}
# DEPENDENCIES: [earthengine-api, shapely, geopandas]
# EPSG_TARGET: EPSG:4326 (region de entrada y salida salvo `scale`)
# ==============================================================================
"""MCP de Google Earth Engine: procesar en la nube y descargar solo el resultado."""

from __future__ import annotations

import asyncio
import io
import json
import math
import os
import re
import time
import urllib.error
import urllib.request
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from atlasgeo_ai.builtin_mcps import get_logger
from atlasgeo_ai.builtin_mcps.geo_env import use_bundled_geo_data
from atlasgeo_ai.tools import gee_assets, gee_auth, gee_exports, gee_recipes, gee_runner
from atlasgeo_ai.tools.gee_recipes import (
    ASSET_PREFIX,
    INDICES,
    PRESETS,
    SCL_MASK_CLASSES,
)

# PROJ_LIB/GDAL_DATA globales (PostgreSQL, QGIS...) rompen rasterio ("EPSG code is unknown"): usar sus datos propios.
use_bundled_geo_data()

log = get_logger("gee-mcp", server_name="gee")

mcp = FastMCP("GEE-Server")

# Limite REAL de GEE para descarga directa: 48 MiB por peticion (50331648 B), rejilla maxima 10000. La peticion pesa
# ~15-20 % mas que los pixeles crudos, asi que el estimador (que cuenta pixeles x bandas x bytes) usa 40 MiB.
REQUEST_LIMIT_BYTES = 48 * 1024 * 1024
MAX_DOWNLOAD_BYTES = 40 * 1024 * 1024
MAX_GRID = 10000
COVERAGE_TOL_PCT = 1.0  # tolerancia de AOI sin cubrir por la(s) escena(s) elegida(s)
MAX_SAME_DAY = 8  # tiles de la misma fecha que se consideran para completar la cobertura
REDUCERS = ("median", "mean", "min", "max")
ORBIT_PASSES = ("ASCENDING", "DESCENDING")
# Tiempos: cada llamada a la API de GEE y la descarga completa (limite total, no solo por socket).
API_DEADLINE_MS = 120_000
DOWNLOAD_DEADLINE_S = 600.0
DOWNLOAD_ATTEMPTS = 3
RETRY_HTTP = (429, 500, 502, 503, 504)
# Topes de la descarga directa (GEE limita a ~32 MB): una respuesta mucho mayor o un zip "bomba" se corta.
MAX_FETCH_BYTES = 256 * 1024 * 1024
MAX_UNZIPPED_BYTES = 1024 * 1024 * 1024
NODATA = -9999.0  # GEE exporta los pixeles enmascarados (fuera del AOI, nubes) como 0: se rellenan y se etiquetan
NODATA_BYTE = 0  # en 8 bits el 0 es nodata y los datos van de 1 a 255
BYTE_REFLECTANCE_MAX = 0.3  # reflectancia que se estira a 255 en la imagen RGB de 8 bits

_state: dict[str, Any] = {"ee": None, "key": None}


# ------------------------------------------------------------------------------
# Inicializacion y validaciones (sin tocar la red salvo ee.Initialize)
# ------------------------------------------------------------------------------


def _credentials_mtime() -> float | None:
    try:
        return gee_auth.credentials_path().stat().st_mtime
    except OSError:
        return None


def _get_ee() -> tuple[Any, str | None]:
    """Devuelve (modulo ee ya inicializado, None) o (None, mensaje accionable)."""
    st = gee_auth.status()
    key = (st.get("project"), _credentials_mtime())
    if _state["ee"] is not None and _state.get("key") == key:
        return (
            _state["ee"],
            None,
        )  # misma sesion; si cambian proyecto o credenciales se reinicializa
    if not st["installed"]:
        return (
            None,
            'Falta earthengine-api. Instalalo: uv pip install "earthengine-api>=1.0".',
        )
    if not st["logged_in"]:
        return (
            None,
            "No has iniciado sesion con Google. Usa el boton «Conectar con Google» de la WebUI (pestaña GEE) o `atlasgeo gee login`.",
        )
    if not st["project"]:
        return (
            None,
            "Falta el ID de tu proyecto de Google Cloud: `atlasgeo gee project <id>` (o en la WebUI).",
        )
    try:
        import ee  # type: ignore

        ee.Initialize(project=st["project"])
        try:
            ee.data.setDeadline(
                API_DEADLINE_MS
            )  # sin esto una llamada colgada bloquea el hilo para siempre
        except Exception as exc:  # noqa: BLE001 - versiones sin setDeadline
            log.warning(f"[gee] no se pudo fijar el deadline: {exc}")
    except Exception as exc:  # noqa: BLE001
        _state["ee"], _state["key"] = None, None
        return None, "No se pudo inicializar Earth Engine: " + gee_auth._explain(
            str(exc)
        )
    _state["ee"], _state["key"] = ee, key
    return ee, None


def _check_bbox(bbox: Any) -> str | None:
    try:
        minx, miny, maxx, maxy = (float(v) for v in bbox)
    except (TypeError, ValueError):
        return "bbox debe ser [minx, miny, maxx, maxy] con 4 numeros (lon/lat WGS84)."
    if not (-180 <= minx < maxx <= 180 and -90 <= miny < maxy <= 90):
        return "bbox invalido: usa lon/lat en WGS84 con min < max (¿invertiste lon y lat?)."
    return None


def _check_dates(date_start: str, date_end: str) -> str | None:
    try:
        d0, d1 = date.fromisoformat(date_start[:10]), date.fromisoformat(date_end[:10])
    except (ValueError, TypeError):
        return "Las fechas deben ser ISO 8601 (AAAA-MM-DD)."
    if d0 >= d1:
        return "date_start debe ser anterior a date_end."
    return None


def _clamp_limit(limit: Any, default: int, hi: int) -> int:
    try:
        n = int(limit)
    except (TypeError, ValueError):
        return default
    return default if n <= 0 else min(n, hi)


def _check_orbit(orbit_pass: str) -> tuple[str, str | None]:
    o = (orbit_pass or "").strip().upper()
    if o and o not in ORBIT_PASSES:
        return (
            o,
            f"orbit_pass debe ser {' o '.join(ORBIT_PASSES)} (o vacio para ambas).",
        )
    return o, None


def _preset(sensor: str) -> tuple[dict[str, Any] | None, str | None]:
    s = gee_recipes.normalize_sensor(sensor)
    if s.startswith(ASSET_PREFIX):
        asset = s[len(ASSET_PREFIX) :].strip()
        if not asset:
            return (
                None,
                "Indica el id del asset: sensor='asset:users/tu_usuario/mi_imagen' o 'asset:projects/<proyecto>/assets/<nombre>'.",
            )
        return gee_recipes.custom_preset(asset), None
    p = PRESETS.get(s)
    if p is None:
        return (
            None,
            f"Sensor '{sensor}' no soportado. Disponibles: {', '.join(sorted(PRESETS))} o 'asset:<id de tu asset en GEE>'.",
        )
    return p, None


_EE_ASSET_RE = re.compile(r"^(projects/[A-Za-z0-9_\-]+/assets/|projects/earthengine-legacy/assets/users/|users/)[A-Za-z0-9_\-./]+$")
MAX_ASSET_REGION_FEATURES = 2000


def _is_ee_asset_id(region: Any) -> bool:
    """`region` es el ID de una tabla de GEE (no un archivo local ni un GeoJSON en texto)."""
    txt = str(region or "").strip()
    return bool(_EE_ASSET_RE.match(txt)) and not Path(txt).expanduser().exists()


def _region_from_asset(asset_id: str, region_filter: str = "") -> dict[str, Any]:
    """AOI desde un FeatureCollection de tu cuenta de GEE: se leen sus poligonos (con `region_filter` como en
    un archivo local) y pasan por el mismo load_region (WGS84, union, simplificado)."""
    ee, err = _get_ee()
    if err:
        raise ValueError(err)
    try:
        fc = ee.FeatureCollection(asset_id)
        data = fc.limit(MAX_ASSET_REGION_FEATURES).getInfo() or {}
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"no pude leer el asset '{asset_id}': {gee_auth._explain(str(exc))}") from exc
    feats = [f for f in (data.get("features") or []) if f.get("geometry")]
    needle = (region_filter or "").strip().lower()
    if needle:
        feats = [f for f in feats if any(needle in str(v).lower() for v in (f.get("properties") or {}).values())]
        if not feats:
            raise ValueError(f"ningun poligono del asset contiene '{region_filter}'")
    if not feats:
        raise ValueError(f"el asset '{asset_id}' no tiene geometrias (¿es una tabla de poligonos?)")
    info = gee_recipes.load_region(json.dumps({"type": "FeatureCollection", "features": feats}))
    info["name"] = asset_id.rsplit("/", 1)[-1]
    info["source"] = asset_id
    return info


def _resolve_region(
    bbox: Any, region: str, region_filter: str
) -> tuple[dict[str, Any] | None, str | None]:
    """Region de trabajo: poligono de un archivo local, un asset de GEE (`projects/.../assets/...`,
    `users/...`) o un rectangulo (`bbox`)."""
    if region and str(region).strip():
        try:
            if _is_ee_asset_id(region):
                return _region_from_asset(str(region).strip(), region_filter), None
            r = gee_recipes.load_region(str(region), region_filter)
        except Exception as exc:  # noqa: BLE001
            return None, f"Region no valida: {exc}"
        return r, None
    err = _check_bbox(bbox)
    if err:
        return None, err
    box = [float(v) for v in bbox]
    return {
        "geometry": gee_recipes.bbox_geometry(box),
        "bbox": box,
        "name": "",
        "features": 1,
        "vertices": 5,
        "simplified": False,
        "area_km2": None,
        "columns": [],
    }, None


def estimate_download(
    bbox: list[float], scale: float, n_bands: int, bytes_per_px: int = 4
) -> dict[str, Any]:
    """Tamano aproximado de la descarga directa y escala minima para que quepa en el limite de GEE.
    `bytes_per_px`: 4 (float32, lo que se pide siempre) o 1 (RGB de 8 bits)."""
    minx, miny, maxx, maxy = (float(v) for v in bbox)
    mid_lat = math.radians((miny + maxy) / 2)
    width_m = (maxx - minx) * 111_320 * max(math.cos(mid_lat), 0.01)
    height_m = (maxy - miny) * 110_540
    cols, rows = math.ceil(width_m / scale), math.ceil(height_m / scale)
    per_px = max(n_bands, 1) * max(int(bytes_per_px), 1)
    size = cols * rows * per_px
    fits = size <= MAX_DOWNLOAD_BYTES and max(cols, rows) <= MAX_GRID
    min_scale = max(
        math.sqrt(width_m * height_m * per_px / MAX_DOWNLOAD_BYTES),
        max(width_m, height_m) / MAX_GRID,
    )
    return {
        "cols": cols,
        "rows": rows,
        "bytes": size,
        "mb": round(size / 1048576, 1),
        "fits": fits,
        "min_scale_m": math.ceil(min_scale * 1.01),  # el redondeo de filas/columnas podia dejarlo apenas por encima
    }


def _scale_or(scale: Any, default: float) -> float:
    """`scale` si es un numero finito > 0; si no (0, negativo, NaN, inf, texto), el valor por defecto."""
    try:
        s = float(scale)
    except (TypeError, ValueError):
        return float(default)
    return s if math.isfinite(s) and s > 0 else float(default)


def _safe_name(text: str) -> str:
    return gee_recipes.slug(text)


def _workspace_target(region: str, workspace: str = "") -> tuple[str, Path] | None:
    """(nombre, raiz) del workspace donde guardar el resultado: el de la sesion (`workspace`, que el gateway
    pasa solo) o, si no, el que contiene el AOI (`region`). Nunca el de otra sesion/WebUI. None si no hay."""
    try:
        from atlasgeo_ai.gateway.pathguard import workspace_containing
        from atlasgeo_ai.tools.config_store import AtlasConfig

        name = (workspace or "").strip()
        if not name and region and not str(region).lstrip().startswith("{"):
            name = workspace_containing(str(region)) or ""
        entry = AtlasConfig().list_workspaces().get(name) if name else None
        raw = str((entry or {}).get("path") or "").strip()
        return (name, Path(raw)) if raw else None
    except Exception as exc:  # noqa: BLE001 - sin workspace se usa la carpeta del perfil
        log.warning(f"[gee] no se pudo resolver el workspace de salida: {exc}")
        return None


def _default_output(
    sensor: str,
    what: str,
    date_start: str,
    date_end: str,
    folder: Path,
    scene_tag: str = "",
) -> str:
    """Sin `output_path`: siempre `<workspace>/outputs/gee/`. Los resultados nunca van al perfil del usuario.
    Una sola escena se nombra por su fecha (+ tile), no por el periodo en el que se buscó."""
    when = scene_tag or f"{date_start[:10]}_{date_end[:10]}"
    return str(
        folder / "outputs" / "gee" / f"{_safe_name(sensor)}_{_safe_name(what)}_{_safe_name(when)}.tif"
    )


def _pin_best_scene(
    ee: Any,
    p: dict[str, Any],
    geom: Any,
    date_start: str,
    date_end: str,
    max_cloud: float | None,
    orbit_pass: str,
    scene_ids: list[str],
    best_scene: bool,
    region_geojson: dict[str, Any] | None = None,
    info: dict[str, Any] | None = None,
) -> tuple[list[str], bool]:
    """`best_scene` -> el id concreto de esa escena (para nombrar el archivo y que la receta reproduzca la misma
    imagen). Con UNA sola escena (la mejor o un unico `scene_ids`) que no cubre todo el AOI, se suman los tiles de
    la MISMA fecha que lo completan. Sin escenas (todo el periodo) queda como esta. `info` recibe la cobertura."""
    if p["kind"] == "custom" or not (best_scene or scene_ids):
        return scene_ids, best_scene
    if best_scene and not scene_ids:
        col = _collection(ee, p, geom, date_start, date_end, max_cloud, orbit_pass, None, True)
        scene_ids = [str(i) for i in (col.aggregate_array("system:index").getInfo() or [])]
        best_scene = not scene_ids  # sin escenas queda como estaba (n == 0 lo informa quien llama)
        if not scene_ids:
            return scene_ids, best_scene
    if region_geojson is not None:
        scene_ids = _complete_coverage(
            ee, p, geom, region_geojson, date_start, date_end, max_cloud, orbit_pass, scene_ids, info
        )
    return scene_ids, best_scene


def _footprints(ee: Any, col: Any, cloud_prop: str | None) -> list[dict[str, Any]]:
    """Huella (GeoJSON), id, hora y nubes de cada escena de `col`, en una sola llamada."""

    def one(im: Any) -> Any:
        im = ee.Image(im)
        props = {"id": im.get("system:index"), "t": im.get("system:time_start")}
        if cloud_prop:
            props["cloud"] = im.get(cloud_prop)
        return ee.Feature(im.geometry(), props)

    return list((col.map(one).getInfo() or {}).get("features") or [])


def _uncovered_pct(region_geojson: dict[str, Any], footprints: list[dict[str, Any]]) -> float:
    """% del AOI que NO cae dentro de la union de las huellas (area planar: basta para una proporcion)."""
    from shapely.geometry import shape
    from shapely.ops import unary_union

    reg = shape(region_geojson)
    if not reg.is_valid:
        reg = reg.buffer(0)
    if reg.is_empty or reg.area <= 0:
        return 0.0
    if not footprints:
        return 100.0
    cover = unary_union([shape(f["geometry"]).buffer(0) for f in footprints if f.get("geometry")])
    return round(100.0 * reg.difference(cover).area / reg.area, 2)


def _complete_coverage(
    ee: Any,
    p: dict[str, Any],
    geom: Any,
    region_geojson: dict[str, Any],
    date_start: str,
    date_end: str,
    max_cloud: float | None,
    orbit_pass: str,
    scene_ids: list[str],
    info: dict[str, Any] | None,
) -> list[str]:
    """Si la escena elegida no cubre el AOI, suma tiles de la misma fecha (UTC) que si lo hacen, de menos a mas
    nubes y respetando `max_cloud`. Los de la misma fecha descartados solo por nubes se informan. Con varias
    escenas explicitas no se agrega nada: solo se informa la cobertura."""
    cloud_prop = p.get("cloud_prop")
    base = _footprints(
        ee, _collection(ee, p, geom, date_start, date_end, max_cloud, orbit_pass, scene_ids, False), cloud_prop
    )
    if not base:
        return scene_ids
    left = _uncovered_pct(region_geojson, base)
    result: dict[str, Any] = {"scenes": list(scene_ids), "uncovered_pct": left, "added_same_day": [], "skipped_cloud": []}
    ids = list(scene_ids)
    if len(ids) == 1 and left > COVERAGE_TOL_PCT and isinstance(base[0].get("properties", {}).get("t"), (int, float)):
        t0 = int(base[0]["properties"]["t"] // 86_400_000) * 86_400_000
        day0 = datetime.fromtimestamp(t0 / 1000, tz=timezone.utc).date()
        day1 = date.fromordinal(day0.toordinal() + 1)
        day_args = (ee, p, geom, day0.isoformat(), day1.isoformat())
        same = _footprints(ee, _collection(*day_args, max_cloud, orbit_pass), cloud_prop)
        everyone = _footprints(ee, _collection(*day_args, None, orbit_pass), cloud_prop)
        have = {str(b["properties"].get("id")) for b in base}
        cands = sorted(
            (f for f in same if str(f["properties"].get("id")) not in have),
            key=lambda f: (f["properties"].get("cloud") is None, f["properties"].get("cloud") or 0),
        )[:MAX_SAME_DAY]
        chosen = list(base)
        for f in cands:
            if left <= COVERAGE_TOL_PCT:
                break
            now = _uncovered_pct(region_geojson, chosen + [f])
            if now < left:  # solo se suma el tile que realmente aporta area del AOI
                chosen.append(f)
                ids.append(str(f["properties"]["id"]))
                result["added_same_day"].append(
                    {"id": f["properties"]["id"], "cloud": f["properties"].get("cloud")}
                )
                left = now
        taken = {str(c["properties"].get("id")) for c in chosen}
        for f in everyone:
            fid = str(f["properties"].get("id"))
            if fid not in taken and _uncovered_pct(region_geojson, base + [f]) < result["uncovered_pct"]:
                result["skipped_cloud"].append({"id": fid, "cloud": f["properties"].get("cloud")})
        result["uncovered_pct"] = left
    result["scenes"] = ids
    result["covered_pct"] = round(100.0 - result["uncovered_pct"], 2)
    if result["uncovered_pct"] > COVERAGE_TOL_PCT:
        result["warning"] = (
            f"La(s) escena(s) elegida(s) NO cubren el {result['uncovered_pct']}% del AOI"
            + (
                "; hay tiles de la misma fecha que lo completarian pero superan el limite de nubes "
                "(sube max_cloud_cover o pasa sus ids en scene_ids)."
                if result["skipped_cloud"]
                else ": no hay otro tile de esa fecha. Elige otra fecha o amplia el periodo."
            )
        )
    if info is not None:
        info.update(result)
    return ids


def _with_scenes(spec: dict[str, Any], scene_ids: list[str], best_scene: bool) -> dict[str, Any]:
    """Anota en la receta la(s) escena(s) elegida(s): sin esto el codigo generado seria el del periodo completo."""
    if scene_ids:
        spec["scene_ids"] = list(scene_ids)
    if best_scene:
        spec["best_scene"] = True
    return spec


# ------------------------------------------------------------------------------
# Construccion de imagenes (todo lazy: no se calcula hasta pedir getInfo/descarga)
# ------------------------------------------------------------------------------


def _index_image(ee: Any, img: Any, name: str) -> Any:
    b = lambda n: img.select(n)  # noqa: E731
    if name in ("ndvi", "ndwi", "mndwi", "ndmi", "nbr"):
        a, c = INDICES[name]
        return img.normalizedDifference([a, c]).rename(name)
    if name == "savi":
        return (
            b("nir")
            .subtract(b("red"))
            .divide(b("nir").add(b("red")).add(0.5))
            .multiply(1.5)
            .rename("savi")
        )
    if name == "evi":
        num = b("nir").subtract(b("red")).multiply(2.5)
        den = (
            b("nir").add(b("red").multiply(6)).subtract(b("blue").multiply(7.5)).add(1)
        )
        return num.divide(den).rename("evi")
    raise ValueError(f"indice no soportado: {name}")


def _mask_clouds(ee: Any, kind: str, img: Any) -> Any:
    if kind == "s2":
        scl = img.select("SCL")
        ok = scl.neq(SCL_MASK_CLASSES[0])
        for c in SCL_MASK_CLASSES[
            1:
        ]:  # sombra, nube media/alta, cirro (constante unica)
            ok = ok.And(scl.neq(c))
        return img.updateMask(ok)
    qa = img.select("QA_PIXEL")  # Landsat C2: bits 1-4
    ok = qa.bitwiseAnd(0b11110).eq(0)
    return img.updateMask(ok)


def _prepare(ee: Any, p: dict[str, Any], img: Any, mask_clouds: bool) -> Any:
    """Enmascara nubes, escala a reflectancia y renombra a nombres semanticos."""
    if mask_clouds and p.get("mask"):
        img = _mask_clouds(ee, p["mask"], img)
    if not p["bands"]:  # asset propio: se usa tal cual
        return img
    real = list(p["bands"].values())
    sem = list(p["bands"].keys())
    out = img.select(real, sem)
    if p["kind"] in ("optical", "vi") and (p["scale"] != 1.0 or p["offset"] != 0.0):
        out = out.multiply(p["scale"]).add(p["offset"])
    return out


def _collection(
    ee: Any,
    p: dict[str, Any],
    geom: Any,
    date_start: str,
    date_end: str,
    max_cloud: float | None,
    orbit_pass: str = "",
    scene_ids: list[str] | None = None,
    best_scene: bool = False,
) -> Any:
    if p["kind"] == "custom":
        info = ee.data.getAsset(p["id"])
        if info.get("type") == "IMAGE":
            return ee.ImageCollection([ee.Image(p["id"])])
        col = ee.ImageCollection(p["id"]).filterBounds(geom)
        if date_start and date_end:
            col = col.filterDate(date_start, date_end)
        return col
    col = (
        ee.ImageCollection(p["id"]).filterBounds(geom).filterDate(date_start, date_end)
    )
    # Con `scene_ids` las escenas ya las eligio el usuario: el limite de nubes (del tile) no debe descartarlas.
    if max_cloud is not None and p.get("cloud_prop") and not scene_ids:
        col = col.filter(ee.Filter.lt(p["cloud_prop"], max_cloud))
    if p["kind"] == "radar":
        # GRD mezcla modos y polarizaciones: solo IW con VV+VH (select(["VV","VH"]) falla en monopolares)
        col = (
            col.filter(ee.Filter.eq("instrumentMode", "IW"))
            .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VV"))
            .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VH"))
        )
        if orbit_pass:
            col = col.filter(ee.Filter.eq("orbitProperties_pass", orbit_pass))
    if scene_ids:  # escenas concretas (los `id` que devuelve gee_search): una sola imagen/tile
        col = col.filter(ee.Filter.inList("system:index", list(scene_ids)))
    if best_scene:  # la de menos nubes (o la mas reciente si el sensor no reporta nubes)
        col = (
            col.sort(p["cloud_prop"]).limit(1)
            if p.get("cloud_prop")
            else col.sort("system:time_start", False).limit(1)
        )
    return col


def _check_scene_ids(scene_ids: Any) -> tuple[list[str], str | None]:
    if scene_ids is None or scene_ids == "":
        return [], None
    if isinstance(scene_ids, str):
        scene_ids = [scene_ids]
    try:
        ids = [str(s).strip() for s in scene_ids if str(s).strip()]
    except TypeError:
        return [], "scene_ids debe ser una lista de `id` de escena (los que devuelve gee_search)."
    return ids, None


def _bands_for(
    p: dict[str, Any], index: str, bands: list[str] | None
) -> tuple[list[str] | None, str | None]:
    """Valida bandas/indice contra el sensor. Devuelve (bandas a salir, error)."""
    if p["kind"] == "custom":
        if index:
            return (
                None,
                "Los indices no aplican a un asset propio: indica en `bands` las bandas de tu asset.",
            )
        return list(bands or []), None
    if index:
        if p["kind"] != "optical":
            return (
                None,
                "Los indices espectrales solo aplican a sensores opticos (sentinel2, landsat8, landsat9).",
            )
        if index not in INDICES:
            return (
                None,
                f"Indice '{index}' no soportado. Disponibles: {', '.join(sorted(INDICES))}.",
            )
        missing = [b for b in INDICES[index] if b not in p["bands"]]
        if missing:
            return (
                None,
                f"Este sensor no tiene las bandas {missing} que necesita {index}.",
            )
        return [index], None
    chosen = bands or (
        ["blue", "green", "red", "nir"]
        if p["kind"] == "optical"
        else list(p["bands"])[:2]
    )
    unknown = [b for b in chosen if b not in p["bands"]]
    if unknown:
        return (
            None,
            f"Bandas no validas {unknown}. Disponibles: {', '.join(p['bands'])}.",
        )
    return chosen, None


def _geom(ee: Any, geojson: dict[str, Any]) -> Any:
    return ee.Geometry(
        geojson, None, False
    )  # aristas planas, como el rectangulo clasico


def _composite_image(
    ee: Any,
    p: dict[str, Any],
    geom: Any,
    date_start: str,
    date_end: str,
    index: str,
    out_bands: list[str],
    reducer: str,
    max_cloud: float | None,
    mask_clouds: bool,
    orbit_pass: str = "",
    scene_ids: list[str] | None = None,
    best_scene: bool = False,
) -> tuple[Any, int]:
    col = _collection(
        ee, p, geom, date_start, date_end, max_cloud, orbit_pass, scene_ids, best_scene
    )
    n = int(col.size().getInfo())
    if n == 0:
        return None, 0
    # Recorte al AOI ANTES de procesar: cada escena se limita a la region y no se calcula nada fuera de ella.
    col = col.map(lambda im: ee.Image(im).clip(geom))
    prepared = col.map(lambda im: _prepare(ee, p, ee.Image(im), mask_clouds))
    if index:
        prepared = prepared.map(lambda im: _index_image(ee, ee.Image(im), index))
    comp = getattr(prepared, reducer)()
    if out_bands:
        comp = comp.select(out_bands)
    return comp.clip(geom), n


def _default_index(p: dict[str, Any], index: str, bands: list[str] | None) -> str:
    """Indice pedido, o NDVI por defecto SOLO en sensores opticos y sin bandas explicitas
    (en radar/MODIS/asset propio un indice por defecto fallaba)."""
    index = (index or "").strip().lower()
    if not index and not bands and p["kind"] == "optical":
        return "ndvi"
    return index


def _spec(
    sensor: str,
    date_start: str,
    date_end: str,
    index: str,
    bands: list[str] | None,
    reducer: str,
    max_cloud: float | None,
    mask_clouds: bool,
    scale: float,
    region_ref: str = "",
    region_filter: str = "",
    orbit_pass: str = "",
) -> dict[str, Any]:
    return {
        "sensor": gee_recipes.normalize_sensor(sensor),
        "date_start": date_start,
        "date_end": date_end,
        "index": index,
        "bands": bands or [],
        "reducer": reducer,
        "max_cloud_cover": max_cloud,
        "mask_clouds": mask_clouds,
        "scale": scale,
        "region_ref": region_ref if not region_ref.startswith("{") else "(geojson)",
        "region_filter": region_filter,
        "orbit_pass": orbit_pass,
    }


def _codes(
    spec: dict[str, Any], r: dict[str, Any], name: str, lang: str | None
) -> dict[str, str]:
    """Codigo equivalente SOLO en el lenguaje que quiere el usuario (ahorra tokens): {js?, python?}."""
    out: dict[str, str] = {}
    for lg in gee_recipes._langs(lang):  # noqa: SLF001
        if lg == "js":
            out["js"] = gee_recipes.to_js(spec, r["geometry"], name)
        else:
            out["python"] = gee_recipes.to_py(
                spec, r["geometry"], gee_auth.project_id(), name
            )
    return out


def _save_recipe(
    spec: dict[str, Any], r: dict[str, Any], lang: str | None = None
) -> dict[str, Any] | None:
    try:
        return gee_recipes.save_recipe(
            spec,
            r["geometry"],
            region_name=r.get("name", ""),
            project=gee_auth.project_id(),
            lang=lang,
        )
    except (
        Exception
    ) as exc:  # noqa: BLE001 - guardar la receta no debe romper el analisis
        log.warning(f"[gee] no se pudo guardar la receta: {exc}")
        return None


# ------------------------------------------------------------------------------
# Tools
# ------------------------------------------------------------------------------


@mcp.tool()
async def gee_status(workspace: str = "") -> dict[str, Any]:
    """Estado de Google Earth Engine: si esta instalado, si hay sesion de Google, el proyecto y qué
    falta. Llámala primero. Si no esta listo, explica al usuario `next_step` (iniciar sesion con
    Google es una accion suya: boton «Conectar con Google» en la WebUI o `atlasgeo gee login`).
    `ui_context` es el area y el asset del WORKSPACE de tu sesion (el gateway pasa `workspace` solo):
    cada workspace tiene los suyos y no se mezclan.
    """
    return {
        **gee_auth.status(),
        "sensors": {
            k: {
                "collection": v["id"],
                "res_m": v["res"],
                "note": v["note"],
                "bands": list(v["bands"]),
            }
            for k, v in PRESETS.items()
        },
        "indices": sorted(INDICES),
        "recipes": len(gee_recipes.list_recipes()),
        "script_lang": gee_recipes.script_lang(),  # py | js | both: lo que el usuario quiere conservar
        # lo que el usuario eligio en la WebUI: area dibujada/cargada (`aoi.path` va como `region`,
        # con `aoi.region_filter` como `region_filter`) y asset propio (`asset`, como `sensor=asset:<id>`)
        "ui_context": gee_recipes.load_context(workspace),
    }


def _with_aoi_cloud(ee: Any, p: dict[str, Any], col: Any, geom: Any, max_cloud: float | None) -> Any:
    """Anota en cada escena `aoi_cloud` = % de pixeles validos del AOI que son nube/sombra/cirro (misma mascara que
    el composite) y descarta las que superan `max_cloud`. Las que no tocan el AOI (-1) se descartan."""

    def one(im: Any) -> Any:
        im = ee.Image(im)
        if p["mask"] == "s2":
            scl = im.select("SCL")
            bad = scl.eq(SCL_MASK_CLASSES[0])
            for c in SCL_MASK_CLASSES[1:]:
                bad = bad.Or(scl.eq(c))
        else:  # Landsat C2: bits 1-4 de QA_PIXEL
            bad = im.select("QA_PIXEL").bitwiseAnd(0b11110).neq(0)
        frac = bad.rename("bad").reduceRegion(
            reducer=ee.Reducer.mean(), geometry=geom, scale=60, maxPixels=1e9, bestEffort=True
        )
        pct = ee.Number(ee.Algorithms.If(frac.get("bad"), ee.Number(frac.get("bad")).multiply(100), -1))
        return im.set("aoi_cloud", pct)

    out = col.map(one).filter(ee.Filter.gte("aoi_cloud", 0))
    if max_cloud is not None:
        out = out.filter(ee.Filter.lt("aoi_cloud", max_cloud))
    return out


def _search_impl(
    bbox: list[float],
    date_start: str,
    date_end: str,
    sensor: str,
    max_cloud_cover: float | None,
    limit: int,
    region: str = "",
    region_filter: str = "",
    orbit_pass: str = "",
    cloud_scope: str = "auto",
) -> dict[str, Any]:
    err = _check_dates(date_start, date_end)
    if err:
        return {"error": err}
    r, err = _resolve_region(bbox, region, region_filter)
    if err:
        return {"error": err}
    sensor = gee_recipes.normalize_sensor(sensor)
    p, err = _preset(sensor)
    if err:
        return {"error": err}
    orbit_pass, err = _check_orbit(orbit_pass)
    if err:
        return {"error": err}
    scope = (cloud_scope or "auto").strip().lower()
    if scope not in ("auto", "tile", "aoi"):
        return {"error": "cloud_scope debe ser 'auto', 'tile' (nubes de toda la escena) o 'aoi' (nubes sobre tu area)."}
    auto = scope == "auto"
    if auto:
        scope = "tile"
    if scope == "aoi" and not p.get("mask"):
        return {"error": f"cloud_scope='aoi' solo aplica a sensores opticos con mascara de nubes, no a {sensor}."}
    limit = _clamp_limit(limit, 50, 200)
    ee, err = _get_ee()
    if err:
        return {"error": err}
    try:
        geom = _geom(ee, r["geometry"])
        by_aoi = scope == "aoi"
        # 'aoi': el filtro por nubes de la escena entera se omite y se filtra por las nubes sobre el AOI.
        col = _collection(
            ee, p, geom, date_start, date_end, None if by_aoi else max_cloud_cover, orbit_pass
        )
        if by_aoi:
            col = _with_aoi_cloud(ee, p, col, geom, max_cloud_cover)
        n = int(col.size().getInfo())
        props = ["system:index", "system:time_start"] + (
            [p["cloud_prop"]] if p.get("cloud_prop") else []
        ) + (["aoi_cloud"] if by_aoi else [])
        feats = (
            col.sort("system:time_start")
            .limit(limit)
            .toList(limit)
            .map(lambda im: ee.Image(im).toDictionary(props))
            .getInfo()
        )
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_search fallo: {exc}")
        return {"error": gee_auth._explain(str(exc))}
    scenes = []
    for f in feats[:limit]:
        t = f.get("system:time_start")
        scenes.append(
            {
                "id": f.get("system:index"),
                "date": (
                    datetime.fromtimestamp(t / 1000, tz=timezone.utc).date().isoformat()
                    if isinstance(t, (int, float))
                    else None
                ),
                "cloud": f.get(p["cloud_prop"]) if p.get("cloud_prop") else None,
                **({"aoi_cloud": round(float(f["aoi_cloud"]), 1)} if f.get("aoi_cloud") is not None else {}),
            }
        )
    if auto and n == 0 and max_cloud_cover is not None and p.get("mask"):
        # Las nubes del tile entero descartaron todo: se reintenta con las nubes sobre el AOI (lo que importa).
        out = _search_impl(
            bbox, date_start, date_end, sensor, max_cloud_cover, limit, region, region_filter, orbit_pass, "aoi"
        )
        if "error" not in out:
            out["note"] = (
                f"Con nubes del tile < {max_cloud_cover}% no hay escenas; se filtro por las nubes SOBRE tu area "
                "(`aoi_cloud`). Al elegir una, pasa su id en scene_ids con max_cloud_cover=null."
            )
        return out
    return {
        "sensor": sensor,
        "collection": p["id"],
        "cloud_scope": scope,
        "count": n,
        "shown": len(scenes),
        "scenes": scenes,
    }


@mcp.tool()
async def gee_search(
    bbox: list[float] | None = None,
    date_start: str = "",
    date_end: str = "",
    sensor: str = "sentinel2",
    max_cloud_cover: float | None = 30.0,
    limit: int = 50,
    region: str = "",
    region_filter: str = "",
    orbit_pass: str = "",
    cloud_scope: str = "auto",
) -> dict[str, Any]:
    """Cuenta y lista las escenas disponibles (fecha y % de nubes) en GEE para un area y un periodo.

    `sensor`: sentinel2 | landsat8 | landsat9 | modis-vi | sentinel1 | asset:<id de tu asset>. Area: `bbox`
    en lon/lat WGS84, o `region` = ruta de un archivo de poligonos O el ID de una tabla de tu GEE (projects/<proyecto>/assets/<AOI>) (con `region_filter` para elegir uno,
    p. ej. el distrito). `orbit_pass` (solo sentinel1): ASCENDING | DESCENDING. `cloud_scope`: 'auto' (por
    defecto) filtra por las nubes de la escena ENTERA y, si asi no queda ninguna, reintenta con las nubes SOBRE tu
    area; 'tile' solo las de la escena; 'aoi' filtra y reporta (`aoi_cloud`) las nubes sobre tu area, util con AOIs
    pequenos, donde la nubosidad de la escena completa descarta imagenes limpias sobre el area. Es una
    consulta ligera (no descarga nada)."""
    return await asyncio.to_thread(
        _search_impl,
        bbox,
        date_start,
        date_end,
        sensor,
        max_cloud_cover,
        limit,
        region,
        region_filter,
        orbit_pass,
        cloud_scope,
    )


def _fetch(
    url: str,
    deadline_s: float = DOWNLOAD_DEADLINE_S,
    attempts: int = DOWNLOAD_ATTEMPTS,
    opener: Any = None,
) -> bytes:
    """GET con limite de tiempo TOTAL y reintento con backoff en 429/5xx. El motivo de un HTTP 4xx de GEE
    viene en el cuerpo (urlopen lo reduce a "Bad Request"): se lee y se incluye en el error.
    """
    opener = opener or urllib.request.urlopen
    t0 = time.monotonic()
    for i in range(max(1, attempts)):
        remaining = deadline_s - (time.monotonic() - t0)
        if remaining <= 0:
            raise TimeoutError(f"la descarga supero el limite de {int(deadline_s)} s")
        try:
            with opener(
                url, timeout=min(300, remaining)
            ) as resp:  # noqa: S310 - URL temporal firmada por Earth Engine
                chunks: list[bytes] = []
                got = 0
                while True:
                    chunk = resp.read(1 << 20)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    got += len(chunk)
                    if got > MAX_FETCH_BYTES:
                        raise RuntimeError(
                            f"la respuesta supera {MAX_FETCH_BYTES // 1048576} MB: reduce la region o sube scale"
                        )
                    if time.monotonic() - t0 > deadline_s:
                        raise TimeoutError(
                            f"la descarga supero el limite de {int(deadline_s)} s"
                        )
                return b"".join(chunks)
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read()[:400].decode("utf-8", "replace").strip()
            except Exception:  # noqa: BLE001
                body = ""
            if exc.code in RETRY_HTTP and i < attempts - 1:
                wait = min(2 ** (i + 1), max(0.0, deadline_s - (time.monotonic() - t0)))
                log.warning(
                    f"[gee] HTTP {exc.code} al descargar; reintento en {wait:.0f} s"
                )
                time.sleep(wait)
                continue
            raise RuntimeError(
                f"HTTP {exc.code} de Earth Engine: {body or exc.reason}"
            ) from exc
    raise RuntimeError("descarga sin respuesta")  # pragma: no cover


def _replace_unlocked(tmp: str, path: str) -> str:
    """os.replace(tmp, path). Si `path` esta abierto en otro programa (QGIS, ENVI...) Windows no deja
    sobrescribirlo (WinError 5): se guarda como `<nombre>_2.tif`, `_3`... y se devuelve la ruta usada."""
    try:
        os.replace(tmp, path)
        return path
    except PermissionError:
        stem, ext = os.path.splitext(path)
        for i in range(2, 100):
            alt = f"{stem}_{i}{ext}"
            if os.path.exists(alt):
                continue
            os.replace(tmp, alt)
            log.warning(f"[gee] {path} esta en uso por otro programa: guardado como {alt}")
            return alt
        raise


def _write_atomic(path: str, data: bytes) -> str:
    tmp = f"{path}.part"
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
        return _replace_unlocked(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _set_nodata(path: str, value: float = NODATA) -> bool:
    """Etiqueta `nodata` en el GeoTIFF ya descargado (rasterio, en modo actualizacion). False si no se pudo."""
    try:
        import rasterio

        with rasterio.open(path, "r+") as ds:
            ds.nodata = value
        return True
    except Exception as exc:  # noqa: BLE001 - sin rasterio el tif sirve igual, solo sin la etiqueta
        log.warning(f"[gee] no se pudo marcar nodata en {path}: {exc}")
        return False


def _finalize_tif(path: str, nodata: float, epsg: int | None) -> bool:
    """Etiqueta `nodata` y, si GEE dejo un CRS que GDAL no reconoce como EPSG, lo escribe explicito."""
    try:
        import rasterio
        from rasterio.crs import CRS

        with rasterio.open(path, "r+") as ds:
            ds.nodata = nodata
            if epsg and (ds.crs is None or ds.crs.to_epsg() != epsg):
                ds.crs = CRS.from_epsg(epsg)
        return True
    except Exception as exc:  # noqa: BLE001 - sin rasterio el tif sirve igual, solo sin la etiqueta
        log.warning(f"[gee] no se pudo finalizar {path}: {exc}")
        return False


def _utm_epsg(bbox: list[float]) -> int:
    """EPSG UTM WGS84 de la zona del centro del bbox (326xx norte, 327xx sur)."""
    lon, lat = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    zone = min(60, max(1, int((lon + 180) // 6) + 1))
    return (32600 if lat >= 0 else 32700) + zone


def _resolve_crs(crs: str, bbox: list[float], workspace_name: str = "") -> tuple[str, int | None, str | None]:
    """(crs para GEE, EPSG numerico, error). Vacio/4326 = WGS84; 'workspace'/'utm' = el EPSG del workspace (o la
    zona UTM del AOI si no lo tiene); 'EPSG:32718' o '32718' = ese codigo."""
    c = (crs or "").strip().lower().replace(" ", "")
    if c in ("", "4326", "epsg:4326", "wgs84"):
        return "EPSG:4326", 4326, None
    if c in ("workspace", "utm", "auto"):
        epsg = None
        try:
            from atlasgeo_ai.tools.config_store import AtlasConfig

            entry = AtlasConfig().list_workspaces().get(workspace_name) if workspace_name else None
            epsg = int((entry or {}).get("epsg") or 0) or None
        except Exception:  # noqa: BLE001 - sin workspace se usa la zona UTM del AOI
            epsg = None
        epsg = epsg or _utm_epsg(bbox)
        return f"EPSG:{epsg}", epsg, None
    digits = c[5:] if c.startswith("epsg:") else c
    if digits.isdigit() and 1024 <= int(digits) <= 99999:
        return f"EPSG:{int(digits)}", int(digits), None
    return "", None, "crs debe ser 'EPSG:<codigo>' (p. ej. EPSG:32718), 'workspace' (el EPSG del workspace) o vacio (WGS84)."


def _finish_image(comp: Any, fill: bool, as_uint8: bool) -> tuple[Any, float | None]:
    """Imagen lista para descargar/exportar y su nodata. Siempre float32 (con float64 un RGB pesaba el doble);
    los pixeles enmascarados -fuera del AOI y nubes- se rellenan con `sameFootprint=False`, porque con el valor por
    defecto el exterior de una imagen recortada seguia enmascarado y GEE lo escribia como 0 sin etiqueta.
    `as_uint8`: reflectancia 0-0.3 -> 1-255 (0 = nodata)."""
    if not fill:
        return comp, None
    if as_uint8:
        img = comp.unitScale(0, BYTE_REFLECTANCE_MAX).clamp(0, 1).multiply(254).add(1).round().toByte()
        return img.unmask(NODATA_BYTE, False), float(NODATA_BYTE)
    return comp.toFloat().unmask(NODATA, False), NODATA


def _download(url: str, out_path: str) -> dict[str, Any]:
    data = _fetch(url)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    if data[:2] == b"PK":  # varias bandas: viene un zip con un .tif por banda
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            if sum(i.file_size for i in zf.infolist()) > MAX_UNZIPPED_BYTES:
                raise RuntimeError(
                    "el zip descomprimido supera el limite de seguridad (1 GB)"
                )
            tifs = [n for n in zf.namelist() if n.lower().endswith((".tif", ".tiff"))]
            if len(tifs) == 1:
                used = _write_atomic(out_path, zf.read(tifs[0]))
                return _saved(used, out_path)
            folder = os.path.splitext(out_path)[0]
            os.makedirs(folder, exist_ok=True)
            zf.extractall(folder)
            return {
                "output_dir": folder,
                "files": sorted(tifs),
                "size_bytes": len(data),
            }
    return _saved(_write_atomic(out_path, data), out_path)


def _saved(used: str, wanted: str) -> dict[str, Any]:
    out: dict[str, Any] = {"output_path": used, "size_bytes": os.path.getsize(used)}
    if used != wanted:
        out["note"] = (
            f"{os.path.basename(wanted)} esta abierto en otro programa (QGIS, ENVI...) y no se puede sobrescribir: "
            f"se guardo como {os.path.basename(used)}."
        )
    return out


def _composite_impl(
    bbox: list[float],
    date_start: str,
    date_end: str,
    sensor: str,
    index: str,
    bands: list[str] | None,
    reducer: str,
    max_cloud_cover: float | None,
    mask_clouds: bool,
    scale: float,
    output_path: str,
    to_drive: bool,
    drive_folder: str,
    region: str = "",
    region_filter: str = "",
    orbit_pass: str = "",
    scene_ids: list[str] | None = None,
    best_scene: bool = False,
    workspace: str = "",
    crs: str = "",
    as_uint8: bool = False,
) -> dict[str, Any]:
    err = _check_dates(date_start, date_end)
    if err:
        return {"error": err}
    r, err = _resolve_region(bbox, region, region_filter)
    if err:
        return {"error": err}
    sensor = gee_recipes.normalize_sensor(sensor)
    p, err = _preset(sensor)
    if err:
        return {"error": err}
    orbit_pass, err = _check_orbit(orbit_pass)
    if err:
        return {"error": err}
    scene_ids, err = _check_scene_ids(scene_ids)
    if err:
        return {"error": err}
    index = (index or "").strip().lower()
    out_bands, err = _bands_for(p, index, bands)
    if err:
        return {"error": err}
    if reducer not in REDUCERS:
        return {"error": f"reducer debe ser uno de {REDUCERS}."}
    if as_uint8 and (index or p["kind"] != "optical"):
        return {
            "error": "as_uint8 solo aplica a imagenes de reflectancia (bands=[red,green,blue] de un sensor optico), "
            "no a indices ni a radar/asset."
        }
    session_ws = (workspace or "").strip()
    target = None
    if not to_drive:  # el GeoTIFF se guarda SIEMPRE en un workspace (nunca en el perfil)
        target = _workspace_target(region, workspace)
        if output_path:
            from atlasgeo_ai.gateway.pathguard import within_workspace

            if not within_workspace(output_path):
                return {
                    "error": "output_path debe estar dentro de un workspace registrado. "
                    "Omítelo y se guarda en <workspace>/outputs/gee/."
                }
        elif target is None:
            return {
                "error": "No hay workspace para guardar el resultado: elige uno (workspace_select) o indica "
                "`workspace`. Los resultados no se guardan fuera de un workspace."
            }
    crs_name, epsg, err = _resolve_crs(crs, r["bbox"], (target[0] if target else session_ws))
    if err:
        return {"error": err}
    scale = _scale_or(scale, p["res"])
    est = estimate_download(r["bbox"], scale, len(out_bands) or 1, 1 if as_uint8 else 4)
    if not est["fits"] and not to_drive:
        return {
            "error": (
                f"El resultado pesaria ~{est['mb']} MB ({est['cols']}x{est['rows']} px): supera el limite de descarga "
                f"directa de GEE (48 MiB por peticion). Usa scale>={est['min_scale_m']} m, as_uint8=true (RGB en 8 "
                "bits, 4 veces menos), reduce la region, o `to_drive=true` para exportarlo a tu Google Drive sin "
                "limite de tamano."
            ),
            "estimate": est,
        }
    ee, err = _get_ee()
    if err:
        return {"error": err}
    spec = _spec(
        sensor,
        date_start,
        date_end,
        index,
        bands,
        reducer,
        max_cloud_cover,
        mask_clouds,
        scale,
        region,
        region_filter,
        orbit_pass,
    )
    try:
        geom = _geom(ee, r["geometry"])
        coverage: dict[str, Any] = {}
        scene_ids, best_scene = _pin_best_scene(
            ee, p, geom, date_start, date_end, max_cloud_cover, orbit_pass, scene_ids, best_scene,
            r["geometry"], coverage,
        )
        _with_scenes(spec, scene_ids, best_scene)
        comp, n = _composite_image(
            ee,
            p,
            geom,
            date_start,
            date_end,
            index,
            out_bands,
            reducer,
            max_cloud_cover,
            mask_clouds,
            orbit_pass,
            scene_ids,
            best_scene,
        )
        if n == 0:
            return {
                "error": "No hay escenas para ese area/periodo/nubosidad. Amplía fechas, sube max_cloud_cover o busca con gee_search (cloud_scope='aoi' mide las nubes sobre tu area, no las del tile).",
                "count": 0,
            }
        label = index or "-".join(out_bands) or "asset"
        tag = gee_recipes.scene_tag(scene_ids)
        fill = p["kind"] != "custom"  # un asset propio puede ser entero: no se le fuerza un valor flotante
        final, nodata = _finish_image(comp, fill, as_uint8)
        if to_drive:
            name = _safe_name(f"{sensor}_{label}_{tag or date_start[:10] + '_' + date_end[:10]}")
            extra = {"formatOptions": {"noData": nodata}} if nodata is not None else {}
            task = ee.batch.Export.image.toDrive(
                image=final,
                description=name,
                folder=drive_folder or "AtlasGeo AI",
                region=geom,
                scale=scale,
                crs=crs_name,
                maxPixels=1e10,
                fileFormat="GeoTIFF",
                **extra,
            )
            task.start()
            gee_exports.record(task.id, name, drive_folder or "AtlasGeo AI", sensor=sensor)
            recipe = _save_recipe(spec, r)  # solo tras iniciar la exportacion con exito
            return {
                "status": "exportando",
                "task_id": task.id,
                "scenes": n,
                "crs": crs_name,
                "coverage": coverage or None,
                "drive_folder": drive_folder or "AtlasGeo AI",
                "recipe": recipe and recipe["name"],
                "next_step": (
                    "La exportacion sigue corriendo en Google (puede tardar minutos). El usuario ve su estado en la "
                    "WebUI > Google Earth Engine > Exportaciones; consulta gee_task_status(task_id) solo si te lo "
                    "pide. Al terminar el archivo aparece en su Google Drive; si tambien lo quiere en local, gee_download_export(task_id)."
                ),
            }
        url = final.getDownloadURL(
            {"region": geom, "scale": scale, "crs": crs_name, "format": "GEO_TIFF"}
        )
        path = output_path or _default_output(
            sensor, label, date_start, date_end, target[1], tag
        )
        got = _download(url, path)
        if nodata is not None:
            tifs = [got["output_path"]] if got.get("output_path") else [
                os.path.join(got["output_dir"], f) for f in got.get("files", [])
            ]
            got["nodata"] = nodata if tifs and all(_finalize_tif(t, nodata, epsg) for t in tifs) else None
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_composite fallo: {exc}")
        msg = str(exc)
        if "must be less than or equal to" in msg and "request size" in msg.lower():
            return {
                "error": (
                    f"Google rechazo la peticion por tamano ({msg[:120]}). Usa scale>={math.ceil(scale * 1.5)} m, "
                    "as_uint8=true (RGB 8 bits), una region menor o `to_drive=true`."
                ),
                "estimate": est,
            }
        return {"error": gee_auth._explain(msg)}
    recipe = _save_recipe(spec, r)  # solo tras descargar con exito
    return {
        "status": "ok",
        "sensor": sensor,
        "scenes_used": n,
        "reducer": reducer,
        "bands": out_bands,
        "scale_m": scale,
        "crs": crs_name,
        "dtype": "uint8" if as_uint8 else ("float32" if nodata is not None else None),
        "coverage": coverage or None,
        "cloud_masked": bool(mask_clouds and p.get("mask")),
        "region": {
            "name": r["name"],
            "area_km2": r["area_km2"],
            "simplified": r["simplified"],
        },
        "recipe": recipe and recipe["name"],
        "workspace": target[0] if target else None,
        **got,
        "next_step": "Cárgalo con load_layers (QGIS), load_layers_in_arcgis (ArcGIS Pro) o envi_display (ENVI) para revisarlo.",
    }


@mcp.tool()
async def gee_composite(
    bbox: list[float] | None = None,
    date_start: str = "",
    date_end: str = "",
    sensor: str = "sentinel2",
    index: str = "",
    bands: list[str] | None = None,
    reducer: str = "median",
    max_cloud_cover: float | None = 30.0,
    mask_clouds: bool = True,
    scale: float = 0.0,
    output_path: str = "",
    to_drive: bool = False,
    drive_folder: str = "",
    region: str = "",
    region_filter: str = "",
    orbit_pass: str = "",
    scene_ids: list[str] | None = None,
    best_scene: bool = False,
    workspace: str = "",
    crs: str = "",
    as_uint8: bool = False,
) -> dict[str, Any]:
    """Compone en los servidores de Google un mosaico sin nubes del periodo (mediana por defecto) y
    descarga solo el recorte como GeoTIFF. La laptop no procesa escenas.

    Para UNA sola imagen: `scene_ids` = los `id` de gee_search (p. ej. un tile concreto) o `best_scene=true`
    (la de menos nubes del periodo). Si esa escena no cubre todo el AOI, se suman AUTOMATICAMENTE los tiles de la
    misma fecha que lo completan (la respuesta trae `coverage`: cubierto, tiles agregados y, si falta area,
    `warning`). Sin `output_path`, el GeoTIFF se guarda en `<workspace>/outputs/gee/` (el de tu sesion; el gateway
    pasa `workspace` solo); la respuesta trae `workspace` y `output_path`.

    Area: `bbox` (lon/lat WGS84) o `region` = archivo de poligonos (.geojson/.shp/.gpkg/.kml/.zip) y
    `region_filter` = texto para quedarte con un poligono (p. ej. el nombre del distrito). Si el usuario tiene un
    AOI, pasa SIEMPRE `region` (no `bbox`): GEE recorta cada escena al AOI antes de procesar y el GeoTIFF ya sale
    recortado (fuera del poligono y bajo nubes es nodata, no 0), asi que NO lo recortes de nuevo en QGIS/ENVI.
    `sensor`: sentinel2 | landsat8 | landsat9 | modis-vi | sentinel1 | asset:<id de tu asset>. `index`: ndvi, ndwi,
    mndwi, ndmi, nbr, savi, evi (opticos); vacío = `bands`. `scale` en metros (0 = nativa). `crs`: vacio = WGS84;
    'workspace' = el EPSG UTM del workspace (para medir areas/distancias); o 'EPSG:32718'. `as_uint8=true`: RGB
    de reflectancia en 8 bits (1-255, 0 = nodata; 4 veces menos peso que float32, listo para ver). Descarga
    directa: limite de Google 48 MiB; si no cabe, te dice que `scale` usar, o `to_drive=true` exporta a tu Google
    Drive sin ese limite (gee_task_status y luego gee_download_export la baja al workspace). De cada ejecucion se
    guarda solo su codigo (gee_list_recipes). Para ver el resultado en un mapa ANTES de descargar usa
    `gee_preview`; para comprobar el GeoTIFF generado, `gee_validate_output`. `orbit_pass` (solo sentinel1):
    ASCENDING | DESCENDING.
    """
    return await asyncio.to_thread(
        _composite_impl,
        bbox,
        date_start,
        date_end,
        sensor,
        index,
        bands,
        reducer,
        max_cloud_cover,
        mask_clouds,
        scale,
        output_path,
        to_drive,
        drive_folder,
        region,
        region_filter,
        orbit_pass,
        scene_ids,
        best_scene,
        workspace,
        crs,
        as_uint8,
    )


def _preview_impl(
    bbox: list[float],
    date_start: str,
    date_end: str,
    sensor: str,
    index: str,
    bands: list[str] | None,
    reducer: str,
    max_cloud_cover: float | None,
    mask_clouds: bool,
    scale: float,
    region: str = "",
    region_filter: str = "",
    orbit_pass: str = "",
    scene_ids: list[str] | None = None,
    best_scene: bool = False,
) -> dict[str, Any]:
    err = _check_dates(date_start, date_end)
    if err:
        return {"error": err}
    r, err = _resolve_region(bbox, region, region_filter)
    if err:
        return {"error": err}
    sensor = gee_recipes.normalize_sensor(sensor)
    p, err = _preset(sensor)
    if err:
        return {"error": err}
    orbit_pass, err = _check_orbit(orbit_pass)
    if err:
        return {"error": err}
    scene_ids, err = _check_scene_ids(scene_ids)
    if err:
        return {"error": err}
    index = _default_index(p, index, bands)
    out_bands, err = _bands_for(p, index, bands)
    if err:
        return {"error": err}
    if reducer not in REDUCERS:
        return {"error": f"reducer debe ser uno de {REDUCERS}."}
    ee, err = _get_ee()
    if err:
        return {"error": err}
    scale = _scale_or(scale, p["res"])
    spec = _spec(
        sensor,
        date_start,
        date_end,
        index,
        bands,
        reducer,
        max_cloud_cover,
        mask_clouds,
        scale,
        region,
        region_filter,
        orbit_pass,
    )
    try:
        geom = _geom(ee, r["geometry"])
        coverage: dict[str, Any] = {}
        scene_ids, best_scene = _pin_best_scene(
            ee, p, geom, date_start, date_end, max_cloud_cover, orbit_pass, scene_ids, best_scene,
            r["geometry"], coverage,
        )
        _with_scenes(spec, scene_ids, best_scene)
        comp, n = _composite_image(
            ee,
            p,
            geom,
            date_start,
            date_end,
            index,
            out_bands,
            reducer,
            max_cloud_cover,
            mask_clouds,
            orbit_pass,
            scene_ids,
            best_scene,
        )
        if n == 0:
            return {
                "error": "No hay escenas para ese area/periodo/nubosidad. Amplía fechas, sube max_cloud_cover o busca con gee_search (cloud_scope='aoi' mide las nubes sobre tu area, no las del tile).",
                "count": 0,
            }
        vis = gee_recipes.default_vis(sensor, index, out_bands)
        map_id = comp.getMapId({k: v for k, v in vis.items()})
        tile_url = map_id["tile_fetcher"].url_format
        target = (vis.get("bands") or out_bands or [None])[0]
        stats: dict[str, Any] = {}
        if target:
            reducer_all = ee.Reducer.mean().combine(
                ee.Reducer.minMax(), sharedInputs=True
            )
            raw = (
                comp.select(target)
                .reduceRegion(
                    reducer=reducer_all,
                    geometry=geom,
                    scale=scale,
                    maxPixels=1e9,
                    bestEffort=True,
                )
                .getInfo()
                or {}
            )
            stats = {
                k.split(f"{target}_")[-1]: round(float(v), 4)
                for k, v in raw.items()
                if v is not None
            }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_preview fallo: {exc}")
        return {"error": gee_auth._explain(str(exc))}
    recipe = _save_recipe(spec, r)
    try:
        codes = _codes(spec, r, recipe["name"] if recipe else "", None)
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_preview no pudo generar el codigo: {exc}")
        return {"error": str(exc)}
    x0, y0, x1, y1 = r["bbox"]
    return {
        "status": "ok",
        "tile_url": tile_url,
        "vis": vis,
        "variable": target,
        "stats": stats,
        "scenes_used": n,
        "coverage": coverage or None,
        "bounds": [[y0, x0], [y1, x1]],
        "region_geojson": r["geometry"],
        "region": {
            "name": r["name"],
            "area_km2": r["area_km2"],
            "simplified": r["simplified"],
            "features": r["features"],
        },
        "scale_m": scale,
        "spec": spec,
        "recipe": recipe and recipe["name"],
        **codes,
        "note": "Las teselas son temporales (Google las caduca en horas). Nada se descargo: usa gee_composite para bajar el GeoTIFF.",
    }


@mcp.tool()
async def gee_preview(
    bbox: list[float] | None = None,
    date_start: str = "",
    date_end: str = "",
    sensor: str = "sentinel2",
    index: str = "",
    bands: list[str] | None = None,
    reducer: str = "median",
    max_cloud_cover: float | None = 30.0,
    mask_clouds: bool = True,
    scale: float = 0.0,
    region: str = "",
    region_filter: str = "",
    orbit_pass: str = "",
    scene_ids: list[str] | None = None,
    best_scene: bool = False,
) -> dict[str, Any]:
    """Vista previa SIN descargar: el resultado se ve como capa de mapa (teselas de Google) en la
    pestaña «Google Earth Engine» de la WebUI, con estadísticas del área y el código equivalente.
    Devuelve `tile_url`, `stats` (media/mín/máx), `js` (Code Editor) y `python`, y guarda la receta.
    Úsala antes de `gee_composite`: el usuario aprueba el resultado y luego se descarga. `index` vacío = NDVI
    en sensores ópticos (y la primera banda en radar/MODIS). `orbit_pass` (solo sentinel1): ASCENDING | DESCENDING.
    """
    return await asyncio.to_thread(
        _preview_impl,
        bbox,
        date_start,
        date_end,
        sensor,
        index,
        bands,
        reducer,
        max_cloud_cover,
        mask_clouds,
        scale,
        region,
        region_filter,
        orbit_pass,
        scene_ids,
        best_scene,
    )


def _per_date(pairs: Any) -> list[dict[str, Any]]:
    """Una fila por fecha: varios tiles/escenas del mismo dia se promedian (`scenes` = cuantas)."""
    acc: dict[str, list[float]] = {}
    for d, v in pairs:
        acc.setdefault(d, []).append(v)
    return [
        {"date": d, "value": round(sum(v) / len(v), 4), "scenes": len(v)}
        for d, v in sorted(acc.items())
    ]


def _timeseries_impl(
    bbox: list[float],
    date_start: str,
    date_end: str,
    sensor: str,
    index: str,
    band: str,
    max_cloud_cover: float | None,
    mask_clouds: bool,
    scale: float,
    limit: int,
    region: str = "",
    region_filter: str = "",
    orbit_pass: str = "",
) -> dict[str, Any]:
    err = _check_dates(date_start, date_end)
    if err:
        return {"error": err}
    r, err = _resolve_region(bbox, region, region_filter)
    if err:
        return {"error": err}
    sensor = gee_recipes.normalize_sensor(sensor)
    p, err = _preset(sensor)
    if err:
        return {"error": err}
    orbit_pass, err = _check_orbit(orbit_pass)
    if err:
        return {"error": err}
    limit = _clamp_limit(limit, 500, 5000)
    index = _default_index(p, index, [band] if band else None)
    if index:
        out_bands, err = _bands_for(p, index, None)
    else:
        out_bands, err = _bands_for(p, "", [band] if band else None)
        out_bands = out_bands[:1] if out_bands else out_bands
    if err:
        return {"error": err}
    if not out_bands:
        return {"error": "Indica `band` (o `index`) para la serie de tiempo."}
    target = out_bands[0]
    scale = _scale_or(scale, float(p["res"]) * 10)
    ee, err = _get_ee()
    if err:
        return {"error": err}
    try:
        geom = _geom(ee, r["geometry"])
        col = _collection(
            ee, p, geom, date_start, date_end, max_cloud_cover, orbit_pass
        )

        def per_image(im: Any) -> Any:
            img = _prepare(ee, p, ee.Image(im), mask_clouds)
            if index:
                img = _index_image(ee, img, index)
            stat = img.select(target).reduceRegion(
                reducer=ee.Reducer.mean(),
                geometry=geom,
                scale=scale,
                maxPixels=1e9,
                bestEffort=True,
            )
            return ee.Feature(
                None,
                {
                    "date": ee.Image(im).date().format("YYYY-MM-dd"),
                    "value": stat.get(target),
                },
            )

        feats = (
            ee.FeatureCollection(col.map(per_image))
            .filter(ee.Filter.notNull(["value"]))
            .limit(limit)
            .getInfo()["features"]
        )
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_timeseries fallo: {exc}")
        return {"error": gee_auth._explain(str(exc))}
    rows = _per_date(
        (f["properties"]["date"], float(f["properties"]["value"])) for f in feats
    )
    vals = [x["value"] for x in rows]
    return {
        "sensor": sensor,
        "variable": target,
        "scale_m": scale,
        "count": len(rows),
        "series": rows,
        "mean": round(sum(vals) / len(vals), 4) if vals else None,
        "min": min(vals) if vals else None,
        "max": max(vals) if vals else None,
    }


@mcp.tool()
async def gee_timeseries(
    bbox: list[float] | None = None,
    date_start: str = "",
    date_end: str = "",
    sensor: str = "sentinel2",
    index: str = "",
    band: str = "",
    max_cloud_cover: float | None = 30.0,
    mask_clouds: bool = True,
    scale: float = 0.0,
    limit: int = 500,
    region: str = "",
    region_filter: str = "",
    orbit_pass: str = "",
) -> dict[str, Any]:
    """Serie de tiempo del valor medio de un índice (o banda) dentro del área, escena por escena,
    calculada en Google. Devuelve una tabla pequeña (fecha, valor): ideal para tendencias de
    vegetación o agua sin descargar imágenes. Área: `bbox` o `region`/`region_filter` (polígono de
    un archivo). `index` vacío y sin `band` = NDVI en ópticos. `scale` en metros (0 = 10x la resolución nativa).
    Una fila por fecha: si ese día hay varios tiles se promedian (`scenes` = cuántos).
    `orbit_pass` (solo sentinel1): ASCENDING | DESCENDING."""
    return await asyncio.to_thread(
        _timeseries_impl,
        bbox,
        date_start,
        date_end,
        sensor,
        index,
        band,
        max_cloud_cover,
        mask_clouds,
        scale,
        limit,
        region,
        region_filter,
        orbit_pass,
    )


def _script_impl(
    bbox: list[float],
    date_start: str,
    date_end: str,
    sensor: str,
    index: str,
    bands: list[str] | None,
    reducer: str,
    max_cloud_cover: float | None,
    mask_clouds: bool,
    scale: float,
    region: str = "",
    region_filter: str = "",
    lang: str = "",
    orbit_pass: str = "",
    scene_ids: list[str] | None = None,
    best_scene: bool = False,
) -> dict[str, Any]:
    """Genera el codigo equivalente sin tocar Google (no requiere sesion)."""
    err = _check_dates(date_start, date_end)
    if err:
        return {"error": err}
    scene_ids, err = _check_scene_ids(scene_ids)
    if err:
        return {"error": err}
    r, err = _resolve_region(bbox, region, region_filter)
    if err:
        return {"error": err}
    sensor = gee_recipes.normalize_sensor(sensor)
    p, err = _preset(sensor)
    if err:
        return {"error": err}
    orbit_pass, err = _check_orbit(orbit_pass)
    if err:
        return {"error": err}
    if reducer not in REDUCERS:
        return {"error": f"reducer debe ser uno de {REDUCERS}."}
    lang = (lang or "").strip().lower()
    if lang and lang not in ("py", "js", "both", "python", "javascript", "ambos"):
        return {"error": "lang debe ser py, js o both."}
    if gee_recipes.script_lang() in ("py", "js"):      # la eleccion del usuario en la WebUI manda sobre el LLM
        lang = gee_recipes.script_lang()
    index = _default_index(p, index, bands)
    _, err = _bands_for(p, index, bands)
    if err:
        return {"error": err}
    spec = _spec(
        sensor,
        date_start,
        date_end,
        index,
        bands,
        reducer,
        max_cloud_cover,
        mask_clouds,
        scale,
        region,
        region_filter,
        orbit_pass,
    )
    _with_scenes(spec, scene_ids, best_scene)
    recipe = _save_recipe(spec, r, lang)
    name = recipe["name"] if recipe else ""
    try:
        codes = _codes(spec, r, name, lang)
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_script no pudo generar el codigo: {exc}")
        return {"error": str(exc)}
    return {
        **codes,
        "recipe": name,
        "files": recipe,
        "lang": "both" if lang == "both" else (lang or gee_recipes.script_lang()),
    }


@mcp.tool()
async def gee_script(
    bbox: list[float] | None = None,
    date_start: str = "",
    date_end: str = "",
    sensor: str = "sentinel2",
    index: str = "",
    bands: list[str] | None = None,
    reducer: str = "median",
    max_cloud_cover: float | None = 30.0,
    mask_clouds: bool = True,
    scale: float = 0.0,
    region: str = "",
    region_filter: str = "",
    lang: str = "",
    orbit_pass: str = "",
    scene_ids: list[str] | None = None,
    best_scene: bool = False,
) -> dict[str, Any]:
    """Devuelve el código equivalente del análisis y lo guarda (una sola vez, indexado). `lang`: 'py'
    (Python con earthengine-api), 'js' (Code Editor de GEE) o 'both'; vacío = la preferencia del usuario
    (WebUI → GEE → Código). `scene_ids` / `best_scene`: el código usa solo esas escenas (igual que en
    gee_composite) en vez del periodo completo. No ejecuta nada en Google."""
    return await asyncio.to_thread(
        _script_impl,
        bbox,
        date_start,
        date_end,
        sensor,
        index,
        bands,
        reducer,
        max_cloud_cover,
        mask_clouds,
        scale,
        region,
        region_filter,
        lang,
        orbit_pass,
        scene_ids,
        best_scene,
    )


def _access_token(ee: Any) -> str:
    """Token de acceso vigente de la sesion de Google ya iniciada (para el cliente JS de Node)."""
    creds = getattr(ee.data, "_credentials", None)
    if creds is None:
        creds = ee.data.get_persistent_credentials()
    if not getattr(creds, "valid", False):
        from google.auth.transport.requests import Request  # type: ignore

        creds.refresh(Request())
    return str(creds.token or "")


_TABLE_FORMATS = frozenset({"geojson", "csv", "kml", "shp", "gpkg"})


def _geojson_to_gpkg_bytes(data: bytes, layer: str) -> bytes:
    """GEE no exporta GPKG: se baja GeoJSON y se convierte aqui (un solo GeoPackage final)."""
    import tempfile

    import geopandas as gpd

    gdf = gpd.read_file(io.BytesIO(data))
    if gdf.crs is None:
        gdf = gdf.set_crs(4326)
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td) / "t.gpkg"
        gdf.to_file(tmp, driver="GPKG", layer=(layer or "capa")[:60])
        return tmp.read_bytes()


def _run_code_impl(
    code: str,
    lang: str,
    bbox: list[float] | None,
    region: str,
    region_filter: str,
    timeout: float,
    workspace: str,
    script_id: str = "",
    params: dict[str, Any] | None = None,
    edit: bool = False,
    save: bool = True,
) -> dict[str, Any]:
    reused_id = ""
    edit_id = ""
    if params is not None and not isinstance(params, dict):
        return {"error": "params debe ser un objeto {nombre: valor}."}
    if str(script_id or "").strip() and str(code or "").strip():
        try:
            gee_recipes.load_saved_code(str(script_id).strip())
            exists = True
        except ValueError:
            exists = False
        if exists and not edit:
            return {"error": "pasa `code` o `script_id`, no los dos. Para cambiar fechas, nubes, umbrales, etc. "
                             "reutiliza el script con `params` (el codigo lee PARAMS). Solo si el PROCESO tiene un "
                             "error, repite con edit=true para sobrescribirlo."}
        edit_id = str(script_id).strip()       # edit=true: corrige ese script (o lo crea con ese nombre)
        if not str(lang or "").strip():
            try:
                lang = gee_recipes.load_saved_code(edit_id)["lang"]    # conserva el lenguaje del script editado
            except ValueError:
                pass
    elif str(script_id or "").strip():
        try:
            saved = gee_recipes.load_saved_code(script_id, lang)
        except ValueError as exc:
            return {"error": str(exc)}
        code, lang, reused_id = saved["code"], saved["lang"], saved["name"]
    if not str(code or "").strip():
        return {"error": "code vacio."}
    lang = (lang or "").strip().lower() or gee_recipes.script_lang()
    lang = {"python": "py", "javascript": "js", "both": "py", "ambos": "py"}.get(lang, lang)
    if lang not in ("py", "js"):
        return {"error": "lang debe ser py o js."}
    pref = gee_recipes.script_lang()
    if pref in ("py", "js") and lang != pref:           # no se traduce: el LLM debe escribirlo en el lenguaje elegido
        names = {"py": "Python", "js": "JavaScript"}
        return {"error": f"El usuario eligio {names[pref]} en la WebUI (Google Earth Engine > Codigo) y es obligatorio "
                         f"respetarlo: escribe el codigo en {names[pref]} (lang='{pref}' o sin lang). No lo cambies a {names[lang]}.",
                "required_lang": pref}
    ee, err = _get_ee()
    if err:
        return {"error": err}

    r = None
    if (region and str(region).strip()) or bbox:
        r, err = _resolve_region(bbox, region, region_filter)
        if err:
            return {"error": err}
    target = _workspace_target(region, workspace)
    if target is None:
        return {
            "error": "Hace falta un workspace activo para guardar resultados (workspace_select o workspace_create)."
        }
    ws_name, ws_root = target
    out_dir = ws_root / "outputs" / "gee"
    out_dir.mkdir(parents=True, exist_ok=True)
    timeout = gee_runner.clamp_timeout(timeout)
    # Se guarda ANTES de ejecutar: el editor de la WebUI lo muestra al momento, no al terminar el calculo.
    if not save and not (edit_id or reused_id):
        saved_script = {}                       # exploracion: se ejecuta sin dejar un archivo mas
    elif edit_id:
        saved_script = gee_recipes.update_run_code(edit_id, code, lang)
    elif reused_id:
        saved_script = gee_recipes.touch_saved(reused_id, lang)
    else:
        saved_script = gee_recipes.save_run_code(code, lang, workspace=ws_name)

    def _inside(name: str) -> str:
        p = (out_dir / Path(str(name)).name).resolve()  # solo el nombre: nunca fuera de outputs/gee
        return str(p)

    if lang == "js":
        try:
            token = _access_token(ee)
        except Exception as exc:  # noqa: BLE001
            return {"error": f"No se pudo obtener el token de Google: {gee_auth._explain(str(exc))}"}
        res = gee_runner.run_js(
            code,
            access_token=token,
            project=str(gee_auth.status().get("project") or ""),
            timeout=timeout,
            aoi_geojson=(r or {}).get("geometry"),
            output_dir=str(out_dir),
            params=params or {},
        )
    else:

        def download_image(image: Any, filename: str, scale: float = 30.0, region: Any = None, crs: str = "") -> dict[str, Any]:
            geom = region if region is not None else (_geom(ee, r["geometry"]) if r else None)
            if geom is None:
                raise ValueError("download_image necesita una region (AOI) o region=ee.Geometry")
            params: dict[str, Any] = {"scale": float(scale), "region": geom, "format": "GEO_TIFF", "filePerBand": False}
            if crs:
                params["crs"] = crs
            return _download(image.getDownloadURL(params), _inside(filename if str(filename).lower().endswith((".tif", ".tiff")) else f"{filename}.tif"))

        def download_table(fc: Any, filename: str, fmt: str = "GeoJSON") -> dict[str, Any]:
            f = str(fmt).lower()
            if f not in _TABLE_FORMATS:        # falla ANTES de descargar, no despues de todo el calculo
                raise ValueError(f"fmt '{fmt}' no soportado. Validos: {', '.join(sorted(_TABLE_FORMATS))} (GPKG se convierte localmente).")
            ext = {"geojson": ".geojson", "csv": ".csv", "kml": ".kml", "shp": ".zip", "gpkg": ".gpkg"}[f]
            name = filename if "." in Path(str(filename)).name else f"{filename}{ext}"
            path = _inside(name)
            data = _fetch(fc.getDownloadURL(filetype="geojson" if f == "gpkg" else f))
            if f == "gpkg":
                data = _geojson_to_gpkg_bytes(data, Path(name).stem)
            return _saved(_write_atomic(path, data), path)

        ns: dict[str, Any] = {
            "AOI": _geom(ee, r["geometry"]) if r else None,
            "OUTPUT_DIR": str(out_dir),
            "WORKSPACE": ws_name,
            "PARAMS": dict(params or {}),
            "download_image": download_image,
            "download_table": download_table,
        }
        res = gee_runner.run_python(ee, code, timeout=timeout, namespace=ns)

    res["lang"] = lang
    if r and r.get("area_km2") is not None:
        res["aoi_area_km2"] = r["area_km2"]
    if saved_script:
        res["saved_script"] = saved_script
        res["note_script"] = (
            f"Tu codigo quedo guardado como '{saved_script['name']}.{saved_script['lang']}' en el editor de "
            "AtlasGeo (WebUI > Google Earth Engine). No esta en el Code Editor de Google: para eso, gee_push_script."
        )
    res["output_dir"] = str(out_dir)
    produced = sorted(p.name for p in out_dir.iterdir() if p.is_file())[:50]
    res["files_in_output_dir"] = produced
    if len(produced) > 2:
        res["hint_solo_resultados"] = (
            "Hay varios archivos en outputs/gee: GEE no tiene temporales, asi que descarga SOLO el resultado final "
            "(un .tif y/o un vector). Si alguno es intermedio, borralo con delete_file."
        )
    if res.get("task_ids"):
        res["note"] = (
            "Las exportaciones siguen en Google tras este turno: su estado se ve en la WebUI "
            "(Google Earth Engine > Exportaciones) o con gee_task_status."
        )
    return res


@mcp.tool()
async def gee_run_code(
    code: str = "",
    lang: str = "",
    bbox: list[float] | None = None,
    region: str = "",
    region_filter: str = "",
    timeout: float = 600.0,
    workspace: str = "",
    script_id: str = "",
    params: dict[str, Any] | None = None,
    edit: bool = False,
    save: bool = True,
) -> dict[str, Any]:
    """EJECUTA tu propio codigo de Earth Engine (el calculo corre en los servidores de Google; no hace
    falta QGIS). `lang`: 'py' (earthengine-api) o 'js' (JavaScript del Code Editor, via Node); vacio = la
    preferencia del usuario (WebUI → GEE → Código): NO la fijes tu salvo que el usuario lo pida. El codigo se
    guarda solo en el editor de AtlasGeo ANTES de ejecutarse (ver `saved_script`). UN SCRIPT POR ANALISIS: mete la exploracion (tamano del AOI, n de escenas) al INICIO del
    mismo script (en Python: `n = col.size().getInfo()` y `raise` si es 0, al inicio, NO en una llamada
    aparte) y verifica el formato de salida antes de calcular. Para saber cuantas escenas hay SIN escribir codigo
    usa gee_search (no deja archivos). El area del AOI ya viene en la respuesta (`aoi_area_km2`). REUTILIZAR: si el codigo ya existe (list_generated_scripts, ids `gee_run_*`), pasa
    `script_id` en vez de `code` (JS o Python, sin reenviar el codigo). Lo que cambia entre corridas (area via
    `region`/`bbox`, fechas, % de nubes, umbrales, bandas) NO se reescribe: pasalo en `params` ({"date_start":
    "2025-01-01", "cloud_max": 20}); el codigo lo lee de `PARAMS` (Python: PARAMS.get('cloud_max', 30); JS:
    PARAMS.cloud_max ?? 30), asi que escribe el script parametrizado desde el principio. El PROCESO no se
    sobrescribe: solo si tiene un error, `script_id` + `code` + `edit=true` lo corrige en su sitio. Variables ya definidas: `ee`, `AOI` (ee.Geometry de
    `region`/`bbox`, o None), `OUTPUT_DIR` (<workspace>/outputs/gee). Python ademas: `download_image(img,
    nombre, scale, region=None)` (GeoTIFF), `download_table(fc, nombre, fmt='GeoJSON'|'GPKG'|'SHP'|'CSV'|'KML')` y `result = ...`
    para devolver un valor; solo se permiten imports de ee/math/json/re/datetime/numpy... JS: `Map`, `print`,
    `Export.*` (inicia la tarea y devuelve su task_id) y `ui` son adaptados (Map/ui no hacen nada). Usalo
    solo cuando gee_composite/gee_timeseries no puedan expresar la logica (umbrales, SAR, clases, vectorizado).
    SOLO RESULTADOS: GEE no tiene capas temporales locales, asi que TODO el proceso (indices, umbral, mascara,
    reduceToVectors, areas) va dentro de GEE y descargas UNICAMENTE el producto final (download_image del .tif
    final y/o download_table del vector final). No descargues pasos intermedios ni vectorices en QGIS lo que
    puedes vectorizar aqui. Vector grande (>5000 elementos): Export.table a Drive en vez de download_table."""
    return await asyncio.to_thread(
        _run_code_impl, code, lang, bbox, region, region_filter, timeout, workspace, script_id, params, edit, save
    )


def _list_assets_impl(parent: str = "", limit: int = 200) -> dict[str, Any]:
    ee, err = _get_ee()
    if err:
        return {"error": err}
    try:
        return gee_assets.list_assets(
            ee, gee_auth.status().get("project") or "", parent, limit
        )
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_list_assets fallo: {exc}")
        return {"error": gee_auth._explain(str(exc))}


@mcp.tool()
async def gee_list_assets(parent: str = "", limit: int = 200) -> dict[str, Any]:
    """Lista los assets que el usuario tiene en su proyecto/cuenta de Earth Engine (imagenes, colecciones,
    tablas, carpetas). Sin `parent` recorre sus raices (2 niveles); con `parent` (id de una carpeta o
    coleccion) lista solo ese nivel. Los marcados `usable` se pasan tal cual como `sensor='asset:<id>'`
    a gee_search/gee_composite/gee_preview. Solo lee metadatos."""
    return await asyncio.to_thread(_list_assets_impl, parent, limit)


def _upload_asset_impl(path: str, name: str, bucket: str) -> dict[str, Any]:
    from atlasgeo_ai.gateway.pathguard import within_workspace
    from atlasgeo_ai.tools import gee_asset_upload

    pth = Path(str(path or "").strip()).expanduser()
    if not pth.is_file():
        return {"error": f"No existe el archivo: {pth}"}
    if not within_workspace(pth):
        return {"error": "El archivo debe estar dentro de un workspace registrado."}
    ee, err = _get_ee()
    if err:
        return {"error": err}
    return gee_asset_upload.upload_asset(
        ee, gee_auth.status().get("project") or "", str(pth), name, bucket
    )


@mcp.tool()
async def gee_upload_asset(path: str, name: str = "", bucket: str = "") -> dict[str, Any]:
    """Sube un archivo del workspace como asset de TU proyecto de Earth Engine. Vectores: .geojson (tal cual),
    .shp, .gpkg, .kml, .csv (con columnas lon/lat) se leen, se pasan a GeoJSON en WGS84 y se suben como tabla.
    Rasters: .tif/.tiff pasan por un bucket de Google Cloud Storage tuyo (`bucket`, obligatorio solo para
    GeoTIFF). `name` = nombre del asset (o `carpeta/nombre`, o el ID completo); vacio = nombre del archivo.
    Nunca sobrescribe. La ingestion corre en Google: devuelve `task_id` (gee_task_status) y el asset aparece en
    gee_list_assets al COMPLETARSE; dile al usuario el task_id, no sondees."""
    return await asyncio.to_thread(_upload_asset_impl, path, name, bucket)


def _scripts_remote_impl(op: str, path: str, code: str, repo: str, overwrite: bool, script_id: str = "") -> dict[str, Any]:
    from atlasgeo_ai.tools import gee_scripts_repo

    if op == "push" and str(script_id or "").strip():
        if str(code or "").strip():
            return {"error": "pasa `code` o `script_id`, no los dos."}
        try:
            saved = gee_recipes.load_saved_code(script_id, "js")
        except ValueError as exc:
            return {"error": str(exc)}
        if saved["lang"] != "js":
            return {"error": f"'{saved['name']}' es Python: el Code Editor solo admite JavaScript. Guardalo en JS (gee_script lang='js')."}
        code, path = saved["code"], path or saved["name"]

    ee, err = _get_ee()
    if err:
        return {"error": err}
    try:
        if op == "list":
            return gee_scripts_repo.list_scripts(ee, repo)
        if op == "read":
            return gee_scripts_repo.read_script(ee, path, repo)
        return gee_scripts_repo.push_script(ee, path, code, repo, overwrite)
    except ValueError as exc:
        return {"error": str(exc)}


@mcp.tool()
async def gee_list_code_editor_scripts(repo: str = "", path: str = "") -> dict[str, Any]:
    """Lista los scripts JS del repositorio git del Code Editor de Earth Engine del usuario (`repo` =
    users/<usuario>/<repo>; vacio = el que configuro en la WebUI). Con `path` devuelve el codigo de ese
    script. Solo lectura."""
    return await asyncio.to_thread(_scripts_remote_impl, "read" if path else "list", path, "", repo, False)


@mcp.tool()
async def gee_push_script(path: str = "", code: str = "", repo: str = "", overwrite: bool = False, script_id: str = "") -> dict[str, Any]:
    """Sube UN script JS al Code Editor de Earth Engine del usuario (commit + push a su repositorio git).
    `path` = nombre o `carpeta/nombre.js`; sin carpeta va a `atlasgeo/`. No sobrescribe un script existente
    salvo `overwrite=true` (pide confirmacion al usuario antes) y nunca toca otros archivos. Para subir el JS
    que genero gee_script, pasa ese codigo en `code`. Si el script YA esta guardado en AtlasGeo (gee_sentinel1_vv,
    gee_run_*, ...), pasa solo `script_id` (sin `code`): se lee de disco y `path` queda por defecto igual al id."""
    return await asyncio.to_thread(_scripts_remote_impl, "push", path, code, repo, overwrite, script_id)


def _delete_asset_impl(asset_id: str) -> dict[str, Any]:
    from atlasgeo_ai.tools import gee_asset_upload

    ee, err = _get_ee()
    if err:
        return {"error": err}
    return gee_asset_upload.delete_asset(ee, gee_auth.status().get("project") or "", asset_id)


@mcp.tool()
async def gee_delete_asset(asset_id: str) -> dict[str, Any]:
    """Borra UN asset de tu proyecto de Earth Engine (tabla, imagen o coleccion; nunca carpetas). Es
    irreversible: pide confirmacion al usuario con el ID exacto antes de llamarla."""
    return await asyncio.to_thread(_delete_asset_impl, asset_id)


@mcp.tool()
async def gee_list_recipes(name: str = "") -> dict[str, Any]:
    """Lista el código GEE guardado (JS y Python; solo código, nunca resultados) para reutilizarlo sin
    programar de nuevo. Con `name` devuelve el código. Úsalo como base y vuelve a lanzar el cálculo con
    gee_composite/gee_timeseries pasando los parámetros que contiene.
    """
    if name:
        try:
            return gee_recipes.load_recipe(name)
        except ValueError as exc:
            return {"error": str(exc)}
    return {
        "recipes": gee_recipes.list_recipes(),
        "folder": str(gee_recipes.recipes_dir()),
    }


def _task_status_impl(task_id: str = "") -> dict[str, Any]:
    ee, err = _get_ee()
    if err:
        return {"error": err}
    if not (task_id or "").strip():  # sin id: las ultimas exportaciones del proyecto
        try:
            gee_exports.refresh(ee)
            rows = []
            for t in ee.batch.Task.list()[:10]:
                s = t.status()
                rows.append({"task_id": t.id, "state": s.get("state"), "description": s.get("description"),
                             "error": s.get("error_message")})
            return {"tasks": rows}
        except Exception as exc:  # noqa: BLE001
            return {"error": gee_auth._explain(str(exc))}
    try:
        info = next((t for t in ee.batch.Task.list() if t.id == task_id), None)
        if info is None:
            return {
                "error": f"No encuentro la tarea {task_id} (¿otro proyecto o ya expiró?)."
            }
        st = info.status()
    except Exception as exc:  # noqa: BLE001
        return {"error": gee_auth._explain(str(exc))}
    state = st.get("state")
    gee_exports.update_state(task_id, state, st.get("error_message"))
    out: dict[str, Any] = {
        "task_id": task_id,
        "state": state,
        "description": st.get("description"),
    }
    if state == "COMPLETED":
        out["next_step"] = (
            "El archivo ya esta en tu Google Drive (carpeta indicada al exportar). gee_download_export(task_id) lo baja al workspace."
        )
    elif state in ("FAILED", "CANCELLED"):
        out["error"] = st.get("error_message") or f"La tarea termino en {state}."
    return out


@mcp.tool()
async def gee_task_status(task_id: str = "") -> dict[str, Any]:
    """Estado de una exportación a Drive iniciada con gee_composite(to_drive=true):
    READY, RUNNING, COMPLETED o FAILED. Sin `task_id` lista las últimas tareas del proyecto. El usuario ya ve
    el estado en la WebUI (GEE > Exportaciones): consúltala solo si te lo pide o para diagnosticar un fallo."""
    return await asyncio.to_thread(_task_status_impl, task_id)


# ------------------------------------------------------------------------------
# Validacion del GeoTIFF generado y descarga de exportaciones desde Drive
# ------------------------------------------------------------------------------

MAX_VALIDATE_PX = 25_000_000  # por encima se lee submuestreado (nearest): basta para porcentajes y estadisticas
VALID_PCT_MIN = 99.0
OUTSIDE_PCT_MAX = 1.0
ZERO_PCT_MAX = 0.5
MAX_DRIVE_BYTES = 4 * 1024**3


def _grow(mask: Any, n: int = 1) -> Any:
    """Dilata una mascara booleana `n` pixeles (8 vecinos), sin scipy."""
    import numpy as np

    out = mask.copy()
    for _ in range(n):
        p = np.pad(out, 1)
        out = np.zeros_like(out)
        for dy in (0, 1, 2):
            for dx in (0, 1, 2):
                out |= p[dy : dy + mask.shape[0], dx : dx + mask.shape[1]]
    return out


def _validate_impl(
    path: str,
    bbox: list[float] | None = None,
    region: str = "",
    region_filter: str = "",
) -> dict[str, Any]:
    from atlasgeo_ai.gateway.pathguard import within_workspace

    raw = str(path or "").strip()
    if not raw:
        return {"error": "Indica `path`: el GeoTIFF a validar (p. ej. el output_path de gee_composite)."}
    pth = Path(raw)
    if not pth.is_file():
        return {"error": f"No existe el archivo: {raw}"}
    if not within_workspace(pth):
        return {"error": "El archivo debe estar dentro de un workspace registrado."}
    aoi = None
    if (region and str(region).strip()) or bbox:
        aoi, err = _resolve_region(bbox, region, region_filter)
        if err:
            return {"error": err}
    try:
        import numpy as np
        import rasterio
        from rasterio.features import geometry_mask
        from rasterio.warp import transform_geom
    except ImportError as exc:
        return {"error": f"Falta una dependencia para validar el raster ({exc}). Instala rasterio."}
    try:
        with rasterio.open(pth) as ds:
            step = max(1, math.ceil(math.sqrt(ds.width * ds.height / MAX_VALIDATE_PX)))
            shape = (ds.count, math.ceil(ds.height / step), math.ceil(ds.width / step))
            data = ds.read(out_shape=shape, masked=True)
            transform = ds.transform * ds.transform.scale(ds.width / shape[2], ds.height / shape[1])
            epsg = ds.crs.to_epsg() if ds.crs else None
            info: dict[str, Any] = {
                "path": str(pth),
                "size_bytes": pth.stat().st_size,
                "width": ds.width,
                "height": ds.height,
                "bands": ds.count,
                "dtype": ds.dtypes[0],
                "nodata": ds.nodata,
                "crs": f"EPSG:{epsg}" if epsg else (ds.crs.to_string() if ds.crs else None),
                "pixel_size": [round(abs(ds.res[0]), 8), round(abs(ds.res[1]), 8)],
                "bounds": [round(v, 6) for v in ds.bounds],
                "sampled": step > 1,
            }
            valid = ~np.ma.getmaskarray(data).any(axis=0)
            issues: list[str] = []
            if ds.nodata is None:
                issues.append("El raster no declara nodata: los huecos se leen como datos.")
            if epsg is None:
                issues.append("El CRS no se reconoce como un EPSG.")
            inside = np.ones(valid.shape, dtype=bool)
            if aoi is not None:
                geom = aoi["geometry"]
                if ds.crs and epsg != 4326:
                    geom = transform_geom("EPSG:4326", ds.crs, geom)
                inside = geometry_mask([geom], out_shape=valid.shape, transform=transform, invert=True)
                # Un pixel de borde cae parcialmente dentro del poligono: se excluye 1 pixel de cada lado.
                core = ~_grow(~inside)
                far = ~_grow(inside)
                outside_n = int(far.sum())
                info["aoi"] = aoi["name"] or "bbox"
                info["valid_pct_inside_aoi"] = round(100 * float(valid[core].mean()), 2) if core.any() else None
                info["valid_pct_outside_aoi"] = round(100 * float(valid[far].mean()), 2) if outside_n else 0.0
                if outside_n and info["valid_pct_outside_aoi"] > OUTSIDE_PCT_MAX:
                    issues.append(
                        f"No esta recortado al AOI: {info['valid_pct_outside_aoi']}% de los pixeles fuera del poligono "
                        "tienen dato."
                    )
                if info["valid_pct_inside_aoi"] is not None and info["valid_pct_inside_aoi"] < VALID_PCT_MIN:
                    issues.append(
                        f"Solo {info['valid_pct_inside_aoi']}% del AOI tiene dato (nubes, escena que no cubre el area "
                        "o huecos)."
                    )
            else:
                info["valid_pct"] = round(100 * float(valid.mean()), 2)
            use = valid & inside
            if np.issubdtype(data.dtype, np.floating) and (ds.nodata or 0) != 0 and use.any():
                zeros = (data.filled(1) == 0).all(axis=0) & use
                zero_pct = round(100 * float(zeros.sum()) / float(use.sum()), 2)
                info["exact_zero_pct"] = zero_pct
                if zero_pct > ZERO_PCT_MAX:
                    issues.append(
                        f"{zero_pct}% de los pixeles valen exactamente 0: pueden ser pixeles enmascarados escritos "
                        "como 0 en vez de nodata."
                    )
            info["stats"] = [
                {
                    "band": i + 1,
                    "min": round(float(data[i][use].min()), 4),
                    "max": round(float(data[i][use].max()), 4),
                    "mean": round(float(data[i][use].mean()), 4),
                }
                if use.any()
                else {"band": i + 1, "min": None, "max": None, "mean": None}
                for i in range(ds.count)
            ]
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_validate_output fallo: {exc}")
        return {"error": f"No pude leer el raster: {exc}"}
    info["ok"] = not issues
    info["issues"] = issues
    return info


@mcp.tool()
async def gee_validate_output(
    path: str,
    bbox: list[float] | None = None,
    region: str = "",
    region_filter: str = "",
) -> dict[str, Any]:
    """Comprueba un GeoTIFF generado (el `output_path` de gee_composite o gee_download_export): CRS, tamano de pixel,
    tipo de dato, nodata, estadisticas por banda y, si pasas el AOI (`region`/`bbox`), el % de pixeles con dato
    dentro del AOI y fuera de el (debe ser ~0 si esta recortado), mas una lista `issues` con lo que esta mal
    (sin recorte, huecos, ceros falsos, CRS sin EPSG). Solo lectura; el archivo debe estar en un workspace."""
    return await asyncio.to_thread(_validate_impl, path, bbox, region, region_filter)


def _drive_service(ee: Any) -> Any:
    """Cliente de la API de Drive con la MISMA sesion de Google que Earth Engine (el login ya pide permiso de Drive)."""
    from googleapiclient.discovery import build

    return build("drive", "v3", credentials=ee.data.get_persistent_credentials(), cache_discovery=False)


def _drive_q(text: str) -> str:
    return text.replace("\\", "\\\\").replace("'", "\\'")


def _drive_download(svc: Any, file_id: str, dest: Path) -> Path:
    """Baja un archivo de Drive a `dest` (atomico: .part + os.replace)."""
    from googleapiclient.http import MediaIoBaseDownload

    tmp = dest.with_name(dest.name + ".part")
    try:
        with open(tmp, "wb") as fh:
            dl = MediaIoBaseDownload(fh, svc.files().get_media(fileId=file_id), chunksize=16 * 1024 * 1024)
            done = False
            while not done:
                _, done = dl.next_chunk()
        return Path(_replace_unlocked(str(tmp), str(dest)))
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _download_export_impl(
    task_id: str = "", name: str = "", output_dir: str = "", workspace: str = ""
) -> dict[str, Any]:
    task_id, name = (task_id or "").strip(), (name or "").strip()
    if not task_id and not name:
        return {"error": "Indica `task_id` (el de gee_composite con to_drive) o `name` (la descripcion de la exportacion)."}
    target = _workspace_target("", workspace)
    out_dir = Path(output_dir) if output_dir else (target[1] / "outputs" / "gee" if target else None)
    if out_dir is None:
        return {"error": "No hay workspace donde guardar: elige uno (workspace_select) o indica `workspace`."}
    if output_dir:
        from atlasgeo_ai.gateway.pathguard import within_workspace

        if not within_workspace(out_dir):
            return {"error": "output_dir debe estar dentro de un workspace registrado."}
    ee, err = _get_ee()
    if err:
        return {"error": err}
    desc, folder = name, ""
    try:
        if task_id:
            task = next((t for t in ee.batch.Task.list() if t.id == task_id), None)
            if task is None:
                return {"error": f"No encuentro la tarea {task_id} (¿otro proyecto o ya expiro?)."}
            st = task.status()
            gee_exports.update_state(task_id, st.get("state"), st.get("error_message"))
            if st.get("state") != "COMPLETED":
                return {
                    "error": f"La exportacion esta en estado {st.get('state')}: espera a que termine (COMPLETED).",
                    "state": st.get("state"),
                    "task_id": task_id,
                }
            desc = st.get("description") or ""
            folder = next((e.get("folder", "") for e in gee_exports.list_exports() if e.get("task_id") == task_id), "")
        desc = desc[:-4] if desc.lower().endswith(".tif") else desc
        if not desc:
            return {"error": "La exportacion no tiene descripcion: pasa `name`."}
        svc = _drive_service(ee)
        q = f"trashed=false and mimeType!='application/vnd.google-apps.folder' and name contains '{_drive_q(desc)}'"
        if folder:
            fq = f"trashed=false and mimeType='application/vnd.google-apps.folder' and name='{_drive_q(folder)}'"
            ids = [f["id"] for f in svc.files().list(q=fq, fields="files(id)", pageSize=20).execute().get("files", [])]
            if ids:
                q += " and (" + " or ".join(f"'{i}' in parents" for i in ids) + ")"
        found = svc.files().list(
            q=q, fields="files(id,name,size,createdTime)", pageSize=100, orderBy="createdTime desc"
        ).execute().get("files", [])
        newest: dict[str, dict[str, Any]] = {}
        for f in found:  # varias exportaciones con el mismo nombre: la mas reciente
            n = f["name"]
            if (n == f"{desc}.tif" or (n.startswith(f"{desc}-") and n.lower().endswith(".tif"))) and n not in newest:
                newest[n] = f
        if not newest:
            where = f" (carpeta {folder})" if folder else ""
            return {
                "error": f"No hay '{desc}.tif' en tu Google Drive{where}. "
                "Si la exportacion acaba de terminar, reintenta en un minuto."
            }
        if sum(int(f.get("size") or 0) for f in newest.values()) > MAX_DRIVE_BYTES:
            return {"error": "La exportacion supera el limite de 4 GB para bajarla por aqui: descargala desde Drive."}
        out_dir.mkdir(parents=True, exist_ok=True)
        files = []
        for fname, f in sorted(newest.items()):
            dest = out_dir / fname
            dest = _drive_download(svc, f["id"], dest) or dest
            files.append({"name": fname, "output_path": str(dest), "size_bytes": dest.stat().st_size})
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_download_export fallo: {exc}")
        msg = str(exc)
        if "insufficient" in msg.lower() or "403" in msg or "accessNotConfigured" in msg or "has not been used" in msg:
            return {
                "error": "Google rechazo el acceso a Drive (permiso o API de Drive desactivada en el proyecto). Vuelve a "
                "iniciar sesion con Google (`atlasgeo gee login`) aceptando el permiso de Drive y activa la API de "
                f"Google Drive en el proyecto. Detalle: {msg[:200]}"
            }
        return {"error": gee_auth._explain(msg)}
    return {
        "status": "ok",
        "task_id": task_id or None,
        "description": desc,
        "drive_folder": folder or None,
        "output_dir": str(out_dir),
        "files": files,
        "next_step": "Comprueba el resultado con gee_validate_output (pasa region=<AOI> para verificar el recorte)."
        + (" La exportacion vino en varias partes: unelas con un mosaico." if len(files) > 1 else ""),
    }


@mcp.tool()
async def gee_download_export(
    task_id: str = "", name: str = "", output_dir: str = "", workspace: str = ""
) -> dict[str, Any]:
    """Baja a tu workspace (`<workspace>/outputs/gee/`) el GeoTIFF de una exportacion a Drive ya COMPLETED
    (la que lanzo `gee_composite(to_drive=true)`): pasa su `task_id` (o `name` = descripcion de la tarea). Usa la
    misma sesion de Google que Earth Engine. Sirve cuando el resultado no cabe en la descarga directa (48 MiB) o
    cuando quieres tener en local lo que exportaste a Drive. Luego valida con gee_validate_output."""
    return await asyncio.to_thread(_download_export_impl, task_id, name, output_dir, workspace)


def _preload_native() -> None:
    """Importa en el hilo principal las librerias con extensiones C (numpy/shapely/geopandas/ee).

    Con transporte stdio, importarlas por primera vez desde el hilo de `asyncio.to_thread` (lo que hacia
    `load_region` al recibir un `region=`) dejaba la carga de la DLL colgada para siempre: gee_composite
    no respondia nunca aunque `gee_status` si. Importadas aqui, las herramientas solo reutilizan el modulo.
    """
    for mod in (
        "numpy",
        "shapely.geometry",
        "shapely.ops",
        "pandas",
        "pyproj",
        "pyogrio",
        "pyogrio.raw",
        "geopandas",
        "ee",
    ):
        try:
            __import__(mod)
        except (
            Exception
        ) as exc:  # noqa: BLE001 - opcional: sin ellas la herramienta devuelve su error normal
            log.warning(f"[gee] no se pudo precargar {mod}: {exc}")
    try:
        __import__("fiona")  # motor alternativo de geopandas (si esta instalado)
    except Exception:  # noqa: BLE001
        pass
    # `gpd.read_file` importa perezoso sus drivers: una lectura de prueba aqui evita que ocurra por
    # primera vez dentro de asyncio.to_thread (mismo cuelgue de DLL).
    try:
        import json as _json
        import tempfile

        import geopandas as gpd

        with tempfile.TemporaryDirectory() as tmp:
            probe = os.path.join(tmp, "probe.geojson")
            with open(probe, "w", encoding="utf-8") as fh:
                _json.dump(
                    {
                        "type": "FeatureCollection",
                        "features": [
                            {
                                "type": "Feature",
                                "properties": {},
                                "geometry": {"type": "Point", "coordinates": [0, 0]},
                            }
                        ],
                    },
                    fh,
                )
            gpd.read_file(probe)
    except Exception as exc:  # noqa: BLE001
        log.warning(f"[gee] no se pudo precargar la lectura de vectores: {exc}")


if __name__ == "__main__":
    _preload_native()
    mcp.run()
