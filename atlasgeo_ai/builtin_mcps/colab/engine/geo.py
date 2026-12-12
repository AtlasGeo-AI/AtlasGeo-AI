# ==============================================================================
# SCRIPT_ID: colab_geo
# DESCRIPTION: Lo espacial del cuaderno de Colab, que Colab no sabe hacer solo:
#   - enviar una capa a la maquina como variable (GeoDataFrame o raster abierto) desde una base registrada en AtlasGeo
#     (SpatiaLite/GeoPackage local, PostGIS o Supabase), la biblioteca global o un workspace, reproyectada al UTM del
#     workspace elegido; queda como una celda del cuaderno con su linaje (origen, filtro, CRS);
#   - listar y ver en un mapa rapido las capas del kernel y los archivos espaciales de la carpeta de trabajo;
#   - guardar en archivo una capa del kernel para bajarla al workspace y abrirla en un SIG;
#   - revisiones geoespaciales al ejecutar (CRS distintos al combinar, capas sin CRS, medidas en grados, geometrias
#     invalidas): un aviso en la salida de la celda, calculado en la maquina; se apagan en los ajustes.
# INPUTS: {"source": "spatial_db|postgis|file", "name": "base registrada", "table": "str", "path": "str archivo",
#          "where": "str filtro", "workspace": "str", "variable": "str"}
# OUTPUTS: {"dict": "registro de la celda, capas del kernel, vista previa (GeoJSON o PNG con limites WGS84)"}
# DEPENDENCIES: [tools.layer_extract, gateway.workspace; geopandas y rasterio dentro de la maquina]
# EPSG_TARGET: UTM del workspace elegido (si lo tiene)
# ==============================================================================
"""Capas, mapa rapido y revisiones geoespaciales del cuaderno de Colab."""

from __future__ import annotations

import asyncio
import json
import keyword
import posixpath
import re
import shutil
import string
import tempfile
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.colab.engine import machine, settings
from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError
from atlasgeo_ai.builtin_mcps.colab.engine.transfer import clean_remote
from atlasgeo_ai.paths import free_path

DB_SOURCES = ("spatial_db", "postgis")          # los de tools.layer_extract (postgis incluye Supabase)
FILE_SOURCE = "file"
LAYER_SOURCES = (*DB_SOURCES, FILE_SOURCE)
VECTOR_SUFFIXES = (".gpkg", ".geojson", ".json", ".shp", ".fgb", ".kml", ".gml")
RASTER_SUFFIXES = (".tif", ".tiff", ".vrt", ".img", ".jp2", ".asc")
TABLE_SUFFIXES = (".csv", ".xlsx", ".xls", ".parquet")     # llegan como DataFrame (o GeoDataFrame con columnas X/Y)
GEOPARQUET_KEY = b"geo"                 # metadato que distingue un GeoParquet de una tabla Parquet
CSV_SNIFF_BYTES = 64 * 1024
CSV_FALLBACK_ENCODING = "latin-1"       # si no es UTF-8 valido (CSV guardados desde Excel en Windows)
CSV_DELIMITERS = ",;\t|"
DATA_SUFFIXES = VECTOR_SUFFIXES + RASTER_SUFFIXES + TABLE_SUFFIXES
SHAPEFILE_PARTS = (".shp", ".shx", ".dbf", ".prj", ".cpg", ".sbn", ".sbx", ".qix", ".xml")
LAYERS_DIR = "capas"                    # en la carpeta de trabajo: lo que AtlasGeo envia a la maquina
EXPORT_DIR = "salidas"                  # en la carpeta de trabajo: capas del kernel guardadas para bajarlas
SPOOL_PREFIX = "atlasgeo-colab-layer-"
PREVIEW_FEATURES = 5000                 # entidades que se mandan al mapa como maximo
PREVIEW_COLUMNS = 12                    # atributos por entidad en el mapa
PREVIEW_RASTER_PX = 1024                # lado mayor de la imagen del raster en el mapa
PREVIEW_SIMPLIFY_DIV = 4000             # tolerancia de simplificacion = extension / este valor
PREVIEW_STRETCH = (2, 98)               # percentiles del realce de color del raster
MAX_LISTED_FILES = 300
CHECK_MAX_ROWS = 100_000                # mas filas: no se cuentan las geometrias invalidas (seria lento)
MACHINE_IDLE_S = 10 * 60
GEO_CHECKS_SETTING = "geo_checks"
FILE_SCOPES = ("workspace", "biblioteca")       # de donde se eligen archivos para enviar
MAX_SCOPE_FILES = 500

