# ==============================================================================
# SCRIPT_ID: recipe_data
# DESCRIPTION: Datos de entrada y CRS de los pasos de una receta de AtlasGeo:
#   - materialize: una entrada de tipo capa que es un SUBCONJUNTO de una base espacial (SpatiaLite/GeoPackage
#     registrada o conexion PostGIS, con filtro WHERE) se extrae a un GeoPackage del workspace (reproyectado al
#     UTM del workspace si lo tiene). La base global no se toca (solo lectura).
#   - harmonize: CRS del paso (del archivo de entrada, del resultado anterior, del workspace o manual). Si la tool
#     tiene su propio parametro de CRS se le pasa; si no, las entradas en otro CRS se reproyectan antes de llamarla
#     (Regla 2.1) a `<workspace>/outputs/_crs/`.
# INPUTS: {"spec": "dict capa en una base", "args": "dict argumentos resueltos del paso", "crs": "dict {mode, epsg}"}
# OUTPUTS: {"path": "str GeoPackage/GeoTIFF derivado", "info": "dict CRS destino y archivos reproyectados"}
# DEPENDENCIES: [pyogrio, geopandas, rasterio, pyproj]
# EPSG_TARGET: dinamico (CRS del paso o UTM del workspace)
# ==============================================================================

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from atlasgeo_ai.tools.layer_extract import safe_name

RASTER_EXT = {".tif", ".tiff", ".img", ".vrt", ".jp2", ".asc", ".dem", ".nc"}
VECTOR_EXT = {".gpkg", ".shp", ".geojson", ".json", ".kml", ".gml", ".fgb", ".sqlite", ".gdb"}
INPUTS_DIR = ("outputs", "inputs")      # subconjuntos extraidos de una base
CRS_DIR = ("outputs", "_crs")           # entradas reproyectadas al CRS del paso
# Argumentos de salida: nunca se reproyectan aunque el archivo ya exista.
_OUTPUT_KEY = re.compile(r"^(out|output|dest|destination|target|save|export)", re.IGNORECASE)
# Tools con su propio parametro de CRS de salida: AtlasGeo se lo pasa en vez de reproyectar sus entradas.
CRS_ARGS: dict[str, tuple[str, str]] = {"gee_export": ("crs", "EPSG:{epsg}"), "gee_run_code": ("export_crs", "EPSG:{epsg}")}


class DataError(RuntimeError):
    """No se pudo preparar una entrada o el CRS de un paso (el mensaje va al usuario)."""


def _rasterio() -> Any:
    """rasterio con SUS datos de PROJ/GDAL: un PROJ_LIB global de PostgreSQL/QGIS lo hace fallar con 'The EPSG code is
    unknown'. Las variables se fijan antes de importarlo y, si el proceso ya lo tenia cargado, tambien su ruta."""
    from atlasgeo_ai.builtin_mcps.geo_env import use_bundled_geo_data

    changed = use_bundled_geo_data()
    import rasterio
    import rasterio.env

    if changed.get("PROJ_DATA"):
        rasterio.env.set_proj_data_search_path(changed["PROJ_DATA"])
    return rasterio


def epsg_of(path: str | Path) -> int | None:
    """EPSG de un raster o vector (None si no tiene CRS o no se reconoce)."""
    from pyproj import CRS

    p = Path(path)
    ext = p.suffix.lower()
    try:
        if ext in RASTER_EXT:
            rasterio = _rasterio()

            with rasterio.open(p) as ds:
                crs = ds.crs
                return CRS.from_wkt(crs.to_wkt()).to_epsg() if crs else None
        import pyogrio

        wkt = pyogrio.read_info(p).get("crs")
        return CRS.from_user_input(wkt).to_epsg() if wkt else None
    except Exception:  # noqa: BLE001 - archivo sin CRS legible: el paso sigue sin reproyectarlo
        return None


def is_geo_file(value: Any) -> bool:
    if not isinstance(value, str) or len(value) > 1000 or "|" in value:
        return False
    p = Path(value)
    return p.suffix.lower() in RASTER_EXT | VECTOR_EXT and p.exists()


def input_files(args: Any, prefix: str = "") -> list[tuple[str, str]]:
    """(ruta del argumento, archivo) de las entradas geoespaciales que ya existen, sin los argumentos de salida."""
    found: list[tuple[str, str]] = []
    if isinstance(args, dict):
        for key, value in args.items():
            if _OUTPUT_KEY.match(str(key)):
                continue
            found += input_files(value, f"{prefix}{key}.")
    elif isinstance(args, list):
        for i, value in enumerate(args):
            found += input_files(value, f"{prefix}{i}.")
    elif is_geo_file(args):
        found.append((prefix.rstrip("."), args))
    return found


def _set_path(args: Any, dotted: str, value: Any) -> Any:
    parts = dotted.split(".")
    node = args
    for part in parts[:-1]:
        node = node[int(part)] if isinstance(node, list) else node[part]
    last = parts[-1]
    if isinstance(node, list):
        node[int(last)] = value
    else:
        node[last] = value
    return args


