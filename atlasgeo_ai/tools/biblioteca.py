# ==============================================================================
# SCRIPT_ID: biblioteca
# DESCRIPTION: Biblioteca global de datos. El usuario registra carpetas con un ALIAS (por lugar o proyecto,
#   p. ej. "Oxapampa") y su sistema de coordenadas (EPSG:4326 o una zona UTM); AtlasGeo las escanea y anota de
#   cada archivo su tipo, CRS, extension en WGS84 y resolucion, para encontrar datos POR LUGAR desde cualquier
#   workspace. Contiene rasters, nubes de puntos, fotos (con GPS y grupos de fotos), scripts, documentos y
#   otros; NO bases de datos ni vectores (seccion Bases de datos), proyectos de programas ni workflows (seccion
#   Workflows): esos se omiten y se cuentan. Los datos no se copian ni se modifican (SOLO LECTURA para el LLM).
#   Registro: ~/.atlasgeo/biblioteca/registro.json; catalogo por carpeta: ~/.atlasgeo/biblioteca/<slug>.json.
#   Una de las carpetas puede ser la CARPETA DE SCRIPTS: ahi se guardan (una subcarpeta por servidor) los scripts
#   que el usuario pide guardar de los servidores sin toolbox AtlasGeo-AI.
# INPUTS: {"nombre": "str alias", "ruta": "str carpeta del usuario", "crs": "str EPSG:4326 o zona UTM"}
# OUTPUTS: {"dict": "registro, catalogo, resultados de busqueda o recurso resuelto"}
# DEPENDENCIES: [gateway.workspace (escaner), tools.biblioteca_geo, tools.config_store]
# EPSG_TARGET: 4326 para bbox de busqueda; los datos quedan en su CRS nativo
# ==============================================================================

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from atlasgeo_ai.gateway.workspace import CATEGORY_ORDER, scan_folder_ex, slugify
from atlasgeo_ai.paths import biblioteca_dir, biblioteca_registry_path
from atlasgeo_ai.tools import biblioteca_geo
from atlasgeo_ai.tools.config_store import atomic_write_text, file_lock, read_json_or_quarantine
from atlasgeo_ai.tools.workflows import workflow_software

GRUPOS_FOTOS = "grupos_fotos"   # una entrada por carpeta con fotos con GPS (p. ej. un vuelo de dron)
# Lo que NO va en la Biblioteca (tiene su propia seccion): bases de datos y vectores -> "Bases de datos";
# proyectos de programas -> no son datos compartibles; workflows -> seccion "Workflows".
EXCLUDED = {
    "bases_datos_espaciales": "bases_datos", "vectores": "vectores", "proyectos_qgis": "proyectos",
}
PROJECT_EXTS = {".qgz", ".qgs", ".qml", ".aprx", ".mxd", ".ppkx", ".mpkx", ".psx", ".psz"}
OMIT_HINT = {
    "bases_datos": "registralas en Bases de datos", "vectores": "cargalos en Bases de datos",
    "proyectos": "los proyectos de QGIS/ArcGIS/Metashape no van en la Biblioteca",
    "workflows": "registralos en la seccion Workflows",
}
CATEGORIES = [c for c in CATEGORY_ORDER if c not in EXCLUDED and c != "otros"] + [GRUPOS_FOTOS, "otros"]
GEO_CATEGORIES = {"rasters", "nubes_puntos", "imagenes", "otros"}
# Carpetas internas de proyectos (bloques de Metashape `<proyecto>.files`, cache de QGIS...): solo meten ruido.
_SKIP_PARTS = re.compile(r"\.files$|^_atlasgeo_jobs$", re.I)
WGS84 = {"crs": "EPSG:4326", "epsg": 4326, "etiqueta": "WGS 84 (geograficas)"}
MAX_GEO_FILES = 20_000      # archivos a los que se leen metadatos geograficos por escaneo
_NAME_RE = re.compile(r"^[\w .\-()áéíóúñÁÉÍÓÚÑ]{1,60}$")


def registro_path() -> Path:
    return biblioteca_registry_path()


def _catalog_path(slug: str) -> Path:
    return biblioteca_dir() / f"{slug}.json"


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _load() -> dict[str, Any]:
    path = registro_path()
    if not path.exists():
        return {"carpetas": {}}
    data = read_json_or_quarantine(path)
    if not isinstance(data, dict) or not isinstance(data.get("carpetas"), dict):
        return {"carpetas": {}}
    return data


def _save(data: dict[str, Any]) -> None:
    atomic_write_text(registro_path(), json.dumps(data, ensure_ascii=False, indent=2))