# Operaciones que combinan capas (CRS y validez importan) y medidas que en grados no tienen sentido.
COMBINE_OPS = ("overlay", "sjoin", "sjoin_nearest", "clip", "intersection", "union", "difference", "intersects",
               "within", "contains", "dissolve", "unary_union", "union_all")
METRIC_ATTRS = ("area", "length", "buffer", "distance")


def _identifier(text: str) -> str:
    """Nombre de variable Python valido a partir del nombre de una tabla o archivo."""
    name = re.sub(r"\W+", "_", str(text or "").strip().lower(), flags=re.ASCII).strip("_") or "capa"
    if name[0].isdigit() or keyword.iskeyword(name):
        name = f"capa_{name}"
    return name


# ------------------------------------------------------------------ codigo que corre en la maquina

_MACHINE_CODE = '''
def _atlas_geo(raw_params):
    import json, os, sys

    params = json.loads(raw_params)
    vector_ext, raster_ext = tuple(params["vector_ext"]), tuple(params["raster_ext"])
    workdir, ns = params["workdir"], get_ipython().user_ns
    gpd, rio = sys.modules.get("geopandas"), sys.modules.get("rasterio")

    def kind_of(value):
        if gpd is not None and isinstance(value, (gpd.GeoDataFrame, gpd.GeoSeries)):
            return "vector"
        if rio is not None and isinstance(value, rio.io.DatasetReader) and not value.closed:
            return "raster"
        return None

    def crs_text(crs):
        return crs.to_string() if crs is not None else None

    def variables():
        out = []
        for name, value in list(ns.items()):
            kind = None if name.startswith("_") else kind_of(value)
            if kind == "vector":
                out.append({"name": name, "kind": kind, "features": int(len(value)), "crs": crs_text(value.crs)})
            elif kind == "raster":
                out.append({"name": name, "kind": kind, "size": [value.width, value.height], "crs": crs_text(value.crs)})
        return out

    def files():
        out = []
        for root, dirs, names in os.walk(workdir):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for name in sorted(names):
                low = name.lower()
                kind = "vector" if low.endswith(vector_ext) else "raster" if low.endswith(raster_ext) else None
                if kind:
                    rel = os.path.relpath(os.path.join(root, name), workdir).replace(os.sep, "/")
                    out.append({"path": rel, "kind": kind})
        return out[:params["max_files"]]

    def target():
        if params.get("variable"):
            value = ns.get(params["variable"])
            kind = kind_of(value)
            if kind is None:
                raise ValueError(f"'{params['variable']}' no es una capa del kernel (GeoDataFrame o raster abierto "
                                 "con rasterio).")
            return kind, value, False
        path = os.path.join(workdir, params.get("path") or "")
        if not os.path.isfile(path):
            raise ValueError(f"No existe '{params.get('path')}' en la carpeta de trabajo.")
        if path.lower().endswith(raster_ext):
            import rasterio
            return "raster", rasterio.open(path), True
        import geopandas
        return "vector", geopandas.read_file(path), False

    def vector_view(gdf):
        import geopandas
        if isinstance(gdf, geopandas.GeoSeries):
            gdf = geopandas.GeoDataFrame(geometry=gdf)
        if gdf.crs is None:
            raise ValueError("La capa no tiene sistema de coordenadas: asignalo con set_crs() para verla en el mapa.")
        part = gdf.head(params["features"]).to_crs(4326)
        minx, miny, maxx, maxy = part.total_bounds if len(part) else (0, 0, 0, 0)
        tolerance = max(maxx - minx, maxy - miny) / params["simplify_div"]
        if tolerance > 0:
            part = part.set_geometry(part.geometry.simplify(tolerance, preserve_topology=True))
        columns = [c for c in part.columns if c != part.geometry.name][:params["columns"]]
        part = part[columns + [part.geometry.name]]
        return {"kind": "vector", "geojson": json.loads(part.to_json(default=str)), "features": int(len(gdf)),
                "shown": int(len(part)), "crs": crs_text(gdf.crs)}

    def raster_view(src):
        import base64, io
        import numpy as np
        from PIL import Image
        from rasterio.warp import transform_bounds
        if src.crs is None:
            raise ValueError("El raster no tiene sistema de coordenadas: no se puede ubicar en el mapa.")
        scale = max(1.0, max(src.width, src.height) / params["raster_px"])
        width, height = max(1, int(src.width / scale)), max(1, int(src.height / scale))
        bands = [1, 2, 3] if src.count >= 3 else [1]
        data = src.read(bands, out_shape=(len(bands), height, width), masked=True).astype("float64")
        image = np.zeros((height, width, 4), dtype="uint8")
        for i, band in enumerate(data):
            valid = band.compressed()
            low, high = np.percentile(valid, params["stretch"]) if valid.size else (0.0, 1.0)
            image[..., i] = (np.clip((band.filled(low) - low) / ((high - low) or 1.0), 0, 1) * 255).astype("uint8")
        if len(bands) == 1:
            image[..., 1] = image[..., 2] = image[..., 0]
        image[..., 3] = np.where(np.ma.getmaskarray(data).all(axis=0), 0, 255)
        buffer = io.BytesIO()
        Image.fromarray(image, "RGBA").save(buffer, "PNG")
        west, south, east, north = transform_bounds(src.crs, "EPSG:4326", *src.bounds)
        return {"kind": "raster", "png": base64.b64encode(buffer.getvalue()).decode("ascii"),
                "bounds": [[south, west], [north, east]], "size": [src.width, src.height],
                "crs": crs_text(src.crs), "bands": len(bands)}

    def export():
        kind, value, _ = target()
        if kind == "raster":
            source = os.path.abspath(value.name)
            if not source.startswith(os.path.abspath(workdir) + os.sep):
                raise ValueError("El raster no esta en la carpeta de trabajo: guardalo ahi para bajarlo.")
            return {"path": os.path.relpath(source, workdir).replace(os.sep, "/"), "kind": kind}
        import geopandas
        gdf = value if isinstance(value, geopandas.GeoDataFrame) else geopandas.GeoDataFrame(geometry=value)
        os.makedirs(os.path.join(workdir, params["export_dir"]), exist_ok=True)
        stem = os.path.join(params["export_dir"], params["variable"])
        rel, n = stem + ".gpkg", 1
        while os.path.exists(os.path.join(workdir, rel)):
            n += 1
            rel = f"{stem}_{n}.gpkg"
        gdf.to_file(os.path.join(workdir, rel), driver="GPKG")
        return {"path": rel.replace(os.sep, "/"), "kind": kind, "features": int(len(gdf))}

    mode = params["mode"]
    if mode == "list":
        return {"variables": variables(), "files": files()}
    if mode == "export":
        return export()
    kind, value, opened = target()
    try:
        return raster_view(value) if kind == "raster" else vector_view(value)
    finally:
        if opened:
            value.close()
'''


