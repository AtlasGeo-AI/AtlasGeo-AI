# ==============================================================================
# SCRIPT_ID: biblioteca_geo
# DESCRIPTION: Metadatos geograficos de un archivo para la Biblioteca global: CRS, extension nativa y en WGS84
#   (para buscar por lugar), resolucion, bandas y un subtipo orientativo (elevacion, imagen, nube, foto con GPS).
#   De las fotos de dron lee el EXIF (GPS, camara, fecha) y el XMP del fabricante (altitud relativa, gimbal,
#   RTK y su precision, velocidad, banda/longitud de onda e irradiancia en camaras multiespectrales).
#   Solo LEE los encabezados (no carga pixeles) y nunca lanza: un archivo ilegible devuelve {"geo_error"}.
# INPUTS: {"path": "Path archivo"}
# OUTPUTS: {"dict": "crs, bbox, bbox_wgs84, res, bandas, subtipo, gps | geo_error"}
# DEPENDENCIES: [rasterio, pillow, laspy (opcional)]
# EPSG_TARGET: 4326 (bbox_wgs84); el resto en el CRS nativo
# ==============================================================================

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.geo_env import use_bundled_geo_data

# PROJ_LIB/GDAL_DATA globales (PostgreSQL, QGIS...) hacen fallar a rasterio con "EPSG code is unknown":
# se usan los datos de su rueda ANTES de importarlo (rasterio se importa dentro de cada lector).
use_bundled_geo_data()

RASTER_EXTS = {".tif", ".tiff", ".img", ".vrt", ".jp2", ".j2k", ".asc", ".dem", ".nc", ".ers"}
POINTCLOUD_EXTS = {".las", ".laz"}
PHOTO_EXTS = {".jpg", ".jpeg"}
_ELEV_HINT = re.compile(r"(dem|dtm|dsm|mdt|mds|srtm|alos|aster|elev|altura|cota|copdem|nasadem)", re.I)


def _crs_label(crs: Any) -> str | None:
    if crs is None:
        return None
    try:
        epsg = crs.to_epsg()
    except Exception:  # noqa: BLE001
        epsg = None
    if epsg:
        return f"EPSG:{epsg}"
    try:
        return (crs.to_string() or "")[:80] or None
    except Exception:  # noqa: BLE001
        return None


def _to_wgs84(crs: Any, bounds: tuple[float, float, float, float]) -> list[float] | None:
    """Bounds nativos -> [minlon, minlat, maxlon, maxlat]. None si no hay CRS o no se puede transformar."""
    if crs is None or bounds is None:
        return None
    try:
        from rasterio.warp import transform_bounds

        b = transform_bounds(crs, "EPSG:4326", *bounds, densify_pts=21)
    except Exception:  # noqa: BLE001
        return None
    if not all(map(_finite, b)) or not (-181 <= b[0] <= b[2] <= 181 and -91 <= b[1] <= b[3] <= 91):
        return None
    return [round(v, 7) for v in b]


def _finite(v: float) -> bool:
    return v == v and abs(v) != float("inf")


def _raster(path: Path) -> dict[str, Any]:
    import rasterio

    with rasterio.open(path) as src:
        b = tuple(src.bounds)
        info: dict[str, Any] = {"crs": _crs_label(src.crs), "bbox": [round(v, 4) for v in b],
                                "bbox_wgs84": _to_wgs84(src.crs, b), "res": [round(abs(r), 6) for r in src.res],
                                "pixeles": [src.width, src.height], "bandas": src.count, "dtype": src.dtypes[0]}
        # Una banda float tambien puede ser un indice (NDVI): solo el nombre la marca como elevacion.
        if src.count == 1 and _ELEV_HINT.search(path.stem):
            info["subtipo"] = "elevacion"
        else:
            info["subtipo"] = "imagen" if src.count >= 3 else "raster"
        return info


def _rational(v: Any) -> float:
    return float(v[0]) / float(v[1]) if isinstance(v, tuple) else float(v)


def _dms_to_deg(dms: Any, ref: Any) -> float:
    d, m, s = (_rational(x) for x in dms)
    deg = d + m / 60 + s / 3600
    return -deg if str(ref).strip().upper() in ("S", "W") else deg


