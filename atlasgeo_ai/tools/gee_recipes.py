# ==============================================================================
# SCRIPT_ID: tools_gee_recipes
# DESCRIPTION: Parte pura (sin Earth Engine ni red) del flujo GEE de AtlasGeo: formulas de los indices,
#   carga de una region poligonal desde un archivo del usuario (GeoJSON/SHP/GPKG/KML, con filtro
#   por atributo) y las recetas de fabrica. No guarda codigo GEE en local (los scripts del usuario viven en el
#   repositorio de su Code Editor). Tambien guarda el area activa y el asset de la WebUI.
# INPUTS: {"source": "ruta o GeoJSON de la region", "code": "str (script GEE)"}
# OUTPUTS: {"region": "geometria WGS84 + bbox + resumen", "recipes": "recetas de fabrica"}
# DEPENDENCIES: [shapely, geopandas (lectura de vectores)]
# EPSG_TARGET: EPSG:4326
# ==============================================================================

from __future__ import annotations

import json
import os
import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from atlasgeo_ai.paths import user_home

# ------------------------------------------------------------------------------
# Indices espectrales y mascara SCL
# ------------------------------------------------------------------------------

# indice -> bandas necesarias. FUENTE UNICA de las formulas: `index_image` del servidor (engine/dataset.py) usa estos
# mismos pares y constantes; no repitas una formula en otro sitio.
SAVI_L = 0.5                                                # factor de ajuste de suelo
EVI_G, EVI_C1, EVI_C2, EVI_L = 2.5, 6, 7.5, 1               # coeficientes estandar de EVI
INDICES: dict[str, tuple[str, ...]] = {
    "ndvi": ("nir", "red"), "ndwi": ("green", "nir"), "mndwi": ("green", "swir"), "ndmi": ("nir", "swir"),
    "nbr": ("nir", "swir2"), "savi": ("nir", "red"), "evi": ("nir", "red", "blue"),
}



# Clases de la capa SCL (Sentinel-2 L2A) que se enmascaran: sombra, nube media/alta y cirro. UNICA fuente de
# verdad: la usan el servidor GEE, el codigo generado (JS/Python) y apply_cloud_mask de remote_sensing.
# La nieve/hielo (11) NO se enmascara por defecto (en los Andes es senal real); pasala en `mask_classes`.
SCL_MASK_CLASSES: tuple[int, ...] = (3, 8, 9, 10)


# ------------------------------------------------------------------------------
# Region poligonal
# ------------------------------------------------------------------------------

def bbox_geometry(bbox: list[float]) -> dict[str, Any]:
    x0, y0, x1, y1 = (float(v) for v in bbox)
    return {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}


def _count_vertices(geom: Any) -> int:
    polys = list(geom.geoms) if geom.geom_type == "MultiPolygon" else [geom]
    return sum(len(p.exterior.coords) + sum(len(i.coords) for i in p.interiors) for p in polys)


def _read_frame(path: Path) -> Any:
    import geopandas as gpd

    p = path
    if p.suffix.lower() == ".kmz":                  # un KMZ es un zip con un .kml dentro
        import tempfile

        with zipfile.ZipFile(p) as zf:
            kml = next((n for n in zf.namelist() if n.lower().endswith(".kml")), None)
            if kml is None:
                raise ValueError("el .kmz no contiene un archivo .kml")
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "doc.kml"
                out.write_bytes(zf.read(kml))
                return gpd.read_file(out)
    if p.suffix.lower() == ".zip":
        with zipfile.ZipFile(p) as zf:
            if not any(n.lower().endswith((".shp", ".gpkg", ".geojson", ".json", ".kml")) for n in zf.namelist()):
                raise ValueError("el .zip no contiene un shapefile, GeoPackage, GeoJSON ni KML")
        return gpd.read_file(f"zip://{p}")
    return gpd.read_file(p)