def _machine_params(mode: str, **extra: Any) -> dict[str, Any]:
    return {"mode": mode, "workdir": settings.WORKDIR, "vector_ext": VECTOR_SUFFIXES, "raster_ext": RASTER_SUFFIXES,
            "max_files": MAX_LISTED_FILES, "features": PREVIEW_FEATURES, "columns": PREVIEW_COLUMNS,
            "raster_px": PREVIEW_RASTER_PX, "simplify_div": PREVIEW_SIMPLIFY_DIV, "stretch": list(PREVIEW_STRETCH),
            "export_dir": EXPORT_DIR, **extra}


def _on_machine(runner: machine.KernelRunner, mode: str, what: str, **extra: Any) -> Any:
    return machine.call(runner, _MACHINE_CODE, "_atlas_geo", _machine_params(mode, **extra), what=what,
                        idle_timeout=MACHINE_IDLE_S)


def spatial_items(runner: machine.KernelRunner) -> dict[str, Any]:
    """Capas del kernel (GeoDataFrame, rasters abiertos) y archivos espaciales de la carpeta de trabajo."""
    return _on_machine(runner, "list", "la lista de capas")


def _target(variable: str, path: str) -> dict[str, str]:
    variable, path = str(variable or "").strip(), clean_remote(path) if str(path or "").strip() else ""
    if bool(variable) == bool(path):
        raise ColabError("Indica una capa del kernel (variable) o un archivo de la carpeta de trabajo (path).")
    return {"variable": variable, "path": path}


