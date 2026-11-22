# ==============================================================================
# SCRIPT_ID: tools_gee_recipes
# DESCRIPTION: Parte pura (sin Earth Engine ni red) del flujo GEE de AtlasGeo: formulas de los indices,
#   carga de una region poligonal desde un archivo del usuario (GeoJSON/SHP/GPKG/KML, con filtro
#   por atributo) y el CODIGO GEE guardado (JS/Python de gee_run_code y de la WebUI) en
#   ~/.atlasgeo/generated_scripts/gee (lo indexa graphify); nunca resultados. Tambien guarda el area
#   activa y el asset de la WebUI.
# INPUTS: {"source": "ruta o GeoJSON de la region", "code": "str (script GEE)"}
# OUTPUTS: {"region": "geometria WGS84 + bbox + resumen", "script": "ruta del codigo guardado"}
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

# indice -> bandas necesarias. FUENTE UNICA de las formulas: `index_expr` (generador de codigo) y
# `index_image` del servidor (engine/dataset.py) usan estos mismos pares y constantes; no repitas una formula en otro sitio.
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
# Nombres de archivo y expresiones de los indices
# ------------------------------------------------------------------------------

_WIN_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def slug(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text)).strip("_.-")
    s = s[:80] or "gee"
    if s.split(".")[0].upper() in _WIN_RESERVED:       # CON.py / NUL.js son dispositivos en Windows: no se pueden crear
        s = "_" + s
    return s


def index_expr(name: str) -> str:
    """Expresion del indice sobre `img`. La sintaxis es valida tanto en JavaScript como en Python (las dos
    APIs de Earth Engine comparten los nombres de metodo), asi que el generador de js y de py la comparten."""
    if name not in INDICES:
        raise ValueError(f"indice no soportado: {name}")
    if name == "savi":
        return (f"img.select('nir').subtract(img.select('red')).divide(img.select('nir').add(img.select('red'))"
                f".add({SAVI_L})).multiply({1 + SAVI_L}).rename('savi')")
    if name == "evi":
        return (f"img.select('nir').subtract(img.select('red')).multiply({EVI_G}).divide(img.select('nir')"
                f".add(img.select('red').multiply({EVI_C1})).subtract(img.select('blue').multiply({EVI_C2}))"
                f".add({EVI_L})).rename('evi')")
    a, c = INDICES[name]
    return f"img.normalizedDifference(['{a}', '{c}']).rename('{name}')"


# ------------------------------------------------------------------------------
# Codigo GEE guardado (JS del Code Editor y Python). Es lo UNICO que AtlasGeo persiste de un
# analisis: nunca se guardan resultados (rasters, tablas, estadisticas). Vive en
# ~/.atlasgeo/generated_scripts/gee/ para que el grafo de graphify del perfil lo indexe.
# Se vuelve a ejecutar con gee_run_code(script_id) cambiando solo `params`, sin reenviar el codigo.
# ------------------------------------------------------------------------------

SCRIPT_EXTS = (".js", ".py")
MAX_SCRIPT_BYTES = 512 * 1024


def scripts_dir() -> Path:
    from atlasgeo_ai.paths import generated_scripts_dir

    return generated_scripts_dir() / "gee"


def factory_dir() -> Path:
    """Recetas de fabrica (Python, versionadas con AtlasGeo, solo lectura): compuestos, agua, series anuales."""
    return Path(__file__).resolve().parents[1] / "builtin_mcps" / "gee" / "recipes"


def _factory_path(script_id: str) -> Path | None:
    p = factory_dir() / f"{slug(str(script_id).strip())}.py"
    return p if p.is_file() else None


def is_factory(script_id: str) -> bool:
    """Receta de fabrica que el usuario no reemplazo con un script propio del mismo nombre."""
    sid = slug(str(script_id).strip())
    own = any((scripts_dir() / f"{sid}.{ext}").is_file() for ext in ("py", "js"))
    return not own and _factory_path(sid) is not None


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


SCRIPT_LANGS = ("py", "js", "both")


def script_lang() -> str:
    """Lenguaje del codigo que AtlasGeo conserva: 'py' (por defecto), 'js' o 'both'. Lo elige el usuario
    (WebUI → Código, o `lang=` en la herramienta); vive en ~/.atlasgeo/gee.json como `script_lang`."""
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


def _refresh_graph() -> None:
    """Re-indexa el grafo del perfil en segundo plano (Regla 4.2). Nunca rompe al llamador."""
    try:
        from atlasgeo_ai.tools import graphify_mgr

        graphify_mgr.schedule_update()
    except Exception:  # noqa: BLE001 - el grafo es un extra, no debe impedir guardar
        pass