def photo_exif(path: Path) -> dict[str, Any]:
    """GPS (lon, lat, alt), camara y fecha del EXIF de una foto; {} si no tiene GPS. Solo lee el encabezado."""
    from PIL import Image

    with Image.open(path) as img:
        exif = img.getexif()
        gps = exif.get_ifd(0x8825)
        if not gps or 2 not in gps or 4 not in gps:
            return {}
        lat = _dms_to_deg(gps[2], gps.get(1, "N"))
        lon = _dms_to_deg(gps[4], gps.get(3, "E"))
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
            return {}
        sub = exif.get_ifd(0x8769)
        info: dict[str, Any] = {"subtipo": "foto_gps", "gps": [round(lon, 7), round(lat, 7)],
                                "bbox_wgs84": [round(lon, 7), round(lat, 7), round(lon, 7), round(lat, 7)],
                                "pixeles": [img.width, img.height]}
        if 6 in gps:
            alt = _rational(gps[6])
            info["gps"].append(round(-alt if gps.get(5) in (1, b"\x01") else alt, 2))
        camara = " ".join(str(exif.get(t, "")).strip("\x00 ") for t in (271, 272)).strip()
        if camara:
            info["camara"] = camara
        fecha = str(sub.get(0x9003) or exif.get(306) or "").strip("\x00 ")
        if fecha:
            info["fecha"] = fecha[:10].replace(":", "-")
    info.update(photo_xmp(path))
    return info


# ---- XMP de drones (DJI, MicaSense, Parrot...) ------------------------------------------------------------------
_XMP_BYTES = 512 * 1024          # el paquete XMP va al inicio del archivo (APP1 en JPEG, tag 700 en TIFF)
_XMP_NS = r"(?:drone-dji|Camera|DLS|MicaSense|Sentera|Parrot)"
_XMP_ATTR = re.compile(_XMP_NS + r":(\w+)\s*=\s*\"([^\"]*)\"")
_XMP_ELEM = re.compile(r"<" + _XMP_NS + r":(\w+)>([^<]*)</")
_RTK_FLAGS = {50: "fijo", 34: "flotante", 16: "simple", 0: "sin_posicion"}   # DJI RtkFlag
NADIR_PITCH = -80.0              # gimbal mas inclinado que esto = foto oblicua (criterio practico)