def preview(runner: machine.KernelRunner, *, variable: str = "", path: str = "") -> dict[str, Any]:
    """Vista rapida para el mapa: GeoJSON WGS84 (simplificado, hasta PREVIEW_FEATURES) o PNG con sus limites."""
    return _on_machine(runner, "preview", "la vista en el mapa", **_target(variable, path))


def export_variable(runner: machine.KernelRunner, variable: str) -> dict[str, Any]:
    """Guarda una capa del kernel en la carpeta de trabajo (GeoPackage; un raster ya es un archivo) para bajarla."""
    return _on_machine(runner, "export", "el guardado de la capa", **_target(variable, ""))


def fetch(colab: Any, root: Path, *, remote: str = "", variable: str = "") -> dict[str, Any]:
    """Baja al workspace (<workspace>/outputs/colab/) un archivo espacial de la maquina o una capa del kernel
    (guardada antes como GeoPackage). Un shapefile baja con sus archivos compañeros en una carpeta propia."""
    target = _target(variable, remote)
    rel = export_variable(colab, target["variable"])["path"] if target["variable"] else target["path"]
    contents = colab.contents()
    if not rel.lower().endswith(".shp"):
        return contents.download(rel, settings.download_dest(root, rel))
    parent, stem = posixpath.dirname(rel), posixpath.splitext(posixpath.basename(rel))[0]
    parts = [i["path"] for i in contents.list(parent) if i["type"] == "file"
             and posixpath.splitext(i["name"])[0] == stem and posixpath.splitext(i["name"])[1].lower() in SHAPEFILE_PARTS]
    folder = free_path(settings.download_dest(root, stem))
    for part in parts:
        contents.download(part, folder / posixpath.basename(part))
    return {"remote": rel, "path": str(folder / posixpath.basename(rel)), "files": len(parts)}


# ------------------------------------------------------------------ enviar una capa a la maquina

def _workspace(name: str) -> dict[str, Any]:
    from atlasgeo_ai.gateway.workspace import workspace_info

    if not str(name or "").strip():
        return {"name": None, "epsg": None}
    info = workspace_info(name)
    if info is None:
        raise ColabError(f"Workspace no registrado o inactivo: {name!r}.")
    return info


def _allowed_roots() -> list[Path]:
    """Carpetas de donde se pueden enviar archivos: los workspaces y la biblioteca global."""
    from atlasgeo_ai.gateway.pathguard import workspace_roots
    from atlasgeo_ai.tools import biblioteca

    return [Path(p).resolve() for p in workspace_roots().values()] + [
        Path(c["path"]).resolve() for c in biblioteca.carpetas().values()]


def layer_sources() -> dict[str, list[str]]:
    """Lo que se puede enviar a la maquina: bases registradas (locales y remotas), workspaces y biblioteca global."""
    from atlasgeo_ai.gateway import postgis, spatial
    from atlasgeo_ai.gateway.pathguard import workspace_roots
    from atlasgeo_ai.tools import biblioteca

    return {"spatial_db": sorted(spatial.registered_dbs()), "postgis": sorted(postgis.registered_conns()),
            "workspace": sorted(workspace_roots()), "biblioteca": sorted(biblioteca.carpetas())}


