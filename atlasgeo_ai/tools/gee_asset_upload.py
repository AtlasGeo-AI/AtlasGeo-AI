# ==============================================================================
# SCRIPT_ID: tools_gee_asset_upload
# DESCRIPTION: Sube vectores (GeoJSON tal cual; SHP/GPKG/KML/CSV leidos con geopandas y pasados a GeoJSON en
#   WGS84) y rasters (GeoTIFF via un bucket de Cloud Storage del usuario) como assets de su proyecto de Earth
#   Engine, y borra assets sueltos (nunca carpetas). Nunca sobrescribe. Lo usan el MCP de GEE
#   (`gee_upload_asset`, `gee_delete_asset`) y la WebUI.
# INPUTS: {"path": "str ruta del archivo", "name": "str nombre o ID del asset", "bucket": "str (solo GeoTIFF)"}
# OUTPUTS: {"task_id": "str", "asset_id": "str", "kind": "vector|raster"}
# DEPENDENCIES: [earthengine-api, geopandas, google-cloud-storage]
# EPSG_TARGET: EPSG:4326
# ==============================================================================

from __future__ import annotations

import contextlib
import json
import logging
import re
import uuid
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

VECTOR_EXT = {".geojson", ".json", ".shp", ".gpkg", ".kml", ".csv"}
RASTER_EXT = {".tif", ".tiff"}
STAGING_PREFIX = "atlasgeo_uploads/"     # copia intermedia de un GeoTIFF en el bucket del usuario
MAX_INLINE_BYTES = 8 * 1024 * 1024        # limite practico de la peticion de Earth Engine con las geometrias en linea
_ID_RE = re.compile(r"^[A-Za-z0-9_\-./]{1,300}$")


def asset_id_for(project: str, name: str) -> str:
    """ID completo del asset destino: `name` puede ser un ID `projects/.../assets/x` o solo `nombre` / `carpeta/nombre`."""
    name = (name or "").strip().strip("/")
    if not name or not _ID_RE.match(name) or ".." in name:
        raise ValueError("el nombre del asset solo admite letras, digitos, '_', '-', '.' y '/'")
    if name.startswith(("projects/", "users/")):
        return name
    if not project:
        raise ValueError("no hay proyecto de Earth Engine: elige uno en la vista Earth Engine de la WebUI")
    return f"projects/{project}/assets/{name}"


def _own_asset(project: str, asset_id: str) -> None:
    if not asset_id.startswith(f"projects/{project}/assets/"):
        raise ValueError(f"solo se opera sobre assets de tu proyecto ({project})")


def _exists(ee: Any, asset_id: str) -> bool:
    try:
        ee.data.getAsset(asset_id)
        return True
    except Exception as exc:
        low = str(exc).lower()
        if "not found" in low or "does not exist" in low:
            return False
        raise


def _clean(v: Any) -> Any:
    if isinstance(v, float) and v != v:                  # NaN no es JSON valido
        return None
    return v if v is None or isinstance(v, (str, bool, int, float)) else str(v)


def vector_features(path: Path) -> list[dict[str, Any]]:
    """Features GeoJSON (WGS84). El GeoJSON se usa tal cual; el resto se lee con geopandas y se reproyecta a 4326
    (un archivo sin CRS declarado se rechaza: no se adivina)."""
    ext = path.suffix.lower()
    if ext in (".geojson", ".json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("type") == "FeatureCollection":
            feats = data.get("features") or []
        elif data.get("type") == "Feature":
            feats = [data]
        else:
            feats = [{"type": "Feature", "properties": {}, "geometry": data}]
        out = [{"type": "Feature", "properties": {k: _clean(v) for k, v in (f.get("properties") or {}).items()},
                "geometry": f.get("geometry")} for f in feats if f.get("geometry")]
    else:
        import geopandas as gpd

        if ext == ".csv":
            import pandas as pd

            df = pd.read_csv(path)
            low = {c.lower(): c for c in df.columns}
            lon = next((low[k] for k in ("lon", "lng", "long", "longitude", "x") if k in low), None)
            lat = next((low[k] for k in ("lat", "latitude", "y") if k in low), None)
            if not lon or not lat:
                raise ValueError("el CSV necesita columnas de coordenadas (lon/lat, longitude/latitude o x/y) en WGS84")
            gdf = gpd.GeoDataFrame(df, geometry=gpd.points_from_xy(df[lon], df[lat]), crs=4326)
        else:
            gdf = gpd.read_file(path)
            if gdf.crs is None:
                raise ValueError("el archivo no declara sistema de referencia (CRS); asignale uno antes de subirlo")
            gdf = gdf.to_crs(4326)
        gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty]
        out = json.loads(gdf.to_json())["features"]
        for f in out:
            f["properties"] = {k: _clean(v) for k, v in (f.get("properties") or {}).items()}
    if not out:
        raise ValueError("el archivo no tiene geometrias")
    return out


