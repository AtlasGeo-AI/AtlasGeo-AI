"""Construccion lazy de imagenes y colecciones (mascara de nubes, indices, bandas, cobertura de escenas, receta)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine.logger import log
from atlasgeo_ai.builtin_mcps.gee.engine.settings import COVERAGE_TOL_PCT, MAX_SAME_DAY
from atlasgeo_ai.tools import gee_auth, gee_recipes
from atlasgeo_ai.tools.gee_recipes import INDICES, SCL_MASK_CLASSES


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


def _index_image(ee: Any, img: Any, name: str) -> Any:
    b = lambda n: img.select(n)  # noqa: E731
    if name in ("ndvi", "ndwi", "mndwi", "ndmi", "nbr"):
        a, c = INDICES[name]
        return img.normalizedDifference([a, c]).rename(name)
    if name == "savi":
        return (
            b("nir")
            .subtract(b("red"))
            .divide(b("nir").add(b("red")).add(gee_recipes.SAVI_L))
            .multiply(1 + gee_recipes.SAVI_L)
            .rename("savi")
        )
    if name == "evi":
        num = b("nir").subtract(b("red")).multiply(gee_recipes.EVI_G)
        den = (
            b("nir").add(b("red").multiply(gee_recipes.EVI_C1))
            .subtract(b("blue").multiply(gee_recipes.EVI_C2)).add(gee_recipes.EVI_L)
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