def layer_files(scope: str, name: str) -> list[dict[str, str]]:
    """Capas (vectoriales y raster) y tablas (CSV, Excel, Parquet) de un workspace o de una carpeta de la biblioteca
    global (ruta absoluta)."""
    from atlasgeo_ai.gateway import workspace
    from atlasgeo_ai.tools import biblioteca

    if scope not in FILE_SCOPES:
        raise ColabError(f"Elige {' o '.join(FILE_SCOPES)}.")
    try:
        data = workspace.get_catalog(name) if scope == "workspace" else biblioteca.catalog(name)
    except (KeyError, FileNotFoundError) as exc:
        raise ColabError(str(exc)) from exc
    root = Path(data.get("path") or (biblioteca.carpetas().get(name) or {}).get("path") or "")
    out = []
    for entries in (data.get("catalog") or {}).values():
        for entry in entries:
            rel = str(entry.get("path") or "")
            suffix = Path(rel).suffix.lower()
            if suffix in DATA_SUFFIXES and suffix not in SHAPEFILE_PARTS[1:]:
                out.append({"path": str(root / rel), "label": rel.replace("\\", "/"), "kind": _listed_kind(root / rel)})
    return sorted(out, key=lambda f: f["label"].lower())[:MAX_SCOPE_FILES]


def _layer_files(path: str, *, any_path: bool) -> list[Path]:
    src = Path(str(path or "")).expanduser()
    if not src.is_file():
        raise ColabError(f"No existe el archivo {path!r}.")
    src = src.resolve()
    if not any_path and not any(src.is_relative_to(root) for root in _allowed_roots()):
        raise ColabError("El archivo debe estar en un workspace o en la biblioteca global.")
    suffix = src.suffix.lower()
    if suffix not in DATA_SUFFIXES:
        raise ColabError(f"'{src.name}' no es una capa (vectorial o raster) ni una tabla (CSV, Excel, Parquet) conocida.")
    if suffix != ".shp":
        return [src]
    return [p for p in sorted(src.parent.glob(src.stem + ".*")) if p.suffix.lower() in SHAPEFILE_PARTS]


def _extract(source: str, name: str, table: str, schema: str, where: str, ws: dict[str, Any], folder: Path) -> Path:
    from atlasgeo_ai.builtin_mcps.geo_env import use_bundled_geo_data
    from atlasgeo_ai.tools import layer_extract

    use_bundled_geo_data()                  # reproyectar aqui no debe usar el PROJ de otro programa (PostGIS, QGIS)
    try:
        res = asyncio.run(layer_extract.extract(
            source, name, table, {"name": ws.get("name"), "epsg": ws.get("epsg"), "path": str(folder)},
            schema=schema or "public", where=where, output=folder / f"{layer_extract.safe_name(table)}.gpkg",
            replace=True))   # copia de envio temporal: siempre se regenera
    except layer_extract.ExtractError as exc:
        raise ColabError(str(exc)) from exc
    return Path(res["path"])


def _file_kind(path: Path) -> str:
    """vector, raster o table segun el archivo (un Parquet es vector solo si es GeoParquet)."""
    suffix = path.suffix.lower()
    if suffix == ".parquet":
        import pyarrow.parquet as pq

        meta = pq.read_schema(path).metadata or {}
        return "vector" if GEOPARQUET_KEY in meta else "table"
    if suffix in RASTER_SUFFIXES:
        return "raster"
    return "table" if suffix in TABLE_SUFFIXES else "vector"


def _listed_kind(path: Path) -> str:
    """Tipo para la lista de archivos; un Parquet ilegible se muestra como tabla (al enviarlo se informa el error)."""
    try:
        return _file_kind(path)
    except (OSError, ValueError):
        return "table"