def _xmp_fields(path: Path) -> dict[str, str]:
    """Pares nombre -> valor de los espacios de nombres de drones en el paquete XMP (atributos o elementos)."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(_XMP_BYTES)
    except OSError:
        return {}
    start = head.find(b"<x:xmpmeta")
    if start < 0:
        return {}
    end = head.find(b"</x:xmpmeta>", start)
    text = head[start:end if end > 0 else len(head)].decode("utf-8", "ignore")
    fields = {k: v.strip() for k, v in _XMP_ATTR.findall(text)}
    fields.update({k: v.strip() for k, v in _XMP_ELEM.findall(text)})
    return fields


def _num(fields: dict[str, str], *names: str) -> float | None:
    for name in names:
        try:
            return float(fields[name])
        except (KeyError, ValueError):
            continue
    return None


def photo_xmp(path: Path) -> dict[str, Any]:
    """Metadatos de vuelo del XMP: altitud relativa al despegue, gimbal (nadir u oblicua), RTK y su precision,
    velocidad y, en camaras multiespectrales, banda, longitud de onda e irradiancia del sensor de sol."""
    f = _xmp_fields(path)
    if not f:
        return {}
    out: dict[str, Any] = {}
    rel = _num(f, "RelativeAltitude")
    if rel is not None:
        out["altitud_relativa_m"] = round(rel, 2)
    pitch = _num(f, "GimbalPitchDegree")
    if pitch is not None:
        out["gimbal"] = {"pitch": round(pitch, 1), "yaw": _num(f, "GimbalYawDegree"), "roll": _num(f, "GimbalRollDegree")}
        out["nadir"] = pitch <= NADIR_PITCH
    flag = _num(f, "RtkFlag")
    if flag is not None:
        out["rtk"] = {"estado": _RTK_FLAGS.get(int(flag), f"codigo {int(flag)}")}
        std = [_num(f, n) for n in ("RtkStdLon", "RtkStdLat", "RtkStdHgt")]
        if all(v is not None for v in std):
            out["rtk"]["std_m"] = [round(v, 3) for v in std]
    speed = [_num(f, n) for n in ("FlightXSpeed", "FlightYSpeed", "FlightZSpeed")]
    if all(v is not None for v in speed):
        out["velocidad_ms"] = round(math.sqrt(sum(v * v for v in speed)), 2)
    band = f.get("BandName")
    if band:
        out["banda"] = band
        wl = _num(f, "CentralWavelength")
        if wl is not None:
            out["longitud_onda_nm"] = round(wl, 1)
    if _num(f, "Irradiance", "HorizontalIrradiance", "SpectralIrradiance") is not None:
        out["sensor_sol"] = True
    return out


def _pointcloud(path: Path) -> dict[str, Any]:
    try:
        import laspy
    except ImportError:
        return {"subtipo": "nube_puntos", "geo_error": "laspy no instalado (atlasgeo install extras lidar)"}
    with laspy.open(path) as fh:
        h = fh.header
        crs = h.parse_crs()
        b = (float(h.mins[0]), float(h.mins[1]), float(h.maxs[0]), float(h.maxs[1]))
        return {"crs": _crs_label(crs), "bbox": [round(v, 3) for v in b], "bbox_wgs84": _to_wgs84(crs, b) if crs
                else None, "puntos": int(h.point_count), "subtipo": "nube_puntos"}


def describe(path: Path) -> dict[str, Any]:
    """Metadatos del archivo segun su tipo; {} si no es geografico. Nunca lanza."""
    ext = path.suffix.lower()
    try:
        if ext in PHOTO_EXTS:
            return photo_exif(path)
        if ext in RASTER_EXTS:
            info = _raster(path)
            if info.get("crs") is None and ext in (".tif", ".tiff"):   # banda de camara multiespectral (sin georref.)
                return photo_exif(path) or info
            return info
        if ext in POINTCLOUD_EXTS:
            return _pointcloud(path)
    except Exception as exc:  # noqa: BLE001 - un archivo roto no detiene el escaneo de la carpeta
        return {"geo_error": f"{type(exc).__name__}: {exc}"[:200]}
    return {}


DRONE_MAKERS = ("dji", "hasselblad", "parrot", "micasense", "sentera", "sensefly", "autel", "skydio", "yuneec",
                "sony ilx", "phase one", "wingtra")
MIN_GROUP_PHOTOS = 3


def photo_groups(photos: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
    """Resumen por carpeta de las fotos con GPS: cuantas, zona cubierta (bbox de las posiciones), camara, fechas y
    si parece un vuelo de dron (camara de un fabricante de drones). `photos` = [(ruta relativa, metadatos)]."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for rel, meta in photos:
        groups.setdefault(str(Path(rel).parent), []).append(meta)
    out = []
    for folder, metas in sorted(groups.items()):
        if len(metas) < MIN_GROUP_PHOTOS:
            continue
        lons = [m["gps"][0] for m in metas]
        lats = [m["gps"][1] for m in metas]
        alts = [m["gps"][2] for m in metas if len(m["gps"]) > 2]
        camaras = sorted({m.get("camara", "") for m in metas} - {""})
        fechas = sorted({m.get("fecha", "") for m in metas} - {""})
        item: dict[str, Any] = {"path": folder, "fotos": len(metas), "size": sum(m.get("size", 0) for m in metas),
                                "bbox_wgs84": [min(lons), min(lats), max(lons), max(lats)],
                                "camaras": camaras, "dron": any(c.lower().startswith(DRONE_MAKERS) for c in camaras),
                                "subtipo": "grupo_fotos"}
        if fechas:
            item["fechas"] = [fechas[0], fechas[-1]] if len(fechas) > 1 else fechas
        if alts:
            item["altitud_m"] = [min(alts), max(alts)]
        item.update(_flight_summary(metas))
        out.append(item)
    return out


def _flight_summary(metas: list[dict[str, Any]]) -> dict[str, Any]:
    """Lo que el LLM necesita decidir antes de procesar: altura sobre el despegue, si hay oblicuas, si el vuelo
    es RTK (posiciones de cm: quiza sin GCP) y si es multiespectral con sensor de sol."""
    out: dict[str, Any] = {}
    rel = [m["altitud_relativa_m"] for m in metas if "altitud_relativa_m" in m]
    if rel:
        out["altitud_relativa_m"] = [min(rel), max(rel)]
    con_gimbal = [m for m in metas if "nadir" in m]
    if con_gimbal:
        out["oblicuas"] = sum(1 for m in con_gimbal if not m["nadir"])
    rtk = [m["rtk"]["estado"] for m in metas if "rtk" in m]
    if rtk:
        out["rtk"] = {estado: rtk.count(estado) for estado in sorted(set(rtk))}
    bandas = sorted({m["banda"] for m in metas if "banda" in m})
    if bandas:
        out["bandas"] = bandas
        out["multiespectral"] = len(bandas) > 1
    if any(m.get("sensor_sol") for m in metas):
        out["sensor_sol"] = True
    return out


def bbox_intersects(a: list[float] | None, b: list[float] | None) -> bool:
    """Interseccion de rectangulos [minx, miny, maxx, maxy] (ambos en WGS84)."""
    return bool(a and b) and a[0] <= b[2] and a[2] >= b[0] and a[1] <= b[3] and a[3] >= b[1]
