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
import math
import os
import urllib.request
import zipfile
from datetime import date
from typing import Any

from mcp.server.fastmcp import FastMCP

from atlas_ai.builtin_mcps import get_logger
from atlas_ai.paths import user_home
from atlas_ai.tools import gee_auth, gee_recipes
from atlas_ai.tools.gee_recipes import ASSET_PREFIX, INDICES, PRESETS

log = get_logger("gee-mcp", server_name="gee")

mcp = FastMCP("GEE-Server")

# Limite de GEE para descarga directa (32 MB por peticion, rejilla maxima 10000): se deja margen.
MAX_DOWNLOAD_BYTES = 30 * 1024 * 1024
MAX_GRID = 10000
REDUCERS = ("median", "mean", "min", "max")

_state: dict[str, Any] = {"ee": None}


# ------------------------------------------------------------------------------
# Inicializacion y validaciones (sin tocar la red salvo ee.Initialize)
# ------------------------------------------------------------------------------


def _get_ee() -> tuple[Any, str | None]:
    """Devuelve (modulo ee ya inicializado, None) o (None, mensaje accionable)."""
    if _state["ee"] is not None:
        return _state["ee"], None
    st = gee_auth.status()
    if not st["installed"]:
        return (
            None,
            'Falta earthengine-api. Instalalo: uv pip install "earthengine-api>=1.0".',
        )
    if not st["logged_in"]:
        return (
            None,
            "No has iniciado sesion con Google. Usa el boton «Conectar con Google» de la WebUI (pestaña GEE) o `atlas-ai gee login`.",
        )
    if not st["project"]:
        return (
            None,
            "Falta el ID de tu proyecto de Google Cloud: `atlas-ai gee project <id>` (o en la WebUI).",
        )
    try:
        import ee  # type: ignore

        ee.Initialize(project=st["project"])
    except Exception as exc:  # noqa: BLE001
        return None, "No se pudo inicializar Earth Engine: " + gee_auth._explain(
            str(exc)
        )
    _state["ee"] = ee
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
    except ValueError:
        return "Las fechas deben ser ISO 8601 (AAAA-MM-DD)."
    if d0 >= d1:
        return "date_start debe ser anterior a date_end."
    return None


def _preset(sensor: str) -> tuple[dict[str, Any] | None, str | None]:
    s = (sensor or "").strip()
    if s.lower().startswith(ASSET_PREFIX):
        asset = s[len(ASSET_PREFIX) :].strip()
        if not asset:
            return (
                None,
                "Indica el id del asset: sensor='asset:users/tu_usuario/mi_imagen' o 'asset:projects/<proyecto>/assets/<nombre>'.",
            )
        return gee_recipes.custom_preset(asset), None
    p = PRESETS.get(s.lower())
    if p is None:
        return (
            None,
            f"Sensor '{sensor}' no soportado. Disponibles: {', '.join(sorted(PRESETS))} o 'asset:<id de tu asset en GEE>'.",
        )
    return p, None


def _resolve_region(
    bbox: Any, region: str, region_filter: str
) -> tuple[dict[str, Any] | None, str | None]:
    """Region de trabajo: poligono de un archivo (`region`) o rectangulo (`bbox`)."""
    if region and str(region).strip():
        try:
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


def estimate_download(bbox: list[float], scale: float, n_bands: int) -> dict[str, Any]:
    """Tamano aproximado de la descarga directa y escala minima para que quepa en el limite de GEE."""
    minx, miny, maxx, maxy = (float(v) for v in bbox)
    mid_lat = math.radians((miny + maxy) / 2)
    width_m = (maxx - minx) * 111_320 * max(math.cos(mid_lat), 0.01)
    height_m = (maxy - miny) * 110_540
    cols, rows = math.ceil(width_m / scale), math.ceil(height_m / scale)
    size = cols * rows * max(n_bands, 1) * 4
    fits = size <= MAX_DOWNLOAD_BYTES and max(cols, rows) <= MAX_GRID
    min_scale = max(
        math.sqrt(width_m * height_m * max(n_bands, 1) * 4 / MAX_DOWNLOAD_BYTES),
        max(width_m, height_m) / MAX_GRID,
    )
    return {
        "cols": cols,
        "rows": rows,
        "bytes": size,
        "mb": round(size / 1048576, 1),
        "fits": fits,
        "min_scale_m": math.ceil(min_scale),
    }