def _csv_format(path: Path) -> tuple[str, str]:
    """(codificacion, separador) de un CSV, leidos aqui antes de subirlo: los de Excel en español suelen venir en
    latin-1 y separados por ';'."""
    import codecs
    import csv

    decoder, encoding = codecs.getincrementaldecoder("utf-8")(), "utf-8"
    with path.open("rb") as fh:
        head = fh.read(CSV_SNIFF_BYTES)
        try:
            decoder.decode(head)
            for chunk in iter(lambda: fh.read(CSV_SNIFF_BYTES), b""):
                decoder.decode(chunk)
            decoder.decode(b"", final=True)
        except UnicodeDecodeError:
            encoding = CSV_FALLBACK_ENCODING
    sample = head.decode(encoding, errors="ignore")
    try:
        sep = csv.Sniffer().sniff(sample, delimiters=CSV_DELIMITERS).delimiter
    except csv.Error:
        sep = ","
    return encoding, sep


def _table_read(path: Path, remote: str, sheet: str) -> str:
    """Expresion pandas que lee la tabla subida."""
    rel = f"{LAYERS_DIR}/{remote}"
    suffix = path.suffix.lower()
    if suffix == ".csv":
        encoding, sep = _csv_format(path)
        return f"pd.read_csv({rel!r}, sep={sep!r}, encoding={encoding!r})"
    if suffix == ".parquet":
        return f"pd.read_parquet({rel!r})"
    sheet_value: Any = int(sheet) if str(sheet).strip().isdigit() else (str(sheet).strip() or 0)
    return f"pd.read_excel({rel!r}, sheet_name={sheet_value!r})"


def _read_code(variable: str, main: Path, kind: str, *, epsg: int | None, reproject: bool, sheet: str = "",
               x: str = "", y: str = "", crs: str = "") -> str:
    rel = f"{LAYERS_DIR}/{main.name}"
    to_crs = f".to_crs(epsg={int(epsg)})" if reproject and epsg else ""
    if kind == "raster":
        return f"import rasterio\n{variable} = rasterio.open({rel!r})\n{variable}.profile"
    if kind == "vector":
        reader = "gpd.read_parquet" if main.suffix.lower() == ".parquet" else "gpd.read_file"
        return f"import geopandas as gpd\n{variable} = {reader}({rel!r}){to_crs}\n{variable}.head()"
    read = _table_read(main, main.name, sheet)
    if not (x and y):
        return f"import pandas as pd\n{variable} = {read}\n{variable}.head()"
    if not str(crs or "").strip():
        raise ColabError("Indica el sistema de coordenadas de las columnas X/Y (p. ej. EPSG:4326 o EPSG:32718).")
    to_crs = f".to_crs(epsg={int(epsg)})" if epsg else ""
    return ("import pandas as pd\nimport geopandas as gpd\n"
            f"_atlas_tabla = {read}\n"
            f"{variable} = gpd.GeoDataFrame(_atlas_tabla, geometry=gpd.points_from_xy(_atlas_tabla[{x!r}], "
            f"_atlas_tabla[{y!r}]), crs={str(crs).strip()!r}){to_crs}\n"
            f"del _atlas_tabla\n{variable}.head()")


# ------------------------------------------------------------------ tablas de las bases registradas

def db_tables(source: str, name: str, schema: str = "") -> list[dict[str, Any]]:
    """Tablas de una base registrada, con o sin geometria (las sin geometria llegan como DataFrame). En PostGIS y
    Supabase, de todos los esquemas del usuario (o solo de `schema`): [{schema, table, geometry}]."""
    if source == "postgis":
        from atlasgeo_ai.gateway import postgis

        try:
            return asyncio.run(postgis.list_user_tables(name, schema))
        except Exception as exc:  # noqa: BLE001 - conexion caida o mal registrada: el usuario ve el motivo
            raise ColabError(f"No se pudo leer '{name}': {exc}") from exc
    if source == "spatial_db":
        import pyogrio

        from atlasgeo_ai.gateway import spatial
        from atlasgeo_ai.tools.layer_extract import quiet_measured

        try:
            with quiet_measured():
                listed = pyogrio.list_layers(spatial.resolve_db_path(name))
        except Exception as exc:  # noqa: BLE001 - base movida o ilegible
            raise ColabError(f"No se pudo leer '{name}': {exc}") from exc
        return [{"schema": "", "table": str(row[0]), "geometry": str(row[1]) if row[1] else None} for row in listed]
    raise ColabError(f"Origen desconocido {source!r}: usa {' o '.join(DB_SOURCES)}.")