def _index_in_brain(path: Path, description: str = "") -> None:
    """Registra el script en el cerebro de escritura (indice de scripts) para que AtlasGeo sepa que existe.
    Nunca rompe al llamador."""
    try:
        from atlasgeo_ai.executor.sandbox import parse_contract_header
        from atlasgeo_ai.tools import knowledge

        c = parse_contract_header(path.read_text(encoding="utf-8", errors="replace"))
        knowledge.register_validated(path.stem, path, {
            "server": "gee", "descripcion": c.get("DESCRIPTION") or description, "inputs": c.get("INPUTS", ""),
            "outputs": c.get("OUTPUTS", ""), "dependencias": c.get("DEPENDENCIES", ""),
            "epsg_target": c.get("EPSG_TARGET", ""), "lenguaje": path.suffix[1:],
        })
    except Exception:  # noqa: BLE001 - el cerebro es un extra
        pass


def _with_header(name: str, lang: str, code: str, description: str) -> str:
    """Antepone el bloque de contrato (Regla 2.2) si el codigo no trae uno."""
    if "SCRIPT_ID:" in code[:600]:
        return code
    mark = "//" if lang == "js" else "#"
    head = [
        mark + " " + "=" * 78,
        f"{mark} SCRIPT_ID: {name}",
        f"{mark} DESCRIPTION: {description}",
        f'{mark} INPUTS: {{"REGION": "GeoJSON", "START": "AAAA-MM-DD", "END": "AAAA-MM-DD", "SCALE": "m"}}',
        f'{mark} OUTPUTS: {{"imagen": "ee.Image (exportada a Drive o descargada)"}}',
        f"{mark} DEPENDENCIES: [earthengine-api]" if lang == "py" else f"{mark} DEPENDENCIES: [Earth Engine Code Editor]",
        f"{mark} EPSG_TARGET: EPSG:4326",
        mark + " " + "=" * 78,
    ]
    return "\n".join(head) + "\n" + code


def _script_path(name: str, lang: str) -> Path:
    ext = ".py" if lang in ("py", "python") else ".js"
    base = str(name or "").strip()
    if base.lower().endswith(SCRIPT_EXTS):          # solo .py/.js: "ndvi_v1.2" conserva su ".2"
        base = base[:-3]
    return scripts_dir() / f"{slug(base)}{ext}"


def save_script(name: str, lang: str, code: str, *, description: str = "Script GEE guardado desde la WebUI") -> dict[str, Any]:
    if not (name or "").strip():
        raise ValueError("indica un nombre para el script")
    if not (code or "").strip():
        raise ValueError("el script esta vacio")
    if len(code.encode("utf-8")) > MAX_SCRIPT_BYTES:
        raise ValueError("el script supera 512 KB")
    p = _script_path(name, lang)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(_with_header(p.stem, p.suffix[1:], code, description), encoding="utf-8")
    _index_in_brain(p, description)
    _refresh_graph()
    return {"name": p.stem, "lang": p.suffix[1:], "path": str(p)}


def save_run_code(code: str, lang: str, *, workspace: str = "", description: str = "") -> dict[str, Any]:
    """Guarda el codigo que `gee_run_code` va a ejecutar, ANTES de ejecutarlo, para que aparezca en el
    editor de la WebUI al instante. Mismo codigo ya guardado = no se duplica: se reutiliza y se 'toca'
    (mtime) para que vuelva a salir arriba. Nunca lanza: devuelve {} si no se pudo guardar."""
    from atlasgeo_ai.tools import script_registry

    try:
        lg = "js" if str(lang).lower() in ("js", "javascript") else "py"
        text = (code or "").strip()
        if not text or len(code.encode("utf-8")) > MAX_SCRIPT_BYTES:
            return {}
        d = scripts_dir()
        d.mkdir(parents=True, exist_ok=True)
        dup = script_registry.find_duplicate(code, d)     # el hash ignora la cabecera de contrato
        if dup:
            p = d / f"{dup}.{lg}"
            if not p.is_file():
                p = next((q for q in (d / f"{dup}.js", d / f"{dup}.py") if q.is_file()), p)
            if p.is_file():
                p.touch()
                return {"name": p.stem, "lang": p.suffix[1:], "path": str(p), "reused": True}
        desc = description or "Codigo propio ejecutado con gee_run_code (calculo en Google Earth Engine)"
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        name, n = slug(f"gee_run_{workspace or 'codigo'}_{stamp}"), 2
        while (d / f"{name}.js").exists() or (d / f"{name}.py").exists():     # nunca pisar un script visible
            name, n = slug(f"gee_run_{workspace or 'codigo'}_{stamp}_{n}"), n + 1
        return save_script(name, lg, code, description=desc)
    except Exception:  # noqa: BLE001 - guardar no debe impedir ejecutar
        return {}