def load_region(source: str, name_filter: str = "", *, max_vertices: int = 3000) -> dict[str, Any]:
    """Region poligonal desde un archivo (o un GeoJSON en texto), en WGS84, unida y simplificada.

    `name_filter`: texto que debe aparecer en algun atributo (p. ej. "Chontabamba") para quedarse solo con
    esos poligonos. Devuelve {geometry, bbox, name, features, vertices, simplified, area_km2, columns}."""
    from shapely.geometry import mapping, shape
    from shapely.ops import unary_union

    src = (source or "").strip()
    if not src:
        raise ValueError("indica la region: ruta de un archivo de poligonos o un GeoJSON")
    if src.startswith("{"):
        data = json.loads(src)
        feats = data.get("features") if data.get("type") == "FeatureCollection" else [data]
        geoms = [shape(f["geometry"] if f.get("type") == "Feature" else f) for f in feats]
        props = [(f.get("properties") or {}) if f.get("type") == "Feature" else {} for f in feats]
        name = "region"
        columns: list[str] = sorted({k for p in props for k in p})
    else:
        path = Path(src).expanduser()
        if not path.is_file():
            raise ValueError(f"no existe el archivo de region: {path}")
        gdf = _read_frame(path)
        if gdf.empty:
            raise ValueError("el archivo no contiene geometrias")
        if gdf.crs is None:
            raise ValueError("el archivo no declara sistema de referencia (CRS); asignale uno antes de usarlo")
        gdf = gdf.to_crs(4326)
        columns = [c for c in gdf.columns if c != "geometry"]
        if name_filter:
            needle = name_filter.strip().lower()
            from pandas.api.types import is_object_dtype, is_string_dtype

            text_cols = [c for c in columns if is_string_dtype(gdf[c]) or is_object_dtype(gdf[c])]
            mask = None
            for c in text_cols:
                m = gdf[c].astype(str).str.lower().str.contains(needle, regex=False)
                mask = m if mask is None else (mask | m)
            if mask is None or not bool(mask.any()):
                sample = sorted({str(v) for c in text_cols[:3] for v in gdf[c].dropna().head(8)})[:12]
                raise ValueError(f"ningun poligono contiene '{name_filter}'. Ejemplos de valores: {sample}")
            gdf = gdf[mask]
        geoms = list(gdf.geometry)
        name = path.stem
    geoms = [g for g in geoms if g is not None and not g.is_empty and g.geom_type in ("Polygon", "MultiPolygon")]
    if not geoms:
        raise ValueError("la region debe ser un poligono (el archivo no tiene poligonos o el filtro los descarto)")
    geom = unary_union([g if g.is_valid else g.buffer(0) for g in geoms])
    minx, miny, maxx, maxy = geom.bounds
    if not (-180 <= minx and maxx <= 180 and -90 <= miny and maxy <= 90):
        raise ValueError(
            f"las coordenadas estan fuera de lon/lat WGS84 (x {minx:g}..{maxx:g}, y {miny:g}..{maxy:g}): "
            "parece un CRS proyectado (p. ej. UTM). Reproyecta la region a EPSG:4326 antes de usarla")
    features = len(geoms)
    vertices = _count_vertices(geom)
    simplified = False
    if vertices > max_vertices:
        tol = 0.00005                               # ~5 m; crece hasta caber en el limite
        while vertices > max_vertices and tol < 0.05:
            geom = geom.simplify(tol, preserve_topology=True)
            vertices = _count_vertices(geom)
            tol *= 2
        simplified = True
    area_km2 = None
    try:
        import geopandas as gpd

        area_km2 = round(float(gpd.GeoSeries([geom], crs=4326).to_crs(6933).area.iloc[0]) / 1e6, 2)
    except Exception:  # noqa: BLE001 - el area es informativa
        pass
    if name_filter:
        name = f"{name}_{name_filter.strip()}"
    return {"geometry": mapping(geom), "bbox": [round(v, 6) for v in geom.bounds], "name": slug(name),
            "features": features, "vertices": vertices, "simplified": simplified, "area_km2": area_km2,
            "columns": columns}


# ------------------------------------------------------------------------------
# Nombres de archivo
# ------------------------------------------------------------------------------

_WIN_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def slug(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text)).strip("_.-")
    s = s[:80] or "gee"
    if s.split(".")[0].upper() in _WIN_RESERVED:       # CON.py / NUL.js son dispositivos en Windows: no se pueden crear
        s = "_" + s
    return s


# ------------------------------------------------------------------------------
# Codigo GEE reutilizable. AtlasGeo NO guarda codigo GEE en local: lo reutilizable son las RECETAS DE FABRICA
# (Python, versionadas con AtlasGeo, solo lectura) y los scripts del usuario en el repositorio de su Code Editor
# (tools/gee_scripts_repo.py). Nunca se guardan resultados. Se ejecutan con gee_run_code(script_id) y `params`.
# ------------------------------------------------------------------------------