def _attribute_rows(source: str, name: str, table: str, schema: str, where: str) -> Any:
    """Filas de una tabla sin geometria (solo lectura; `where` filtra en la base)."""
    import pandas as pd

    if source == "spatial_db":
        import pyogrio

        from atlasgeo_ai.gateway import spatial

        return pyogrio.read_dataframe(spatial.resolve_db_path(name), layer=table, where=where or None,
                                      read_geometry=False)
    from atlasgeo_ai.executor.sql_guard import validate_read
    from atlasgeo_ai.gateway import postgis
    from atlasgeo_ai.gateway.spatial import quote_ident

    sql = f"SELECT to_jsonb(t) AS row FROM {quote_ident(schema)}.{quote_ident(table)} AS t"
    rows = asyncio.run(postgis.execute(name, validate_read(sql + (f" WHERE ({where})" if where else ""), "postgres"),
                                       fetch_mode="all"))
    return pd.DataFrame([json.loads(r["row"]) if isinstance(r["row"], str) else dict(r["row"]) for r in rows])


def _extract_table(source: str, name: str, table: str, schema: str, where: str, folder: Path) -> Path:
    from atlasgeo_ai.tools.layer_extract import safe_name

    try:
        frame = _attribute_rows(source, name, table, schema, str(where or "").strip())
    except Exception as exc:  # noqa: BLE001 - tabla o filtro invalido: el usuario ve el motivo
        raise ColabError(f"No se pudo leer la tabla '{table}' de '{name}': {exc}") from exc
    dest = folder / f"{safe_name(table)}.csv"
    frame.to_csv(dest, index=False, encoding="utf-8")
    return dest


def send_layer(colab: Any, source: str, *, name: str = "", table: str = "", path: str = "", where: str = "",
               schema: str = "public", workspace: str = "", variable: str = "", sheet: str = "", x: str = "",
               y: str = "", crs: str = "", caller: str = "user", any_path: bool = False) -> dict[str, Any]:
    """Envia una capa o una tabla a la maquina y la abre en una variable con una celda visible del cuaderno.

    De una base registrada se extrae solo el subconjunto (`where`): una capa ya reproyectada al UTM del workspace,
    una tabla sin geometria como DataFrame. Un archivo (workspace o biblioteca) se sube tal cual: capas y tablas con
    columnas de coordenadas (`x`, `y` en `crs`) se reproyectan en la maquina. La celda lleva su linaje."""
    if source not in LAYER_SOURCES:
        raise ColabError(f"Origen desconocido {source!r}: usa {', '.join(LAYER_SOURCES)}.")
    ws = _workspace(workspace)
    folder = Path(tempfile.mkdtemp(prefix=SPOOL_PREFIX))
    try:
        if source in DB_SOURCES:
            if not str(name or "").strip() or not str(table or "").strip():
                raise ColabError("Indica la base de datos y la tabla.")
            listed = {t["table"]: t["geometry"] for t in db_tables(source, name, schema if source == "postgis" else "")}
            if table not in listed:
                where_in = f" en el esquema '{schema}'" if source == "postgis" else ""
                raise ColabError(f"La base '{name}' no tiene la tabla '{table}'{where_in}.")
            files = [_extract(source, name, table, schema, where, ws, folder) if listed[table]
                     else _extract_table(source, name, table, schema, where, folder)]
            origin, reproject = f"{name}.{table}", False
        else:
            files = _layer_files(path, any_path=any_path)
            origin, reproject = str(files[0]), True
        main = next((f for f in files if f.suffix.lower() in DATA_SUFFIXES), files[0])
        kind = _file_kind(main)
        var = _identifier(variable or table or main.stem)
        code = _read_code(var, main, kind, epsg=ws.get("epsg"), reproject=reproject, sheet=sheet, x=x, y=y, crs=crs)
        contents = colab.contents()
        for item in files:
            contents.upload(item, f"{LAYERS_DIR}/{item.name}")
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    if kind == "table" and x and y:
        kind = "vector"
    lineage = {"layer": {"source": source, "origin": origin, "where": str(where or "") or None,
                         "workspace": ws.get("name"), "epsg": ws.get("epsg") if kind != "table" else None,
                         "variable": var, "kind": kind}}
    return colab.run(code, source=caller, lineage=lineage)


