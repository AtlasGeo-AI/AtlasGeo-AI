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
import time
import urllib.error
import urllib.request
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from atlasgeo_ai.builtin_mcps import get_logger
from atlasgeo_ai.paths import user_home
from atlasgeo_ai.tools import gee_assets, gee_auth, gee_exports, gee_recipes
from atlasgeo_ai.tools.gee_recipes import (
    ASSET_PREFIX,
    INDICES,
    PRESETS,
    SCL_MASK_CLASSES,
)

log = get_logger("gee-mcp", server_name="gee")

mcp = FastMCP("GEE-Server")

# Limite de GEE para descarga directa (32 MB por peticion, rejilla maxima 10000): se deja margen.
MAX_DOWNLOAD_BYTES = 30 * 1024 * 1024
MAX_GRID = 10000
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
) -> str:
    """Sin `output_path`: siempre `<workspace>/outputs/gee/`. Los resultados nunca van al perfil del usuario."""
    return str(
        folder
        / "outputs"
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
    if max_cloud is not None and p.get("cloud_prop"):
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
    limit = _clamp_limit(limit, 50, 200)
    ee, err = _get_ee()
    if err:
        return {"error": err}
    try:
        geom = _geom(ee, r["geometry"])
        col = _collection(
            ee, p, geom, date_start, date_end, max_cloud_cover, orbit_pass
        )
        n = int(col.size().getInfo())
        props = ["system:index", "system:time_start"] + (
            [p["cloud_prop"]] if p.get("cloud_prop") else []
        )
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
    orbit_pass: str = "",
) -> dict[str, Any]:
    """Cuenta y lista las escenas disponibles (fecha y % de nubes) en GEE para un area y un periodo.

    `sensor`: sentinel2 | landsat8 | landsat9 | modis-vi | sentinel1 | asset:<id de tu asset>. Area: `bbox`
    en lon/lat WGS84, o `region` = ruta de un archivo de poligonos (con `region_filter` para elegir uno,
    p. ej. el distrito). `orbit_pass` (solo sentinel1): ASCENDING | DESCENDING. Es una consulta ligera
    (no descarga nada)."""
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


def _write_atomic(path: str, data: bytes) -> None:
    tmp = f"{path}.part"
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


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
                _write_atomic(out_path, zf.read(tifs[0]))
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
    _write_atomic(out_path, data)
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
    orbit_pass: str = "",
    scene_ids: list[str] | None = None,
    best_scene: bool = False,
    workspace: str = "",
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
    scale = _scale_or(scale, p["res"])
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
        orbit_pass,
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
            orbit_pass,
            scene_ids,
            best_scene,
        )
        if n == 0:
            return {
                "error": "No hay escenas para ese area/periodo/nubosidad. Amplía fechas o sube max_cloud_cover.",
                "count": 0,
            }
        label = index or "-".join(out_bands) or "asset"
        if to_drive:
            name = _safe_name(f"{sensor}_{label}_{date_start[:10]}_{date_end[:10]}")
            task = ee.batch.Export.image.toDrive(
                image=comp,
                description=name,
                folder=drive_folder or "AtlasGeo AI",
                region=geom,
                scale=scale,
                maxPixels=1e10,
                fileFormat="GeoTIFF",
            )
            task.start()
            gee_exports.record(task.id, name, drive_folder or "AtlasGeo AI", sensor=sensor)
            recipe = _save_recipe(spec, r)  # solo tras iniciar la exportacion con exito
            return {
                "status": "exportando",
                "task_id": task.id,
                "scenes": n,
                "drive_folder": drive_folder or "AtlasGeo AI",
                "recipe": recipe and recipe["name"],
                "next_step": (
                    "La exportacion sigue corriendo en Google (puede tardar minutos). El usuario ve su estado en la "
                    "WebUI > Google Earth Engine > Exportaciones; consulta gee_task_status(task_id) solo si te lo "
                    "pide. Al terminar el archivo aparece en su Google Drive."
                ),
            }
        url = comp.getDownloadURL(
            {"region": geom, "scale": scale, "crs": "EPSG:4326", "format": "GEO_TIFF"}
        )
        path = output_path or _default_output(
            sensor, label, date_start, date_end, target[1]
        )
        got = _download(url, path)
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_composite fallo: {exc}")
        return {"error": gee_auth._explain(str(exc))}
    recipe = _save_recipe(spec, r)  # solo tras descargar con exito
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
) -> dict[str, Any]:
    """Compone en los servidores de Google un mosaico sin nubes del periodo (mediana por defecto) y
    descarga solo el recorte como GeoTIFF. La laptop no procesa escenas.

    Para UNA sola imagen: `scene_ids` = los `id` de gee_search (p. ej. un tile concreto) o `best_scene=true`
    (la de menos nubes del periodo). Sin `output_path`, el GeoTIFF se guarda en `<workspace>/outputs/gee/`
    (el de tu sesion; el gateway pasa `workspace` solo); la respuesta trae `workspace` y `output_path`.

    Area: `bbox` (lon/lat WGS84) o `region` = archivo de poligonos (.geojson/.shp/.gpkg/.kml/.zip) y
    `region_filter` = texto para quedarte con un poligono (p. ej. el nombre del distrito). Si el usuario tiene un
    AOI, pasa SIEMPRE `region` (no `bbox`): GEE recorta cada escena al AOI antes de procesar y el GeoTIFF ya sale
    recortado, asi que NO lo recortes de nuevo en QGIS/ENVI. `sensor`:
    sentinel2 | landsat8 | landsat9 | modis-vi | sentinel1 | asset:<id de tu asset>. `index`: ndvi, ndwi,
    mndwi, ndmi, nbr, savi, evi (opticos); vacío = `bands`. `scale` en metros (0 = nativa). Descarga directa
    ~32 MB: si no cabe, te dice qué `scale` usar, o `to_drive=true` exporta a tu Google Drive (luego
    gee_task_status). De cada ejecución se guarda solo su código (gee_list_recipes). Para ver el resultado en un
    mapa ANTES de descargar usa `gee_preview`. `orbit_pass` (solo sentinel1): ASCENDING | DESCENDING.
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
) -> dict[str, Any]:
    """Genera el codigo equivalente sin tocar Google (no requiere sesion)."""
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
    if reducer not in REDUCERS:
        return {"error": f"reducer debe ser uno de {REDUCERS}."}
    lang = (lang or "").strip().lower()
    if lang and lang not in ("py", "js", "both", "python", "javascript", "ambos"):
        return {"error": "lang debe ser py, js o both."}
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
) -> dict[str, Any]:
    """Devuelve el código equivalente del análisis y lo guarda (una sola vez, indexado). `lang`: 'py'
    (Python con earthengine-api), 'js' (Code Editor de GEE) o 'both'; vacío = la preferencia del usuario
    (WebUI → GEE → Código). No ejecuta nada en Google."""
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
            "El archivo ya esta en tu Google Drive (carpeta indicada al exportar)."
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