def factory_dir() -> Path:
    """Recetas de fabrica (Python, versionadas con AtlasGeo, solo lectura): compuestos, agua, series anuales."""
    return Path(__file__).resolve().parents[1] / "builtin_mcps" / "gee" / "recipes"


def _factory_path(script_id: str) -> Path | None:
    p = factory_dir() / f"{slug(str(script_id).strip())}.py"
    return p if p.is_file() else None


def is_factory(script_id: str) -> bool:
    return _factory_path(str(script_id or "")) is not None


def load_factory(script_id: str) -> dict[str, Any] | None:
    """Codigo de una receta de fabrica (None si no lo es)."""
    p = _factory_path(str(script_id or ""))
    if p is None:
        return None
    return {"name": p.stem, "lang": "py", "code": p.read_text(encoding="utf-8"), "factory": True}


_PARAMS_HEAD = re.compile(r"^\s*(#|//)\s*PARAMS:\s?(.*)$")
_PARAMS_MORE = re.compile(r"^\s*(#|//)\s{2,}(.*)$")
# Lecturas de PARAMS en el codigo: PARAMS.get('x', 30) / PARAMS['x'] (Python) y PARAMS.x ?? 30 (JS).
_PARAMS_GET = re.compile(r"PARAMS\.get\(\s*['\"]([A-Za-z_]\w*)['\"]\s*(?:,\s*([^),]+))?\)")
_PARAMS_JS = re.compile(r"PARAMS\.([A-Za-z_]\w*)(?:\s*\?\?\s*([^;,)\n]+))?")
_PARAMS_ITEM = re.compile(r"PARAMS\[\s*['\"]([A-Za-z_]\w*)['\"]\s*\]")


def _literal(text: str | None) -> Any:
    import ast

    if text is None:
        return None
    raw = text.strip()
    raw = {"true": "True", "false": "False", "null": "None"}.get(raw, raw)
    try:
        return ast.literal_eval(raw)
    except (ValueError, SyntaxError):
        return None