def _safe_name(text: str) -> str:
    return gee_recipes.slug(text)


def _default_output(sensor: str, what: str, date_start: str, date_end: str) -> str:
    return str(
        user_home()
        / "gee"
        / f"{_safe_name(sensor)}_{_safe_name(what)}_{date_start[:10]}_{date_end[:10]}.tif"
    )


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
        ok = (
            scl.neq(3).And(scl.neq(8)).And(scl.neq(9)).And(scl.neq(10))
        )  # sombra, nube media/alta, cirro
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
) -> Any:
    if p["kind"] == "custom":
        info = ee.data.getAsset(p["id"])
        if info.get("type") == "IMAGE":
            return ee.ImageCollection([ee.Image(p["id"])])
        return ee.ImageCollection(p["id"]).filterBounds(geom)
    col = (
        ee.ImageCollection(p["id"]).filterBounds(geom).filterDate(date_start, date_end)
    )
    if max_cloud is not None and p.get("cloud_prop"):
        col = col.filter(ee.Filter.lt(p["cloud_prop"], max_cloud))
    return col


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
) -> tuple[Any, int]:
    col = _collection(ee, p, geom, date_start, date_end, max_cloud)
    n = int(col.size().getInfo())
    if n == 0:
        return None, 0
    prepared = col.map(lambda im: _prepare(ee, p, ee.Image(im), mask_clouds))
    if index:
        prepared = prepared.map(lambda im: _index_image(ee, ee.Image(im), index))
    comp = getattr(prepared, reducer)()
    if out_bands:
        comp = comp.select(out_bands)
    return comp.clip(geom), n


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
) -> dict[str, Any]:
    return {
        "sensor": sensor,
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
    }