def _upload_vector(ee: Any, path: Path, asset_id: str) -> dict[str, Any]:
    feats = vector_features(path)
    size = len(json.dumps(feats))
    if size > MAX_INLINE_BYTES:
        raise ValueError(f"el vector pesa ~{size // 1048576} MB como GeoJSON (limite {MAX_INLINE_BYTES // 1048576} MB): "
                         "simplificalo o dividelo antes de subirlo")
    fc = ee.FeatureCollection([ee.Feature(ee.Geometry(f["geometry"], None, False), f["properties"]) for f in feats])
    desc = re.sub(r"[^A-Za-z0-9_.:-]", "_", path.stem)[:90] or "atlasgeo_upload"
    task = ee.batch.Export.table.toAsset(collection=fc, description=desc, assetId=asset_id)
    task.start()
    return {"task_id": task.id, "kind": "vector", "features": len(feats)}


def _upload_raster(ee: Any, project: str, path: Path, asset_id: str, bucket: str) -> dict[str, Any]:
    bucket = (bucket or "").strip().removeprefix("gs://").strip("/")
    if not bucket:
        raise ValueError("subir un GeoTIFF exige un bucket de Google Cloud Storage de tu proyecto (parametro `bucket`)")
    from google.cloud import storage

    blob = f"{STAGING_PREFIX}{uuid.uuid4().hex[:8]}_{path.name}"
    client = storage.Client(project=project or None, credentials=ee.data.get_persistent_credentials())
    staged = client.bucket(bucket).blob(blob)
    staged.upload_from_filename(str(path))
    req = {"name": asset_id, "tilesets": [{"sources": [{"uris": [f"gs://{bucket}/{blob}"]}]}]}
    try:
        res = ee.data.startIngestion(ee.data.newTaskId(1)[0], req)
    except BaseException:      # sin ingestion, la copia en el bucket solo cuesta almacenamiento
        with contextlib.suppress(Exception):
            staged.delete()
        raise
    return {"task_id": res.get("id") or res.get("taskId") or "", "kind": "raster", "gcs": f"gs://{bucket}/{blob}"}


def delete_staged(ee: Any, project: str, uri: str) -> bool:
    """Borra la copia intermedia de un GeoTIFF en el bucket (gs://<bucket>/atlasgeo_uploads/...) cuando su ingestion
    ya termino: el asset vive en Earth Engine y el blob solo costaria almacenamiento. Solo toca blobs de AtlasGeo."""
    bucket, _, blob = uri.removeprefix("gs://").partition("/")
    if not bucket or not blob.startswith(STAGING_PREFIX):
        return False
    from google.cloud import storage

    client = storage.Client(project=project or None, credentials=ee.data.get_persistent_credentials())
    try:
        client.bucket(bucket).blob(blob).delete()
    except Exception as exc:  # NotFound = ya no estaba: igual cuenta como limpio
        if type(exc).__name__ != "NotFound":
            raise
    return True


def upload_asset(ee: Any, project: str, path: str, name: str = "", bucket: str = "") -> dict[str, Any]:
    """Sube un vector o GeoTIFF como asset de tu proyecto. Nunca sobrescribe. La ingestion corre en Google."""
    p = Path(path).expanduser()
    if not p.is_file():
        return {"error": f"no existe el archivo: {p}"}
    ext = p.suffix.lower()
    if ext not in VECTOR_EXT | RASTER_EXT:
        return {"error": f"formato no soportado ({ext}). Vectores: {sorted(VECTOR_EXT)}; rasters: {sorted(RASTER_EXT)}"}
    try:
        aid = asset_id_for(project, name or re.sub(r"[^A-Za-z0-9_\-]", "_", p.stem))
        _own_asset(project, aid)
        if _exists(ee, aid):
            return {"error": f"ya existe {aid}: elige otro nombre (no se sobrescribe)"}
        res = _upload_raster(ee, project, p, aid, bucket) if ext in RASTER_EXT else _upload_vector(ee, p, aid)
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}
    if res.get("task_id"):
        try:
            from atlasgeo_ai.tools import gee_exports

            extra = {"gcs": res["gcs"], "project": project} if res.get("gcs") else {}
            gee_exports.record(res["task_id"], aid.rsplit("/", 1)[-1], "", kind="asset", target=aid, **extra)
        except Exception:  # noqa: BLE001 - el registro nunca rompe la subida
            log.debug("el registro nunca rompe la subida", exc_info=True)
    return {"status": "ok", "asset_id": aid, **res,
            "note": "La ingestion corre en Google; el asset aparece en la lista cuando la tarea llega a COMPLETED."}


def delete_asset(ee: Any, project: str, asset_id: str) -> dict[str, Any]:
    """Borra UN asset de tu proyecto (imagen, tabla, coleccion). Las carpetas no se borran desde aqui."""
    try:
        asset_id = asset_id_for(project, asset_id)
        _own_asset(project, asset_id)
        if str(ee.data.getAsset(asset_id).get("type") or "").upper() == "FOLDER":
            return {"error": "las carpetas no se borran desde AtlasGeo: vacíala y bórrala en el Code Editor"}
        ee.data.deleteAsset(asset_id)
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}
    return {"status": "ok", "deleted": asset_id}