def update_run_code(script_id: str, code: str, lang: str = "", *, description: str = "") -> dict[str, Any]:
    """EDITA en su sitio el script `script_id` con `code` (o lo crea con ese nombre si no existe), para iterar
    un analisis sobre UN solo archivo, como en el Code Editor. Sin `lang` conserva el del archivo existente.
    Nunca lanza: devuelve {} si no se pudo guardar."""
    try:
        sid = slug(str(script_id).strip())
        want = {"python": "py", "javascript": "js"}.get((lang or "").strip().lower(), (lang or "").strip().lower())
        if want not in ("py", "js"):
            try:
                want = load_saved_code(sid)["lang"]            # conserva el lenguaje del script que se edita
            except ValueError:
                want = script_lang() if script_lang() in ("py", "js") else "py"
        existed = (scripts_dir() / f"{sid}.{want}").is_file()
        desc = description or "Codigo propio ejecutado con gee_run_code (calculo en Google Earth Engine)"
        out = save_script(sid, want, code, description=desc)
        out["updated"] = existed
        return out
    except Exception:  # noqa: BLE001 - guardar no debe impedir ejecutar
        return {}


def load_saved_code(script_id: str, lang: str = "") -> dict[str, Any]:
    """Codigo ya guardado (js o py) por su id, para volver a ejecutarlo sin que el LLM lo reenvie."""
    sid = slug(str(script_id).strip())
    want = {"python": "py", "javascript": "js"}.get((lang or "").strip().lower(), (lang or "").strip().lower())
    order = [want] if want in ("py", "js") else [script_lang() if script_lang() in ("py", "js") else "py"]
    order += [e for e in ("js", "py") if e not in order]
    for ext in order:
        p = scripts_dir() / f"{sid}.{ext}"
        if p.is_file():
            return {"name": p.stem, "lang": ext, "code": p.read_text(encoding="utf-8")}
    factory = _factory_path(sid)
    if factory is not None and want in ("", "py"):
        return {"name": factory.stem, "lang": "py", "code": factory.read_text(encoding="utf-8"), "factory": True}
    raise ValueError(f"no existe el script '{script_id}' (gee_list_recipes para ver los guardados y los de fabrica)")


def touch_saved(name: str, lang: str) -> dict[str, Any]:
    p = scripts_dir() / f"{name}.{lang}"
    if not p.is_file():
        return {}
    p.touch()                                                  # vuelve a salir arriba en el editor
    return {"name": p.stem, "lang": lang, "path": str(p), "reused": True}


def list_scripts() -> list[dict[str, Any]]:
    d = scripts_dir()
    if not d.is_dir():
        return []
    rows = [p for p in d.iterdir() if p.is_file() and p.suffix.lower() in SCRIPT_EXTS]
    return [{"name": p.stem, "lang": p.suffix[1:], "bytes": p.stat().st_size,
             "updated": datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")}
            for p in sorted(rows, key=lambda q: q.stat().st_mtime, reverse=True)]


def load_script(name: str, lang: str) -> dict[str, Any]:
    p = _script_path(name, lang)
    if not p.is_file():
        raise ValueError(f"no existe el script '{name}'")
    return {"name": p.stem, "lang": p.suffix[1:], "code": p.read_text(encoding="utf-8")}


def delete_script(name: str, lang: str) -> bool:
    p = _script_path(name, lang)
    if p.is_file():
        p.unlink()
        _refresh_graph()
        return True
    return False


def _description(code: str) -> str:
    from atlasgeo_ai.executor.sandbox import parse_contract_header

    return str(parse_contract_header(code).get("DESCRIPTION") or "")


def list_recipes(query: str = "") -> list[dict[str, Any]]:
    """Codigo guardado del usuario (agrupado por nombre, el mas reciente primero) y recetas de fabrica:
    [{name, origin, langs, description, updated?}]. `query` filtra por nombre o descripcion."""
    words = [w for w in str(query or "").lower().split() if w]
    by: dict[str, dict[str, Any]] = {}
    for r in list_scripts():
        e = by.setdefault(r["name"], {"name": r["name"], "origin": "user", "langs": [], "updated": r["updated"]})
        e["langs"].append(r["lang"])
    for e in by.values():
        e["description"] = _description(load_script(e["name"], e["langs"][0])["code"])[:200]
    rows = list(by.values())
    if factory_dir().is_dir():
        for p in sorted(factory_dir().glob("*.py")):
            if p.stem not in by:
                rows.append({"name": p.stem, "origin": "factory", "langs": ["py"],
                             "description": _description(p.read_text(encoding="utf-8"))[:200]})
    if words:
        rows = [r for r in rows if all(w in f"{r['name']} {r['description']}".lower() for w in words)]
    return rows


def load_recipe(name: str) -> dict[str, Any]:
    """Codigo (js y/o py), descripcion y parametros de una receta guardada o de fabrica."""
    sid = slug(name)
    out: dict[str, Any] = {"name": sid, "origin": "user"}
    found = False
    for ext in ("js", "py"):
        p = scripts_dir() / f"{sid}.{ext}"
        out[ext] = p.read_text(encoding="utf-8") if p.is_file() else ""
        found = found or p.is_file()
    if not found:
        factory = _factory_path(sid)
        if factory is None:
            raise ValueError(f"no existe el codigo guardado '{name}'")
        out.update(origin="factory", js="", py=factory.read_text(encoding="utf-8"))
    code = out["py"] or out["js"]
    out["description"] = _description(code)
    out["params"] = recipe_params(code)
    return out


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