def _save_recipe(spec: dict[str, Any], r: dict[str, Any]) -> dict[str, Any] | None:
    try:
        return gee_recipes.save_recipe(
            spec,
            r["geometry"],
            region_name=r.get("name", ""),
            project=gee_auth.project_id(),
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
async def gee_status() -> dict[str, Any]:
    """Estado de Google Earth Engine: si esta instalado, si hay sesion de Google, el proyecto y qué
    falta. Llámala primero. Si no esta listo, explica al usuario `next_step` (iniciar sesion con
    Google es una accion suya: boton «Conectar con Google» en la WebUI o `atlas-ai gee login`).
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
        # lo que el usuario eligio en la WebUI: area dibujada/cargada (`aoi.path` va como `region`,
        # con `aoi.region_filter` como `region_filter`) y asset propio (`asset`, como `sensor=asset:<id>`)
        "ui_context": gee_recipes.load_context(),
    }


def _search_impl(
    bbox: list[float],
    date_start: str,
    date_end: str,
    sensor: str,
    max_cloud_cover: float | None,
    limit: int,
    region: str = "",
    region_filter: str = "",
) -> dict[str, Any]:
    err = _check_dates(date_start, date_end)
    if err:
        return {"error": err}
    r, err = _resolve_region(bbox, region, region_filter)
    if err:
        return {"error": err}
    p, err = _preset(sensor)
    if err:
        return {"error": err}
    ee, err = _get_ee()
    if err:
        return {"error": err}
    try:
        geom = _geom(ee, r["geometry"])
        col = _collection(ee, p, geom, date_start, date_end, max_cloud_cover)
        n = int(col.size().getInfo())
        props = ["system:index", "system:time_start"] + (
            [p["cloud_prop"]] if p.get("cloud_prop") else []
        )
        feats = (
            col.sort("system:time_start")
            .limit(max(1, min(limit, 200)))
            .toList(200)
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
                    date.fromtimestamp(t / 1000).isoformat()
                    if isinstance(t, (int, float))
                    else None
                ),
                "cloud": f.get(p["cloud_prop"]) if p.get("cloud_prop") else None,
            }
        )
    return {
        "sensor": sensor,
        "collection": p["id"],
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
) -> dict[str, Any]:
    """Cuenta y lista las escenas disponibles (fecha y % de nubes) en GEE para un area y un periodo.

    `sensor`: sentinel2 | landsat8 | landsat9 | modis-vi | sentinel1 | asset:<id de tu asset>. Area: `bbox`
    en lon/lat WGS84, o `region` = ruta de un archivo de poligonos (con `region_filter` para elegir uno,
    p. ej. el distrito). Es una consulta ligera (no descarga nada)."""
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
    )


def _download(url: str, out_path: str) -> dict[str, Any]:
    with urllib.request.urlopen(
        url, timeout=300
    ) as resp:  # noqa: S310 - URL temporal firmada por Earth Engine
        data = resp.read()
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    if data[:2] == b"PK":  # varias bandas: viene un zip con un .tif por banda
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            tifs = [n for n in zf.namelist() if n.lower().endswith((".tif", ".tiff"))]
            if len(tifs) == 1:
                with open(out_path, "wb") as fh:
                    fh.write(zf.read(tifs[0]))
                return {
                    "output_path": out_path,
                    "size_bytes": os.path.getsize(out_path),
                }
            folder = os.path.splitext(out_path)[0]
            os.makedirs(folder, exist_ok=True)
            zf.extractall(folder)
            return {
                "output_dir": folder,
                "files": sorted(tifs),
                "size_bytes": len(data),
            }
    with open(out_path, "wb") as fh:
        fh.write(data)
    return {"output_path": out_path, "size_bytes": len(data)}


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
) -> dict[str, Any]:
    err = _check_dates(date_start, date_end)
    if err:
        return {"error": err}
    r, err = _resolve_region(bbox, region, region_filter)
    if err:
        return {"error": err}
    p, err = _preset(sensor)
    if err:
        return {"error": err}
    index = (index or "").strip().lower()
    out_bands, err = _bands_for(p, index, bands)
    if err:
        return {"error": err}
    if reducer not in REDUCERS:
        return {"error": f"reducer debe ser uno de {REDUCERS}."}
    scale = float(scale) if scale and scale > 0 else float(p["res"])
    est = estimate_download(r["bbox"], scale, len(out_bands) or 1)
    if not est["fits"] and not to_drive:
        return {
            "error": (
                f"El resultado pesaria ~{est['mb']} MB ({est['cols']}x{est['rows']} px): supera el limite de descarga "
                f"directa de GEE (~32 MB). Usa scale>={est['min_scale_m']} m, reduce la region, o `to_drive=true` "
                "para exportarlo a tu Google Drive."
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
    )
    try:
        geom = _geom(ee, r["geometry"])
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
        )
        if n == 0:
            return {
                "error": "No hay escenas para ese area/periodo/nubosidad. Amplía fechas o sube max_cloud_cover.",
                "count": 0,
            }
        label = index or "-".join(out_bands) or "asset"
        recipe = _save_recipe(spec, r)
        if to_drive:
            name = _safe_name(f"{sensor}_{label}_{date_start[:10]}_{date_end[:10]}")
            task = ee.batch.Export.image.toDrive(
                image=comp,
                description=name,
                folder=drive_folder or "AtlasAI",
                region=geom,
                scale=scale,
                maxPixels=1e10,
                fileFormat="GeoTIFF",
            )
            task.start()
            return {
                "status": "exportando",
                "task_id": task.id,
                "scenes": n,
                "drive_folder": drive_folder or "AtlasAI",
                "recipe": recipe and recipe["name"],
                "next_step": "Consulta gee_task_status(task_id); al terminar el archivo aparece en tu Google Drive.",
            }
        url = comp.getDownloadURL(
            {"region": geom, "scale": scale, "crs": "EPSG:4326", "format": "GEO_TIFF"}
        )
        path = output_path or _default_output(sensor, label, date_start, date_end)
        got = _download(url, path)
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_composite fallo: {exc}")
        return {"error": gee_auth._explain(str(exc))}
    return {
        "status": "ok",
        "sensor": sensor,
        "scenes_used": n,
        "reducer": reducer,
        "bands": out_bands,
        "scale_m": scale,
        "crs": "EPSG:4326",
        "cloud_masked": bool(mask_clouds and p.get("mask")),
        "region": {
            "name": r["name"],
            "area_km2": r["area_km2"],
            "simplified": r["simplified"],
        },
        "recipe": recipe and recipe["name"],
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
) -> dict[str, Any]:
    """Compone en los servidores de Google un mosaico sin nubes del periodo (mediana por defecto) y
    descarga solo el recorte como GeoTIFF. La laptop no procesa escenas.

    Area: `bbox` (lon/lat WGS84) o `region` = archivo de poligonos (.geojson/.shp/.gpkg/.kml/.zip) y
    `region_filter` = texto para quedarte con un poligono (p. ej. el nombre del distrito). `sensor`:
    sentinel2 | landsat8 | landsat9 | modis-vi | sentinel1 | asset:<id de tu asset>. `index`: ndvi, ndwi,
    mndwi, ndmi, nbr, savi, evi (opticos); vacío = `bands`. `scale` en metros (0 = nativa). Descarga directa
    ~32 MB: si no cabe, te dice qué `scale` usar, o `to_drive=true` exporta a tu Google Drive (luego
    gee_task_status). De cada ejecución se guarda solo su código (gee_list_recipes). Para ver el resultado en un
    mapa ANTES de descargar usa `gee_preview`."""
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
) -> dict[str, Any]:
    err = _check_dates(date_start, date_end)
    if err:
        return {"error": err}
    r, err = _resolve_region(bbox, region, region_filter)
    if err:
        return {"error": err}
    p, err = _preset(sensor)
    if err:
        return {"error": err}
    index = (index or "").strip().lower()
    out_bands, err = _bands_for(p, index, bands)
    if err:
        return {"error": err}
    if reducer not in REDUCERS:
        return {"error": f"reducer debe ser uno de {REDUCERS}."}
    ee, err = _get_ee()
    if err:
        return {"error": err}
    scale = float(scale) if scale and scale > 0 else float(p["res"])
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
    )
    try:
        geom = _geom(ee, r["geometry"])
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
        )
        if n == 0:
            return {
                "error": "No hay escenas para ese area/periodo/nubosidad. Amplía fechas o sube max_cloud_cover.",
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
    x0, y0, x1, y1 = r["bbox"]
    return {
        "status": "ok",
        "tile_url": tile_url,
        "vis": vis,
        "variable": target,
        "stats": stats,
        "scenes_used": n,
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
        "js": gee_recipes.to_js(spec, r["geometry"], recipe["name"] if recipe else ""),
        "python": gee_recipes.to_py(
            spec, r["geometry"], gee_auth.project_id(), recipe["name"] if recipe else ""
        ),
        "note": "Las teselas son temporales (Google las caduca en horas). Nada se descargo: usa gee_composite para bajar el GeoTIFF.",
    }


@mcp.tool()
async def gee_preview(
    bbox: list[float] | None = None,
    date_start: str = "",
    date_end: str = "",
    sensor: str = "sentinel2",
    index: str = "ndvi",
    bands: list[str] | None = None,
    reducer: str = "median",
    max_cloud_cover: float | None = 30.0,
    mask_clouds: bool = True,
    scale: float = 0.0,
    region: str = "",
    region_filter: str = "",
) -> dict[str, Any]:
    """Vista previa SIN descargar: el resultado se ve como capa de mapa (teselas de Google) en la
    pestaña «Google Earth Engine» de la WebUI, con estadísticas del área y el código equivalente.
    Devuelve `tile_url`, `stats` (media/mín/máx), `js` (Code Editor) y `python`, y guarda la receta.
    Úsala antes de `gee_composite`: el usuario aprueba el resultado y luego se descarga.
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
    )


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
) -> dict[str, Any]:
    err = _check_dates(date_start, date_end)
    if err:
        return {"error": err}
    r, err = _resolve_region(bbox, region, region_filter)
    if err:
        return {"error": err}
    p, err = _preset(sensor)
    if err:
        return {"error": err}
    index = (index or "").strip().lower()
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
    scale = float(scale) if scale and scale > 0 else float(p["res"]) * 10
    ee, err = _get_ee()
    if err:
        return {"error": err}
    try:
        geom = _geom(ee, r["geometry"])
        col = _collection(ee, p, geom, date_start, date_end, max_cloud_cover)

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
            .limit(max(1, min(limit, 5000)))
            .getInfo()["features"]
        )
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_timeseries fallo: {exc}")
        return {"error": gee_auth._explain(str(exc))}
    rows = sorted(
        (
            {
                "date": f["properties"]["date"],
                "value": round(float(f["properties"]["value"]), 4),
            }
            for f in feats
        ),
        key=lambda x: x["date"],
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
    index: str = "ndvi",
    band: str = "",
    max_cloud_cover: float | None = 30.0,
    mask_clouds: bool = True,
    scale: float = 0.0,
    limit: int = 500,
    region: str = "",
    region_filter: str = "",
) -> dict[str, Any]:
    """Serie de tiempo del valor medio de un índice (o banda) dentro del área, escena por escena,
    calculada en Google. Devuelve una tabla pequeña (fecha, valor): ideal para tendencias de
    vegetación o agua sin descargar imágenes. Área: `bbox` o `region`/`region_filter` (polígono de
    un archivo). `scale` en metros (0 = 10x la resolución nativa)."""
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
) -> dict[str, Any]:
    """Genera el codigo equivalente sin tocar Google (no requiere sesion)."""
    err = _check_dates(date_start, date_end)
    if err:
        return {"error": err}
    r, err = _resolve_region(bbox, region, region_filter)
    if err:
        return {"error": err}
    p, err = _preset(sensor)
    if err:
        return {"error": err}
    index = (index or "").strip().lower()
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
    )
    recipe = _save_recipe(spec, r)
    name = recipe["name"] if recipe else ""
    return {
        "js": gee_recipes.to_js(spec, r["geometry"], name),
        "python": gee_recipes.to_py(spec, r["geometry"], gee_auth.project_id(), name),
        "recipe": name,
        "files": recipe,
    }