def reproject(path: str, epsg: int, out_dir: Path) -> str:
    """Copia de `path` en EPSG:`epsg` dentro de `out_dir` (se reutiliza si ya existe y es mas nueva)."""
    src = Path(path)
    out_dir.mkdir(parents=True, exist_ok=True)
    raster = src.suffix.lower() in RASTER_EXT
    dst = out_dir / f"{safe_name(src.stem)}_{epsg}{'.tif' if raster else '.gpkg'}"
    if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
        return str(dst)
    if raster:
        rasterio = _rasterio()
        from rasterio.warp import Resampling, calculate_default_transform, reproject as warp

        with rasterio.open(src) as ds:
            transform, width, height = calculate_default_transform(ds.crs, f"EPSG:{epsg}", ds.width, ds.height,
                                                                   *ds.bounds)
            meta = ds.meta.copy()
            meta.update(crs=f"EPSG:{epsg}", transform=transform, width=width, height=height, driver="GTiff")
            with rasterio.open(dst, "w", **meta) as out:
                for band in range(1, ds.count + 1):
                    warp(source=rasterio.band(ds, band), destination=rasterio.band(out, band),
                         src_transform=ds.transform, src_crs=ds.crs, dst_transform=transform,
                         dst_crs=f"EPSG:{epsg}", resampling=Resampling.nearest, src_nodata=ds.nodata,
                         dst_nodata=ds.nodata)
    else:
        import geopandas as gpd

        gdf = gpd.read_file(src)
        if gdf.crs is None:
            raise DataError(f"'{src.name}' no tiene CRS: definelo antes de usarlo en la receta.")
        gdf.to_crs(epsg=epsg).to_file(dst, driver="GPKG")
    return str(dst)


def target_epsg(crs: dict[str, Any], files: list[tuple[str, str]], previous: list[str],
                workspace: dict[str, Any]) -> tuple[int | None, str]:
    """(EPSG destino del paso, de donde salio)."""
    mode = crs.get("mode")
    if mode == "manual":
        return int(crs["epsg"]), "manual"
    if mode == "workspace":
        epsg = workspace.get("epsg")
        if epsg:
            return int(epsg), "workspace"
        if crs.get("implicit"):                    # por defecto y sin UTM en el workspace: el paso sigue igual
            return None, "workspace sin zona UTM"
        raise DataError(f"El workspace '{workspace.get('name')}' no tiene zona UTM: asignala o elige otro CRS.")
    if mode == "previous":
        for path in previous:
            epsg = epsg_of(path)
            if epsg:
                return epsg, f"resultado anterior ({Path(path).name})"
    for _, path in files:
        epsg = epsg_of(path)
        if epsg:
            return epsg, f"archivo de entrada ({Path(path).name})"
    return None, "sin archivos de entrada con CRS"


