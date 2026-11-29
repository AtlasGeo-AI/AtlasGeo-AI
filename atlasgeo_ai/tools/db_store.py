# ==============================================================================
# SCRIPT_ID: db_store
# DESCRIPTION: Bases de datos espaciales propias del workspace, sin abrir ningun programa (GDAL):
#   - create: crea un GeoPackage (.gpkg), una SpatiaLite (.sqlite) o una Geodatabase de archivo (.gdb) en outputs/
#     del workspace y la registra para verla en las listas de bases (la .gdb se registra al guardarle su primera capa:
#     GDAL no lee una .gdb sin capas). Si ya existe, se reutiliza.
#   - save_layers: guarda capas vectoriales (archivos o resultados de otros pasos) como tablas de una de esas bases.
#     Solo escribe en bases DENTRO de un workspace registrado: las bases globales son de solo lectura. Reemplazar una
#     tabla que ya existe exige confirm_destructive (lo confirma el usuario).
# INPUTS: {"fmt": "gpkg|spatialite|gdb", "name": "str", "db": "str nombre registrado o ruta", "layers": "list"}
# OUTPUTS: {"path": "str base", "db": "str nombre registrado", "layers": "list tablas escritas"}
# DEPENDENCIES: [pyogrio, fiona, geopandas, tools.resources, gateway.spatial, gateway.gdb]
# EPSG_TARGET: el de cada capa (las recetas ya las llevan al UTM del workspace)
# ==============================================================================

from __future__ import annotations

from pathlib import Path
from typing import Any

from atlasgeo_ai.tools.layer_extract import OUTPUT_DIR, safe_name

# formato -> (extension, driver de GDAL, opciones de creacion)
FORMATS: dict[str, tuple[str, str, dict[str, str]]] = {
    "gpkg": (".gpkg", "GPKG", {}),
    "spatialite": (".sqlite", "SQLite", {"SPATIALITE": "YES"}),
    "gdb": (".gdb", "OpenFileGDB", {}),
}
_PLACEHOLDER = "atlasgeo_init"          # capa temporal para crear la base vacia (se borra enseguida)


class StoreError(RuntimeError):
    """No se pudo crear la base o guardar las capas (el mensaje va al usuario)."""


def format_of(path: Path) -> str:
    suffix = path.suffix.lower()
    for fmt, (ext, _, _) in FORMATS.items():
        if suffix == ext or (fmt == "spatialite" and suffix in (".db", ".sqlite3", ".spatialite")):
            return fmt
    raise StoreError(f"'{path.name}' no es un GeoPackage, SpatiaLite ni Geodatabase (.gpkg, .sqlite, .gdb).")


def _within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _create_empty(path: Path, fmt: str) -> None:
    """Base vacia: GDAL solo la crea junto con una capa, asi que se crea con una temporal y se borra."""
    import fiona
    import geopandas as gpd
    from shapely.geometry import Point

    _, driver, options = FORMATS[fmt]
    path.parent.mkdir(parents=True, exist_ok=True)
    gpd.GeoDataFrame({"id": [1]}, geometry=[Point(0, 0)], crs="EPSG:4326").to_file(
        path, layer=_PLACEHOLDER, driver=driver, engine="pyogrio", **options)
    fiona.remove(str(path), layer=_PLACEHOLDER, driver=driver)


def _register(name: str, path: Path) -> str | None:
    """Registra la base (nombre = `name`); None si no se pudo (p. ej. una .gdb todavia sin capas)."""
    from atlasgeo_ai.gateway import spatial
    from atlasgeo_ai.tools.resources import add_spatial_db

    target = str(path.resolve())
    for alias, entry in spatial.registered_dbs().items():
        if str(Path(entry.get("path", "")).resolve()) == target:
            return alias
    rep = add_spatial_db(safe_name(name), target)
    return rep["db"] if rep.get("estado") == "registrada" else None