def carpetas() -> dict[str, dict[str, Any]]:
    return dict(_load()["carpetas"])


# ---- carpeta de scripts ----------------------------------------------------------------------------------------
SCRIPTS_KEY = "carpeta_scripts"
NO_SCRIPTS_FOLDER = ("Aun no hay carpeta de scripts: pidele al usuario que marque una carpeta de su Biblioteca "
                     "(WebUI > Biblioteca > Carpeta de scripts, o `atlasgeo biblioteca scripts <nombre>`).")


def scripts_folder_name() -> str | None:
    """Alias de la carpeta de la Biblioteca elegida para los scripts (None si no hay o ya no esta registrada)."""
    reg = _load()
    name = reg.get(SCRIPTS_KEY)
    return name if name in reg["carpetas"] else None


def scripts_dir() -> Path | None:
    """Raiz de los scripts guardados (subcarpeta por servidor dentro); None si el usuario aun no eligio carpeta."""
    name = scripts_folder_name()
    return Path(carpetas()[name]["path"]) if name else None


def set_scripts_folder(nombre: str | None) -> dict[str, Any]:
    """Marca una carpeta ya registrada como carpeta de scripts (None la desmarca). No mueve archivos."""
    with file_lock(registro_path()):
        reg = _load()
        if nombre is None:
            reg.pop(SCRIPTS_KEY, None)
            _save(reg)
            return {"estado": "ok", "carpeta_scripts": None}
        if nombre not in reg["carpetas"]:
            return {"estado": "no_registrado", "error": f"'{nombre}' no esta en la Biblioteca: registrala antes."}
        reg[SCRIPTS_KEY] = nombre
        _save(reg)
    return {"estado": "ok", "carpeta_scripts": nombre, "path": carpetas()[nombre]["path"],
            "nota": "Los scripts que pidas guardar iran aqui, en una subcarpeta por servidor."}


# ---- escaneo ---------------------------------------------------------------------------------------------------
def parse_crs(value: str) -> dict[str, Any]:
    """Sistema de la carpeta: EPSG:4326 (geograficas) o una zona UTM WGS84 ('18S', '32718', 'EPSG:32718').
    ValueError si no se entiende o esta vacio."""
    from atlasgeo_ai.gateway.workspace import parse_utm

    raw = str(value or "").strip()
    if not raw:
        raise ValueError("Elige el sistema de coordenadas de la carpeta: EPSG:4326 o una zona UTM (ej. 18S).")
    if re.sub(r"[\s:_-]", "", raw.lower()) in ("4326", "epsg4326", "wgs84"):
        return dict(WGS84)
    utm = parse_utm(raw)
    return {"crs": f"EPSG:{utm['epsg']}", "epsg": utm["epsg"], "utm_zone": utm["utm_zone"], "etiqueta": utm["crs"]}


def _scan(root: Path, crs: str | None = None) -> tuple[dict[str, list[dict[str, Any]]], bool, int, dict[str, int]]:
    """Catalogo con metadatos geograficos. Excluye (y cuenta) lo que va en otras secciones. Marca `crs_distinto`
    en los archivos cuyo CRS no es el de la carpeta."""
    raw, truncated = scan_folder_ex(root)
    catalog: dict[str, list[dict[str, Any]]] = {cat: [] for cat in CATEGORIES}
    omitidos: dict[str, int] = {}
    geo_done = 0
    for cat, entries in raw.items():
        for entry in entries:
            if any(_SKIP_PARTS.search(part) for part in Path(entry["path"]).parts[:-1]):
                continue
            path = root / entry["path"]
            reason = EXCLUDED.get(cat) or ("proyectos" if path.suffix.lower() in PROJECT_EXTS else None)
            if reason is None and workflow_software(path):
                reason = "workflows"
            if reason:
                omitidos[reason] = omitidos.get(reason, 0) + 1
                continue
            if cat in GEO_CATEGORIES and geo_done < MAX_GEO_FILES:
                meta = biblioteca_geo.describe(path)
                if meta:
                    geo_done += 1
                    entry = {**entry, **meta}
                    if crs and meta.get("crs") and meta["crs"] != crs:
                        entry["crs_distinto"] = True
            catalog[cat].append(entry)
    photos = [(e["path"], e) for items in catalog.values() for e in items if e.get("subtipo") == "foto_gps"]
    catalog[GRUPOS_FOTOS] = biblioteca_geo.photo_groups(photos)
    return catalog, truncated or geo_done >= MAX_GEO_FILES, geo_done, omitidos


def _counts(catalog: dict[str, list[dict[str, Any]]]) -> dict[str, int]:
    return {cat: len(items) for cat, items in catalog.items() if items}


