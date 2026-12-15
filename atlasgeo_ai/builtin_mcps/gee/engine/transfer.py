"""Descarga y escritura de resultados: HTTP con reintentos, GeoTIFF, CRS, GPKG y Drive."""

from __future__ import annotations

import io
import logging
import os
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import settings
from atlasgeo_ai.builtin_mcps.gee.engine.settings import DOWNLOAD_ATTEMPTS, DOWNLOAD_DEADLINE_S, NODATA, RETRY_HTTP

log = logging.getLogger(__name__)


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
            ) as resp:  # URL temporal firmada por Earth Engine
                chunks: list[bytes] = []
                got = 0
                while True:
                    chunk = resp.read(1 << 20)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    got += len(chunk)
                    if got > settings.MAX_FETCH_BYTES:
                        raise RuntimeError(
                            f"la respuesta supera {settings.MAX_FETCH_BYTES // 1048576} MB: reduce la region o sube scale"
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
                    "HTTP %s al descargar; reintento en %.0f s", exc.code, wait
                )
                time.sleep(wait)
                continue
            raise RuntimeError(
                f"HTTP {exc.code} de Earth Engine: {body or exc.reason}"
            ) from exc
    raise RuntimeError("descarga sin respuesta")  # pragma: no cover


def _replace_unlocked(tmp: str, path: str) -> str:
    """os.replace(tmp, path). Si `path` esta abierto en otro programa (QGIS, ENVI...) Windows no deja
    sobrescribirlo (WinError 5): se guarda como `<nombre>_2.tif`, `_3`... y se devuelve la ruta usada. Esas copias
    quedan en el workspace (no se borran solas): quien llama avisa con `_saved`, que agrega la `note` al resultado."""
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
            log.warning("%s esta en uso por otro programa: guardado como %s", path, alt)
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
        log.warning("no se pudo finalizar %s: %s", path, exc)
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
            from atlasgeo_ai.core.config_store import AtlasConfig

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


# Imagenes enteras: conservan su tipo (un RGB de 8 bits pesa 4 veces menos que en float32 y cabe en la descarga
# directa). Sin signo -> nodata 0; con signo -> el NODATA de siempre si cabe en el tipo.
_INT_TYPES = (("toUint8", 0, 255), ("toUint16", 0, 65535), ("toInt16", -32768, 32767), ("toInt32", -2**31, 2**31 - 1))
UNSIGNED_NODATA = 0


def _integer_target(comp: Any) -> tuple[str, float] | None:
    """(conversion, nodata) para una imagen cuyas bandas son todas enteras; None si alguna es decimal o no se sabe."""
    try:
        types = comp.bandTypes().getInfo()
    except Exception:  # noqa: BLE001 - sin el tipo se descarga en float32, como antes
        return None
    if not isinstance(types, dict) or not types:
        return None
    if any(not isinstance(t, dict) or t.get("precision") != "int" for t in types.values()):
        return None
    low = min(float(t.get("min", 0)) for t in types.values())
    high = max(float(t.get("max", 0)) for t in types.values())
    for cast, tmin, tmax in _INT_TYPES:
        if low >= tmin and high <= tmax:
            nodata = UNSIGNED_NODATA if tmin == 0 else NODATA
            return cast, nodata
    return None


def _finish_image(comp: Any) -> tuple[Any, float]:
    """Imagen lista para descargar/exportar y su nodata. Una imagen entera (p. ej. un RGB de 8 bits de
    `visualize`) conserva su tipo; las decimales van en float32 (con float64 un RGB pesaba el doble). Los pixeles
    enmascarados -fuera del AOI y nubes- se rellenan con `sameFootprint=False`, porque con el valor por defecto el
    exterior de una imagen recortada seguia enmascarado y GEE lo escribia como 0 sin etiqueta."""
    target = _integer_target(comp)
    if target:
        cast, nodata = target
        return getattr(comp, cast)().unmask(nodata, False), nodata
    return comp.toFloat().unmask(NODATA, False), NODATA


def _download(url: str, out_path: str) -> dict[str, Any]:
    data = _fetch(url)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    if data[:2] == b"PK":  # varias bandas: viene un zip con un .tif por banda
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            if sum(i.file_size for i in zf.infolist()) > settings.MAX_UNZIPPED_BYTES:
                raise RuntimeError(
                    "el zip descomprimido supera el limite de seguridad "
                    f"({settings.MAX_UNZIPPED_BYTES / 1024 ** 3:g} GB)"
                )
            tifs = [n for n in zf.namelist() if n.lower().endswith((".tif", ".tiff"))]
            if len(tifs) == 1:
                used = _write_atomic(out_path, zf.read(tifs[0]))
                return _saved(used, out_path)
            folder = os.path.splitext(out_path)[0]
            os.makedirs(folder, exist_ok=True)
            for name in tifs:   # solo las bandas; ZipFile.extract neutraliza '..' y rutas absolutas
                zf.extract(name, folder)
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


def _geojson_to_gpkg_bytes(data: bytes, layer: str) -> bytes:
    """GEE no exporta GPKG: se baja GeoJSON y se convierte aqui (un solo GeoPackage final)."""
    import geopandas as gpd

    gdf = gpd.read_file(io.BytesIO(data))
    if gdf.crs is None:
        gdf = gdf.set_crs(4326)
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td) / "t.gpkg"
        gdf.to_file(tmp, driver="GPKG", layer=(layer or "capa")[:60])
        return tmp.read_bytes()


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