def create(fmt: str, name: str, workspace: dict[str, Any]) -> dict[str, Any]:
    """Crea (o reutiliza) la base `name` en `<workspace>/outputs/`."""
    if fmt not in FORMATS:
        raise StoreError(f"formato desconocido '{fmt}' (usa {', '.join(FORMATS)}).")
    if not str(name or "").strip():
        raise StoreError("Indica el nombre de la base de datos.")
    path = Path(workspace["path"]) / OUTPUT_DIR / f"{safe_name(name)}{FORMATS[fmt][0]}"
    existed = path.exists()
    if not existed:
        _create_empty(path, fmt)
    alias = _register(name, path) if fmt != "gdb" or existed else None
    res = {"path": str(path), "db": alias, "format": fmt, "existed": existed}
    if alias is None and fmt == "gdb":
        res["note"] = "La .gdb se registra al guardarle su primera capa."
    return res


def _target(db: str, workspace: dict[str, Any]) -> Path:
    """Base de destino por nombre registrado o ruta (relativa: al workspace de la ejecucion). Debe estar dentro de un
    workspace registrado: las bases globales no se tocan."""
    from atlasgeo_ai.gateway import spatial
    from atlasgeo_ai.gateway.pathguard import workspace_roots

    entry = spatial.registered_dbs().get(db)
    path = Path(entry["path"]) if entry else Path(db).expanduser()
    if not path.is_absolute():
        path = Path(workspace["path"]) / path
    roots = [Path(workspace["path"]), *workspace_roots().values()]
    if not any(_within(path, root) for root in roots):
        raise StoreError(f"'{db}' esta fuera de tus workspaces: las bases globales son de solo lectura. Crea una base "
                         "en un workspace (db_create) y guarda ahi.")
    return path


def _existing_layers(path: Path) -> set[str]:
    import pyogrio

    try:
        return {str(row[0]) for row in pyogrio.list_layers(path)}
    except Exception:  # noqa: BLE001 - base vacia (GDAL no lista una .gdb/.gpkg sin capas)
        return set()


def save_layers(db: str, layers: list[dict[str, Any]], workspace: dict[str, Any], *,
                confirm_destructive: bool = False) -> dict[str, Any]:
    """Guarda cada capa `{"path": archivo vectorial, "name": tabla}` en la base `db` (la crea si no existe)."""
    import geopandas as gpd

    if not layers:
        raise StoreError("Agrega al menos una capa para guardar.")
    path = _target(str(db or ""), workspace)
    fmt = format_of(path)
    if not path.exists():
        _create_empty(path, fmt)
    _, driver, options = FORMATS[fmt]
    existing = _existing_layers(path)
    names = [safe_name(item.get("name") or Path(str(item.get("path") or "")).stem) for item in layers]
    clash = sorted(set(names) & existing)
    if clash and not confirm_destructive:
        raise StoreError(f"Ya existen las tablas {clash} en {path.name}: confirma para reemplazarlas.")
    written = []
    for item, table in zip(layers, names):
        source = Path(str(item.get("path") or ""))
        if not source.exists():
            raise StoreError(f"No existe la capa a guardar: {source}")
        try:
            gdf = gpd.read_file(source)
        except Exception as exc:  # noqa: BLE001 - raster u otro formato no vectorial
            raise StoreError(f"'{source.name}' no es una capa vectorial: {exc}") from exc
        if table in existing:                                      # confirmado: reemplazar la tabla
            import fiona

            fiona.remove(str(path), layer=table, driver=driver)
        gdf.to_file(path, layer=table, driver=driver, engine="pyogrio", **options)
        written.append({"name": table, "features": int(len(gdf)), "source": str(source),
                        "epsg": gdf.crs.to_epsg() if gdf.crs is not None else None})
    alias = _register(path.stem, path)
    if fmt == "gdb" and alias:                                     # la copia de lectura de la .gdb, al dia
        from atlasgeo_ai.gateway import gdb

        gdb.build_mirror(path)
    return {"path": str(path), "db": alias, "format": fmt, "layers": written}