# ------------------------------------------------------------------ revisiones geoespaciales al ejecutar

_CHECKS_SETUP = string.Template('''
def _atlas_geo_checks(result):
    import re, sys
    gpd = sys.modules.get("geopandas")
    cell = getattr(getattr(result, "info", None), "raw_cell", "") or ""
    if not globals().get("_atlas_geo_checks_on") or gpd is None or not cell or result.error_in_exec is not None:
        return
    combine = re.search(r"\\b(?:$combine)\\b", cell) is not None
    used = {n: v for n, v in list(get_ipython().user_ns.items())
            if not n.startswith("_") and isinstance(v, (gpd.GeoDataFrame, gpd.GeoSeries))
            and re.search(r"\\b%s\\b" % re.escape(n), cell)}
    notes = []
    no_crs = sorted(n for n, v in used.items() if v.crs is None)
    if no_crs:
        notes.append("sin sistema de coordenadas: " + ", ".join(no_crs) + " (asignalo con set_crs).")
    by_crs = {}
    for n, v in used.items():
        if v.crs is not None:
            by_crs.setdefault(v.crs.to_string(), []).append(n)
    if combine and len(by_crs) > 1:
        notes.append("capas con distinto sistema de coordenadas en la misma operacion (" + "; ".join(
            f"{k}: {', '.join(sorted(v))}" for k, v in sorted(by_crs.items())) + "): reproyecta con to_crs() antes.")
    for n, v in sorted(used.items()):
        if v.crs is not None and v.crs.is_geographic and re.search(
                r"\\b%s\\b(?:(?!to_crs)[^\\n])*\\.(?:$metric)\\b" % re.escape(n), cell):
            notes.append(f"{n} esta en grados ({v.crs.to_string()}): area, longitud, distancia y buffer salen en "
                         "grados. Reproyecta a UTM (to_crs o estimate_utm_crs).")
        if combine and len(v) <= $max_rows:
            bad = int((~v.is_valid).sum())
            if bad:
                notes.append(f"{n} tiene {bad} geometria(s) invalida(s): corrigelas con make_valid() antes de combinar.")
    for note in notes:
        print("⚠ AtlasGeo: " + note)

_atlas_ip = get_ipython()
for _atlas_cb in list(_atlas_ip.events.callbacks["post_run_cell"]):
    if getattr(_atlas_cb, "__name__", "") == "_atlas_geo_checks":
        _atlas_ip.events.unregister("post_run_cell", _atlas_cb)
_atlas_ip.events.register("post_run_cell", _atlas_geo_checks)
del _atlas_ip
globals().pop("_atlas_cb", None)
''')


def checks_setup_code() -> str:
    """Instala en el kernel el aviso geoespacial que corre al terminar cada celda (encendido o no con
    `checks_switch_code`)."""
    return _CHECKS_SETUP.substitute(combine="|".join(COMBINE_OPS), metric="|".join(METRIC_ATTRS),
                                    max_rows=CHECK_MAX_ROWS)


def checks_switch_code(enabled: bool) -> str:
    return f"_atlas_geo_checks_on = {bool(enabled)!r}"


def checks_enabled() -> bool:
    return bool(settings.read_settings().get(GEO_CHECKS_SETTING))