def _write_catalog(nombre: str, entry: dict[str, Any], catalog: dict[str, list[dict[str, Any]]],
                   truncated: bool) -> None:
    data = {"nombre": nombre, "path": entry["path"], "scanned_at": entry["scanned_at"], "catalog": catalog}
    if truncated:
        data["truncated"] = True
    atomic_write_text(_catalog_path(entry["slug"]), json.dumps(data, ensure_ascii=False))


def _check_scope(root: Path) -> str | None:
    """La Biblioteca no se mezcla con los workspaces (alcances distintos) ni consigo misma."""
    from atlasgeo_ai.gateway.pathguard import workspace_containing, workspace_roots

    ws = workspace_containing(root)
    if ws:
        return f"La carpeta esta dentro del workspace '{ws}': lo de un workspace solo se usa en el (no es global)."
    for name, ws_root in workspace_roots().items():
        if root in ws_root.parents:
            return f"La carpeta contiene el workspace '{name}': registra una subcarpeta que no lo incluya."
    for name, item in carpetas().items():
        other = Path(item["path"])
        if root == other or root in other.parents or other in root.parents:
            return f"Se superpone con la carpeta '{name}' de la Biblioteca ({other})."
    return None


def add(nombre: str, ruta: str, crs: str) -> dict[str, Any]:
    """Registra la carpeta con su alias y su sistema de coordenadas y la escanea. No copia ni modifica nada."""
    nombre = (nombre or "").strip()
    if not _NAME_RE.match(nombre):
        return {"estado": "invalida", "error": "Nombre vacio o con caracteres no validos (max. 60)."}
    try:
        sistema = parse_crs(crs)
    except ValueError as exc:
        return {"estado": "invalida", "error": str(exc)}
    root = Path(ruta or "").expanduser()
    if not str(ruta or "").strip() or not root.is_dir():
        return {"estado": "no_encontrado", "error": f"No existe la carpeta: {ruta}"}
    root = root.resolve()
    with file_lock(registro_path()):
        reg = _load()
        if nombre in reg["carpetas"]:
            return {"estado": "duplicado", "error": f"Ya hay una carpeta llamada '{nombre}' en la Biblioteca."}
        problem = _check_scope(root)
        if problem:
            return {"estado": "invalida", "error": problem}
        slugs = {c.get("slug") for c in reg["carpetas"].values()}
        slug = base = slugify(nombre)
        n = 2
        while slug in slugs:
            slug, n = f"{base}_{n}", n + 1
        reg["carpetas"][nombre] = {"path": str(root), "slug": slug, **sistema, "added_at": _now()}
        _save(reg)
    return rescan(nombre)


def rescan(nombre: str) -> dict[str, Any]:
    entry = carpetas().get(nombre)
    if not entry:
        return {"estado": "no_registrado", "error": f"'{nombre}' no esta en la Biblioteca."}
    root = Path(entry["path"])
    if not root.is_dir():
        return {"estado": "no_encontrado", "error": f"La carpeta ya no existe o no esta conectada: {root}"}
    catalog, truncated, geo, omitidos = _scan(root, entry.get("crs"))
    distintos = sum(1 for items in catalog.values() for e in items if e.get("crs_distinto"))
    with file_lock(registro_path()):
        reg = _load()
        if nombre not in reg["carpetas"]:
            return {"estado": "no_registrado", "error": f"'{nombre}' se quito de la Biblioteca durante el escaneo."}
        item = reg["carpetas"][nombre]
        item.update(counts=_counts(catalog), scanned_at=_now(), truncated=truncated, con_geo=geo, omitidos=omitidos,
                    crs_distintos=distintos)
        _write_catalog(nombre, item, catalog, truncated)
        _save(reg)
    res: dict[str, Any] = {"estado": "ok", "nombre": nombre, "path": str(root), "crs": entry.get("crs"),
                           "counts": item["counts"], "con_geo": geo, "truncated": truncated}
    if omitidos:
        res["omitidos"] = {k: f"{v} ({OMIT_HINT[k]})" for k, v in omitidos.items()}
    if distintos:
        res["aviso"] = f"{distintos} archivo(s) en un CRS distinto de {entry.get('crs')} (marcados crs_distinto)."
    return res


def remove(nombre: str) -> dict[str, Any]:
    """Quita la carpeta del registro (NO borra ningun archivo del usuario)."""
    with file_lock(registro_path()):
        reg = _load()
        item = reg["carpetas"].pop(nombre, None)
        if item is None:
            return {"estado": "no_registrado", "error": f"'{nombre}' no esta en la Biblioteca."}
        if reg.get(SCRIPTS_KEY) == nombre:
            reg.pop(SCRIPTS_KEY)
        _save(reg)
    _catalog_path(item["slug"]).unlink(missing_ok=True)
    return {"estado": "ok", "nombre": nombre, "nota": "Solo se quito del registro; tus archivos siguen intactos."}