def _kind(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    return "string"


def recipe_params(code: str) -> list[dict[str, Any]]:
    """Parametros de un script GEE: la cabecera `PARAMS:` (JSON, recetas de fabrica) o, si no la trae, las lecturas
    de PARAMS en el codigo con su valor por defecto y su tipo. [{name, type, default?, required, description}]."""
    lines = (code or "").splitlines()
    for i, line in enumerate(lines[:80]):
        m = _PARAMS_HEAD.match(line)
        if not m:
            continue
        text = [m.group(2)]
        for more in lines[i + 1:]:
            cont = _PARAMS_MORE.match(more)
            if not cont:
                break
            text.append(cont.group(2))
        try:
            spec = json.loads(" ".join(text))
        except ValueError:
            break
        return [{"required": False, "description": "", **item} for item in spec if isinstance(item, dict) and item.get("name")]
    found: dict[str, dict[str, Any]] = {}
    for rx in (_PARAMS_GET, _PARAMS_JS, _PARAMS_ITEM):
        for m in rx.finditer(code or ""):
            name = m.group(1)
            if name == "get" or name in found:
                continue
            default = _literal(m.group(2)) if rx.groups >= 2 else None
            item: dict[str, Any] = {"name": name, "type": _kind(default), "required": default is None, "description": ""}
            if default is not None:
                item["default"] = default
            found[name] = item
    return list(found.values())


_EXPORT_DICT = re.compile(r"(?:\bvar\s+|\blet\s+|\bconst\s+|^\s*)EXPORT\s*=\s*\{", re.M)
_KEY = re.compile(r"""\s*(?:"([^"]+)"|'([^']+)'|([A-Za-z_$][\w$]*))\s*:""")
_OPEN, _CLOSE = "{[(", "}])"


def export_dict_keys(code: str) -> list[str]:
    """Claves del diccionario que el script deja en EXPORT (`EXPORT = {ndvi: ..., 'agua': ...}`, JS o Python): solo
    las del primer nivel. Vacio si EXPORT es un solo resultado o no se puede leer sin ejecutar el codigo."""
    match = None
    for match in _EXPORT_DICT.finditer(code or ""):
        pass                                             # la ultima asignacion es la que vale al terminar
    if not match:
        return []
    keys: list[str] = []
    depth, i, expect_key, quote = 1, match.end(), True, ""
    while i < len(code) and depth:
        ch = code[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = ""
        elif ch == "#" or code.startswith("//", i):            # comentario de linea (Python / JS)
            end = code.find("\n", i)
            i = len(code) if end < 0 else end
            continue
        elif code.startswith("/*", i):
            end = code.find("*/", i + 2)
            i = len(code) if end < 0 else end + 2
            continue
        elif ch in "\"'`":
            if depth == 1 and expect_key:
                hit = _KEY.match(code, i)
                if hit:
                    keys.append(next(g for g in hit.groups() if g))
                    i, expect_key = hit.end(), False
                    continue
            quote = ch
        elif ch in _OPEN:
            depth += 1
        elif ch in _CLOSE:
            depth -= 1
        elif ch == "," and depth == 1:
            expect_key = True
        elif depth == 1 and expect_key and not ch.isspace():
            hit = _KEY.match(code, i)
            if hit:
                keys.append(next(g for g in hit.groups() if g))
                i, expect_key = hit.end(), False
                continue
            expect_key = False
        i += 1
    return list(dict.fromkeys(keys))


SCRIPT_LANGS = ("py", "js", "both")


def script_lang() -> str:
    """Lenguaje en el que el LLM escribe el codigo GEE: 'py' (por defecto), 'js' o 'both'. Lo elige el usuario
    (WebUI → Código); vive en ~/.atlasgeo/gee.json como `script_lang`."""
    from atlasgeo_ai.tools import gee_auth

    v = str(gee_auth.read_config().get("script_lang") or "py").strip().lower()
    return v if v in SCRIPT_LANGS else "py"


def set_script_lang(lang: str) -> str:
    from atlasgeo_ai.tools import gee_auth

    v = {"python": "py", "javascript": "js", "ambos": "both"}.get(str(lang).strip().lower(), str(lang).strip().lower())
    if v not in SCRIPT_LANGS:
        raise ValueError("lang debe ser py, js o both")
    gee_auth.update_config(script_lang=v)
    return v


def _description(code: str) -> str:
    from atlasgeo_ai.executor.sandbox import parse_contract_header

    return str(parse_contract_header(code).get("DESCRIPTION") or "")


def list_recipes(query: str = "") -> list[dict[str, Any]]:
    """Recetas de fabrica: [{name, origin, langs, description}]. `query` filtra por nombre o descripcion. Los scripts
    del usuario viven en su repositorio del Code Editor (gee_list_code_editor_scripts)."""
    words = [w for w in str(query or "").lower().split() if w]
    rows = []
    if factory_dir().is_dir():
        rows = [{"name": p.stem, "origin": "factory", "langs": ["py"],
                 "description": _description(p.read_text(encoding="utf-8"))[:200]}
                for p in sorted(factory_dir().glob("*.py"))]
    if words:
        rows = [r for r in rows if all(w in f"{r['name']} {r['description']}".lower() for w in words)]
    return rows


def load_recipe(name: str) -> dict[str, Any]:
    """Codigo, descripcion y parametros de una receta de fabrica."""
    factory = load_factory(name)
    if factory is None:
        raise ValueError(f"no existe la receta de fabrica '{name}' (gee_list_recipes)")
    return {"name": factory["name"], "origin": "factory", "lang": "py", "py": factory["code"],
            "description": _description(factory["code"]), "params": recipe_params(factory["code"])}


# ------------------------------------------------------------------------------
# Contexto de la WebUI para el LLM: el area de interes activa (dibujada o de un archivo) y el
# asset propio. Son ENTRADAS del usuario, no resultados. El LLM las lee con gee_status().
# Cada WORKSPACE maneja el suyo (<workspace>/.atlasgeo/gee_context.json): dibujar o elegir un area en un
# workspace no cambia el de otro. Se cruzan solo si el usuario lo pide (pasando `region` o eligiendo un
# archivo de otro workspace). Sin workspace no hay contexto: nunca se hereda el de otro.
# ------------------------------------------------------------------------------

def _workspace_root(workspace: str) -> Path | None:
    """Carpeta del workspace REGISTRADO `workspace` (None si no existe o no tiene ruta)."""
    name = (workspace or "").strip()
    if not name:
        return None
    try:
        from atlasgeo_ai.tools.config_store import AtlasConfig

        raw = str((AtlasConfig().list_workspaces().get(name) or {}).get("path") or "").strip()
    except Exception:  # noqa: BLE001 - sin config legible no hay workspace
        return None
    return Path(raw) if raw else None


def context_path(workspace: str = "") -> Path | None:
    root = _workspace_root(workspace)
    return root / ".atlasgeo" / "gee_context.json" if root else None


def _legacy_context_path() -> Path:
    return user_home() / "gee" / "context.json"


def _read_json(p: Path) -> dict[str, Any]:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}           # context.json corrupto (lista, texto...): se ignora


def load_context(workspace: str = "") -> dict[str, Any]:
    """AOI y asset activos DE ESE workspace. Sin workspace (o desconocido) devuelve un contexto vacio."""
    ws = (workspace or "").strip()
    p = context_path(ws)
    if p is None:
        return {"aoi": None, "asset": "", "workspace": ws}
    d = _read_json(p)
    if not d:                                         # migracion unica del archivo global antiguo, solo a SU workspace
        old = _read_json(_legacy_context_path())
        if old and (old.get("workspace") or (old.get("aoi") or {}).get("workspace")) == ws:
            d = {"aoi": old.get("aoi"), "asset": old.get("asset") or ""}
    return {"aoi": d.get("aoi"), "asset": d.get("asset") or "", "workspace": ws}


def _write_context(ctx: dict[str, Any], workspace: str) -> dict[str, Any]:
    p = context_path(workspace)
    if p is None:
        raise ValueError("elige un workspace registrado: el area y el asset se guardan en cada workspace")
    data = {"aoi": ctx.get("aoi"), "asset": ctx.get("asset") or "",
            "updated": datetime.now().isoformat(timespec="seconds")}
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")                  # atomico: un corte no deja el contexto a medias
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, p)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return load_context(workspace)