def harmonize(tool: str, args: dict[str, Any], crs: dict[str, Any], previous: list[str],
              workspace: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Aplica el CRS del paso: lo pasa al parametro de CRS de la tool o reproyecta las entradas que difieren.
    `crs["implicit"]` = el paso no definio CRS y se usa el del workspace: un CRS que la receta ya le puso a la tool
    se respeta."""
    files = input_files(args)
    epsg, origin = target_epsg(crs, files, previous, workspace)
    info: dict[str, Any] = {"epsg": epsg, "origin": origin + (" (por defecto)" if crs.get("implicit") else ""),
                            "reprojected": []}
    if epsg is None:
        return args, info
    if tool in CRS_ARGS:
        key, fmt = CRS_ARGS[tool]
        if crs.get("implicit") and str(args.get(key) or "").strip():
            info.update(epsg=None, origin=f"la receta fija {key}={args[key]}")
            return args, info
        args = {**args, key: fmt.format(epsg=epsg)}
        return args, info
    out_dir = Path(workspace["path"]).joinpath(*CRS_DIR)
    for dotted, path in files:
        current = epsg_of(path)
        if current is None or current == epsg:
            continue
        new = reproject(path, epsg, out_dir)
        args = _set_path(args, dotted, new)
        info["reprojected"].append({"argument": dotted, "from": current, "source": path, "path": new})
    return args, info


# ----------------------------------------------------------------- un poligono como rectangulo (bbox)
BBOX_KEY = "bbox"
BBOX_CRS_KEY = "bbox_crs"
WGS84 = "EPSG:4326"
# Capa dentro de un contenedor: `<base>.gdb/<capa>` o `<base>.gpkg/<capa>`.
_LAYER_IN_CONTAINER = re.compile(r"^(?P<db>.+?\.(?:gdb|gpkg))[\\/](?P<layer>[^\\/]+)$", re.IGNORECASE)


def _read_polygon(path: str) -> Any:
    import geopandas as gpd

    match = _LAYER_IN_CONTAINER.match(path)
    if match:
        return gpd.read_file(match.group("db"), layer=match.group("layer"))
    if path.lower().endswith(".kmz"):                         # un KMZ es un zip con el .kml adentro
        import zipfile

        with zipfile.ZipFile(path) as zf:
            inner = next((n for n in zf.namelist() if n.lower().endswith(".kml")), None)
        if inner is None:
            raise DataError(f"El KMZ {Path(path).name} no tiene ningun .kml adentro.")
        return gpd.read_file(f"/vsizip/{Path(path).as_posix()}/{inner}")
    return gpd.read_file(path)


# Tools cuyo bbox va en el CRS de una de sus entradas (no en WGS84): clip_points recorta en el CRS de la nube.
BBOX_IN_INPUT_CRS = {"clip_points": "input_path"}
LAS_EXT = (".las", ".laz")


def _las_epsg(path: str) -> int | None:
    """EPSG de una nube LAS/LAZ (None si no lo declara)."""
    import laspy

    try:
        with laspy.open(path) as fh:
            crs = fh.header.parse_crs()
        return crs.to_epsg() if crs else None
    except Exception:  # noqa: BLE001 - cabecera ilegible: se explica en el error de quien la use
        return None


def polygon_bbox(path: str, epsg: int | None = 4326) -> list[float]:
    """[minx, miny, maxx, maxy] del poligono de un archivo (shp, kml, kmz, gpkg, gdb, geojson...) en `epsg` (por
    defecto WGS84: lon/lat). El usuario carga su area; el rectangulo que piden las herramientas se calcula aqui."""
    try:
        gdf = _read_polygon(path)
    except DataError:
        raise
    except Exception as exc:  # noqa: BLE001 - archivo ilegible: el mensaje va al usuario
        raise DataError(f"No se pudo leer el poligono {Path(path).name}: {exc}") from exc
    if gdf.empty:
        raise DataError(f"{Path(path).name} no tiene ninguna geometria.")
    if gdf.crs is not None and epsg and gdf.crs.to_epsg() != epsg:
        gdf = gdf.to_crs(epsg=epsg)
    return [round(float(v), 6) for v in gdf.total_bounds]


def polygon_bboxes(args: dict[str, Any], tool: str = "") -> dict[str, Any]:
    """Si `bbox` llego como la ruta de un poligono (archivo, resultado de otra caja o entrada), lo cambia por su
    rectangulo en WGS84 (y `bbox_crs`, si la tool lo tiene, a WGS84), o en el CRS de la entrada que la tool usa
    (clip_points: el de la nube). Una lista de 4 numeros se deja como esta."""
    value = args.get(BBOX_KEY)
    if not isinstance(value, str) or not value.strip():
        return args
    source = args.get(BBOX_IN_INPUT_CRS.get(tool, ""))
    if isinstance(source, str) and source.strip():
        epsg = _las_epsg(source) if source.lower().endswith(LAS_EXT) else epsg_of(source)
        if not epsg:
            raise DataError(f"{Path(source).name} no declara su CRS: escribe el rectangulo en sus coordenadas.")
        return {**args, BBOX_KEY: polygon_bbox(value.strip(), epsg)}
    out = {**args, BBOX_KEY: polygon_bbox(value.strip())}
    if BBOX_CRS_KEY in args:
        out[BBOX_CRS_KEY] = WGS84
    return out


def result_files(result: Any) -> list[str]:
    """Archivos geoespaciales que devolvio un paso (para el modo 'resultado anterior')."""
    found: list[str] = []
    if isinstance(result, dict):
        for value in result.values():
            found += result_files(value)
    elif isinstance(result, list):
        for value in result:
            found += result_files(value)
    elif is_geo_file(result):
        found.append(result)
    return found


# ----------------------------------------------------------------- entradas desde una base espacial
async def materialize(name: str, spec: dict[str, Any], workspace: dict[str, Any]) -> dict[str, Any]:
    """Entrada `name` (subconjunto de una base) -> GeoPackage en `<workspace>/outputs/inputs/<name>.gpkg`."""
    from atlasgeo_ai.tools import layer_extract
    from atlasgeo_ai.tools.recipes import LAYER_SOURCES

    source = str(spec.get("source") or "")
    dst = Path(workspace["path"]).joinpath(*INPUTS_DIR) / f"{safe_name(name)}.gpkg"
    try:
        return await layer_extract.extract(source, str(spec.get(LAYER_SOURCES.get(source, "")) or ""),
                                           str(spec.get("table") or ""), workspace,
                                           schema=str(spec.get("schema") or "public"),
                                           where=str(spec.get("where") or ""), output=dst,
                                           replace=True)   # entrada del workflow: se regenera en cada corrida
    except layer_extract.ExtractError as exc:
        raise DataError(f"entrada '{name}': {exc}") from exc