def catalog(nombre: str) -> dict[str, Any]:
    entry = carpetas().get(nombre)
    if not entry:
        raise KeyError(f"'{nombre}' no esta en la Biblioteca.")
    try:
        data = json.loads(_catalog_path(entry["slug"]).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise FileNotFoundError(f"'{nombre}' sin catalogo: ejecuta `atlasgeo biblioteca rescan \"{nombre}\"`.") from exc
    return data if isinstance(data, dict) else {}


# ---- consultas del LLM -----------------------------------------------------------------------------------------
def listing() -> list[dict[str, Any]]:
    scripts = scripts_folder_name()
    return [{"nombre": n, "path": c["path"], "crs": c.get("crs"), "sistema": c.get("etiqueta"), "counts": c.get("counts", {}),
             "carpeta_scripts": n == scripts,
             "scanned_at": c.get("scanned_at"), "omitidos": c.get("omitidos", {}),
             "crs_distintos": c.get("crs_distintos", 0), "conectada": Path(c["path"]).is_dir()}
            for n, c in sorted(carpetas().items())]


def _matches(entry: dict[str, Any], words: list[str]) -> bool:
    text = " ".join(str(entry.get(k, "")) for k in ("path", "subtipo", "software", "crs")).lower()
    return all(w in text for w in words)


def find(texto: str = "", tipo: str | None = None, bbox: list[float] | None = None, carpeta: str | None = None,
         limit: int = 50) -> dict[str, Any]:
    """Busca en todas las carpetas (o en una) por texto, tipo (categoria o subtipo) y/o un AOI en WGS84."""
    if bbox is not None and (len(bbox) != 4 or not (bbox[0] < bbox[2] and bbox[1] < bbox[3])):
        return {"error": "bbox debe ser [minlon, minlat, maxlon, maxlat] en WGS84 con min < max."}
    words = [w for w in re.split(r"\s+", (texto or "").lower()) if w]
    results: list[dict[str, Any]] = []
    total = 0
    for nombre, item in sorted(carpetas().items()):
        if carpeta and nombre != carpeta:
            continue
        try:
            cat_data = catalog(nombre).get("catalog", {})
        except (KeyError, FileNotFoundError):
            continue
        for cat, entries in cat_data.items():
            for e in entries:
                if tipo and tipo not in (cat, e.get("subtipo"), e.get("software")):
                    continue
                if words and not _matches(e, words):
                    continue
                if bbox is not None and not biblioteca_geo.bbox_intersects(e.get("bbox_wgs84"), bbox):
                    continue
                total += 1
                if len(results) < limit:
                    results.append({"carpeta": nombre, "categoria": cat,
                                    "path": str(Path(item["path"]) / e["path"]),
                                    **{k: v for k, v in e.items() if k not in ("path",)}})
    return {"total": total, "mostrados": len(results), "resultados": results,
            "nota": "Biblioteca global = solo lectura: usa los archivos como entrada y guarda los productos en el "
                    "workspace (recorte/reproyeccion solo de lo que necesitas)."}


def resolve(nombre: str, workspace: str | None = None) -> dict[str, Any]:
    """Archivo por nombre (o parte de el): primero el workspace en foco, despues la Biblioteca."""
    from atlasgeo_ai.gateway import workspace as ws_mod

    key = (nombre or "").strip().lower()
    if not key:
        return {"error": "nombre vacio."}
    hits: list[dict[str, Any]] = []
    if workspace:
        try:
            data = ws_mod.get_catalog(workspace)
            root = Path(ws_mod.list_workspaces()[workspace]["path"])
            for cat, entries in (data.get("catalog") or {}).items():
                hits += [{"origen": "workspace", "workspace": workspace, "categoria": cat,
                          "path": str(root / e["path"])} for e in entries if key in e["path"].lower()]
        except (KeyError, FileNotFoundError):
            pass
    if hits:
        return {"encontrado_en": "workspace", "resultados": hits[:20], "total": len(hits)}
    lib = find(texto=key, limit=20)
    if lib["total"]:
        return {"encontrado_en": "biblioteca", "resultados": lib["resultados"], "total": lib["total"],
                "nota": lib["nota"]}
    return {"encontrado_en": None, "resultados": [], "total": 0,
            "nota": f"'{nombre}' no esta en el workspace ni en la Biblioteca (biblioteca_list para ver carpetas)."}