@mcp.tool()
async def gee_script(
    bbox: list[float] | None = None,
    date_start: str = "",
    date_end: str = "",
    sensor: str = "sentinel2",
    index: str = "ndvi",
    bands: list[str] | None = None,
    reducer: str = "median",
    max_cloud_cover: float | None = 30.0,
    mask_clouds: bool = True,
    scale: float = 0.0,
    region: str = "",
    region_filter: str = "",
) -> dict[str, Any]:
    """Devuelve el código equivalente del análisis (JavaScript para pegar en el Code Editor de GEE y
    Python con earthengine-api) y lo guarda como receta. No ejecuta nada en Google."""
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
    )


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


def _task_status_impl(task_id: str) -> dict[str, Any]:
    ee, err = _get_ee()
    if err:
        return {"error": err}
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
    out: dict[str, Any] = {
        "task_id": task_id,
        "state": state,
        "description": st.get("description"),
    }
    if state == "COMPLETED":
        out["next_step"] = (
            "El archivo ya esta en tu Google Drive (carpeta indicada al exportar)."
        )
    elif state in ("FAILED", "CANCELLED"):
        out["error"] = st.get("error_message") or f"La tarea termino en {state}."
    return out


@mcp.tool()
async def gee_task_status(task_id: str) -> dict[str, Any]:
    """Estado de una exportación a Drive iniciada con gee_composite(to_drive=true):
    READY, RUNNING, COMPLETED o FAILED."""
    return await asyncio.to_thread(_task_status_impl, task_id)


if __name__ == "__main__":
    mcp.run()