def set_aoi_from_file(path: str, region_filter: str = "", workspace: str = "") -> dict[str, Any]:
    """Marca un archivo de poligonos (ya validado) como area activa DEL workspace."""
    info = load_region(path, region_filter)
    ctx = load_context(workspace)
    ctx["aoi"] = {"kind": "file", "path": str(path), "region_filter": region_filter, "name": info["name"],
                  "workspace": workspace, "bbox": info["bbox"], "area_km2": info["area_km2"],
                  "features": info["features"]}
    _write_context(ctx, workspace)
    return info


def set_aoi_from_geometry(geometry: dict[str, Any], directory: Path, name: str = "aoi_dibujada",
                          workspace: str = "") -> dict[str, Any]:
    """Guarda el area dibujada en el mapa como GeoJSON DENTRO de `directory` (carpeta de un workspace)
    y la marca como activa de ESE workspace. Las geometrias dibujadas son datos del usuario."""
    probe = load_region(json.dumps({"type": "Feature", "properties": {}, "geometry": geometry}))
    name = slug(name) or "aoi_dibujada"
    directory.mkdir(parents=True, exist_ok=True)
    p = directory / f"{name}.geojson"
    p.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"nombre": name}, "geometry": probe["geometry"]}]}),
        encoding="utf-8")
    ctx = load_context(workspace)
    ctx["aoi"] = {"kind": "drawn", "path": str(p), "region_filter": "", "name": name, "workspace": workspace,
                  "bbox": probe["bbox"], "area_km2": probe["area_km2"], "features": probe["features"]}
    _write_context(ctx, workspace)
    return {**probe, "path": str(p)}


def clear_aoi(workspace: str = "") -> None:
    ctx = load_context(workspace)
    ctx["aoi"] = None
    _write_context(ctx, workspace)


def set_asset(asset: str, workspace: str = "") -> dict[str, Any]:
    asset = (asset or "").strip()
    if asset and not re.match(r"^[A-Za-z0-9_\-./]{3,300}$", asset):
        raise ValueError("el ID del asset solo admite letras, digitos, '_', '-', '.' y '/'")
    ctx = load_context(workspace)
    ctx["asset"] = asset
    return _write_context(ctx, workspace)
