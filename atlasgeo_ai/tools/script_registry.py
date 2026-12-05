# ==============================================================================
# SCRIPT_ID: tools_script_registry
# DESCRIPTION: Registro unificado de scripts reutilizables (F5). Une los scripts
#   guardados por el usuario (carpeta de scripts de su Biblioteca, <carpeta>/<servidor>/) y del cerebro BASE
#   (el que el desarrollador entrena y se distribuye), con su contrato
#   (descripcion/entradas/salidas). Permite buscarlos, detectar duplicados al
#   guardar, versionar al reemplazar y medir el uso (scripts creados vs
#   reutilizados): la metrica del ciclo de aprendizaje. En el cerebro de
#   APRENDIZAJE cada script es una referencia (nodo sin codigo) que apunta a su
#   archivo en la carpeta de scripts de la Biblioteca.
# INPUTS: {"runtime_root": "Path carpeta de scripts de la Biblioteca", "script_id": "str"}
# OUTPUTS: {"list[dict]": "scripts con path/origen/contrato", "stats": "dict de uso"}
# DEPENDENCIES: [executor.sandbox.parse_contract_header, tools.knowledge, brain.references, paths]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import ast
import contextlib
import json
import os
import re
import shutil
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from atlasgeo_ai.brain import references
from atlasgeo_ai.brain.references import Reference
from atlasgeo_ai.executor.sandbox import parse_contract_header

_ORIGIN_PRIORITY = {"runtime": 0, "base": 1}
_lock = threading.Lock()
MAX_VERSIONS = 10      # copias en _versions/ que se conservan por script


# Scripts de ESTILO (simbologia, etiquetas, vista del mapa) no se guardan: no procesan nada y no se reutilizan.
_STYLE_CODE = (
    "setRenderer(", "SingleSymbolRenderer", "GraduatedSymbolRenderer", "CategorizedSymbolRenderer", "RuleBasedRenderer",
    "QgsMarkerSymbol", "QgsFillSymbol", "QgsLineSymbol", "QgsSymbol.", "setColorRamp", "QgsPalLayerSettings", "setLabeling",
    "setLabelsEnabled", "saveNamedStyle", "loadNamedStyle", "triggerRepaint", "zoomToFeatureExtent", "zoomToFullExtent",
    "setOpacity(", "QgsLayoutItem",
)
_STYLE_WORDS = re.compile(r"estil|style|simbolog|symbol|colore|paleta|palette|etiquet|label|apariencia|visualiz|zoom|layout", re.I)
_PROCESS_CODE = (
    "processing.run", "gdal", "ogr.", "rasterio", "geopandas", "gpd.", "to_file(", "sqlite3", "psycopg",
    "QgsVectorFileWriter", "QgsRasterCalculator", "QgsRasterFileWriter", ".overlay(", "sjoin", "numpy", "pandas",
    "arcpy", "laspy", "pdal", ".buffer(", ".dissolve(", ".clip(", "ee.Image", "ee.Feature", "ST_",
)


def style_only_reason(code: str, script_id: str = "", description: str = "") -> str | None:
    """Motivo por el que NO se guarda (script de estilo/simbologia/vista sin procesamiento), o None si se puede guardar."""
    if any(m in code for m in _PROCESS_CODE):
        return None
    if any(m in code for m in _STYLE_CODE) or _STYLE_WORDS.search(f"{script_id} {description}"):
        return ("Script de estilo/simbología/vista: no procesa datos, así que no se guarda en la carpeta de scripts "
                "(solo se guardan scripts de procesamiento reutilizables).")
    return None


def brain_script_dirs() -> list[tuple[str, Path]]:
    """Carpeta de scripts distribuidos con el cerebro BASE: [(origen, ruta)]. El de APRENDIZAJE no guarda copias:
    sus scripts son referencias a la carpeta de scripts de la Biblioteca."""
    from atlasgeo_ai.tools import knowledge

    try:
        return [("base", Path(knowledge._brain_scripts_dir("base")))]  # noqa: SLF001
    except Exception:  # noqa: BLE001 - un cerebro sin inicializar no debe romper el catálogo
        return []


def _read_contract(path: Path) -> dict[str, str]:
    try:
        return parse_contract_header(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return {}


def iter_scripts(runtime_root: Path | None, *, server: str | None = None) -> list[dict[str, Any]]:
    """Todos los scripts conocidos, sin duplicados (gana runtime > learning > base)."""
    found: dict[str, dict[str, Any]] = {}

    def _add(origin: str, srv: str, path: Path) -> None:
        sid = path.stem
        entry = {
            "script_id": sid, "server": srv, "origin": origin, "path": str(path),
            "contract": _read_contract(path),
        }
        prev = found.get(sid)
        if prev is None or _ORIGIN_PRIORITY[origin] < _ORIGIN_PRIORITY[prev["origin"]]:
            found[sid] = entry

    if runtime_root is not None and Path(runtime_root).is_dir():
        root = Path(runtime_root)
        for sub in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("_")):
            if server and sub.name != server:
                continue
            for path in sorted([*sub.glob("*.py"), *sub.glob("*.js")]):
                _add("runtime", sub.name, path)
    if server is None:
        for origin, folder in brain_script_dirs():
            if folder.is_dir():
                for path in sorted([*folder.glob("*.py"), *folder.glob("*.js")]):
                    _add(origin, "brain", path)
    return list(found.values())


def find_by_path(path: str | Path, runtime_root: Path | None) -> dict[str, Any] | None:
    """El script registrado (runtime o cerebros) que es este archivo; None si el archivo no esta registrado."""
    try:
        target = Path(path).expanduser().resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    return next((entry for entry in iter_scripts(runtime_root) if Path(entry["path"]).resolve() == target), None)


def find_script(script_id: str, runtime_root: Path | None, server: str | None = None) -> dict[str, Any] | None:
    sid = re.sub(r"[^A-Za-z0-9_\-]", "_", script_id)
    for entry in iter_scripts(runtime_root, server=server):
        if entry["script_id"] == sid:
            return entry
    if server:  # el script pudo guardarse en el cerebro sin servidor
        for entry in iter_scripts(runtime_root):
            if entry["script_id"] == sid:
                return entry
    return None


def _tokens(text: str) -> set[str]:
    return {w[:5] for w in re.split(r"[^a-z0-9áéíóúñ]+", text.lower()) if len(w) > 2}


def find_similar(
    script_id: str, description: str, runtime_root: Path | None, *, threshold: float = 0.5, limit: int = 3
) -> list[dict[str, Any]]:
    """Scripts existentes parecidos (por id + descripción, Jaccard) para evitar duplicados."""
    mine = _tokens(f"{script_id} {description}")
    if not mine:
        return []
    scored: list[tuple[float, dict[str, Any]]] = []
    for e in iter_scripts(runtime_root):
        if e["script_id"] == script_id:
            continue
        other = _tokens(f"{e['script_id']} {e['contract'].get('DESCRIPTION', '')}")
        if not other:
            continue
        j = len(mine & other) / len(mine | other)
        if j >= threshold:
            scored.append((j, e))
    scored.sort(key=lambda p: -p[0])
    return [
        {"script_id": e["script_id"], "origin": e["origin"], "similarity": round(j, 2),
         "description": e["contract"].get("DESCRIPTION", "")}
        for j, e in scored[:limit]
    ]


def archive_previous(dest: Path, new_code: str) -> Path | None:
    """Si `dest` existe con contenido distinto, lo mueve a _versions/ y devuelve la ruta."""
    if not dest.is_file():
        return None
    try:
        if dest.read_text(encoding="utf-8") == new_code:
            return None
    except OSError:
        return None
    versions = dest.parent / "_versions"
    versions.mkdir(parents=True, exist_ok=True)
    # Microsegundos: dos reemplazos en el mismo segundo no se pisan (se perderia una version).
    target = versions / f"{dest.stem}.{datetime.now():%Y%m%d_%H%M%S_%f}{dest.suffix or '.py'}"
    n = 1
    while target.exists():      # el reloj de Windows (~15 ms) repite microsegundos: no pisar una version
        n += 1
        target = versions / f"{target.stem.split('_dup')[0]}_dup{n}{target.suffix}"
    shutil.copy2(dest, target)
    _prune_versions(versions, dest.stem, dest.suffix or ".py")
    return target


def _prune_versions(versions: Path, stem: str, suffix: str, keep: int = MAX_VERSIONS) -> None:
    """Conserva solo las `keep` ultimas versiones de un script (el nombre ordena por fecha)."""
    pattern = re.compile(rf"^{re.escape(stem)}\.\d{{8}}_\d{{6}}(?:_\d{{6}})?(?:_dup\d+)?{re.escape(suffix)}$")
    old = sorted(p for p in versions.iterdir() if p.is_file() and pattern.match(p.name))
    for p in old[:-keep]:
        with contextlib.suppress(OSError):
            p.unlink()


# ------------------------------------------------------- Persistencia sin duplicados


def normalized_hash(code: str) -> str:
    """Huella del CODIGO sin cabecera de contrato, comentarios iniciales ni espacios: dos scripts
    iguales salvo formato/cabecera dan la misma huella."""
    import hashlib

    lines = [ln.rstrip() for ln in code.splitlines()]
    # bloque PARAMETROS (area, fechas, escala): es dato, no logica. Misma plantilla con otro AOI = mismo script.
    # Se quita ANTES de recortar los comentarios iniciales (sus marcadores tambien son comentarios).
    kept: list[str] = []
    inside = False
    for ln in lines:
        if "---- PARAMETROS" in ln:
            inside = True
            continue
        if "---- FIN PARAMETROS" in ln:
            inside = False
            continue
        if not inside:
            kept.append(ln)
    lines = kept
    while lines and (not lines[0].strip() or lines[0].lstrip().startswith(("#", "//"))):
        lines.pop(0)
    body ="\n".join(re.sub(r"[ \t]+", " ", ln.strip()) for ln in lines if ln.strip())
    return hashlib.sha1(body.encode("utf-8")).hexdigest()


def find_duplicate(code: str, server_dir: Path, *, ignore: str = "") -> str | None:
    """script_id de un script YA guardado en `server_dir` con el mismo codigo (o None)."""
    if not server_dir.is_dir():
        return None
    target = normalized_hash(code)
    for path in [*server_dir.glob("*.py"), *server_dir.glob("*.js")]:
        if path.stem == ignore:
            continue
        try:
            if normalized_hash(path.read_text(encoding="utf-8", errors="replace")) == target:
                return path.stem
        except OSError:
            continue
    return None


def contract_header(script_id: str, description: str, lang: str, *, inputs: str = "", outputs: str = "",
                    dependencies: str = "", epsg: str = "dinamico") -> str:
    """Bloque de contrato (REGLA 2.2) con el comentario que corresponde al lenguaje."""
    mark = "//" if lang == "js" else "#"
    rule = mark + " " + "=" * 78
    desc = " ".join((description or "").split()) or script_id
    return "\n".join([
        rule,
        f"{mark} SCRIPT_ID: {script_id}",
        f"{mark} DESCRIPTION: {desc}",
        f"{mark} INPUTS: {inputs or '{}'}",
        f"{mark} OUTPUTS: {outputs or '{}'}",
        f"{mark} DEPENDENCIES: {dependencies or '[]'}",
        f"{mark} EPSG_TARGET: {epsg}",
        rule,
    ]) + "\n"


def persist_reusable(
    code: str, script_id: str, server: str, description: str, *, lang: str = "py",
    runtime_root: Path | None = None, register: bool = True,
) -> dict[str, Any]:
    """Guarda UN script reutilizable: sin duplicados, con contrato, en el cerebro y listo para el grafo.

    - Si ya existe uno con el mismo codigo (aunque otro nombre) NO escribe nada: devuelve `duplicate_of`.
    - Mismo `script_id` con codigo distinto: versiona el anterior en `_versions/`.
    - Deja su referencia en el cerebro (sin el codigo) para que AtlasGeo sepa que existe.
    """
    from atlasgeo_ai.tools import biblioteca

    lang = "js" if lang in ("js", "javascript") else "py"
    sid = re.sub(r"[^A-Za-z0-9_\-]", "_", script_id).strip("_") or "script"
    # `server` tambien se sanea: un valor con ".." o separadores no debe escribir fuera de la raiz.
    srv_dir = re.sub(r"[^A-Za-z0-9_\-]", "_", server or "").strip("_") or "misc"
    style = style_only_reason(code, sid, description)
    if style:
        return {"saved": False, "style_only": True, "script_id": sid, "hint": style}
    root = runtime_root or biblioteca.scripts_dir()
    if root is None:
        return {"saved": False, "script_id": sid, "error": biblioteca.NO_SCRIPTS_FOLDER}
    folder = root / srv_dir
    dup = find_duplicate(code, folder, ignore=sid)
    if dup:
        return {"saved": False, "duplicate_of": dup, "script_id": dup,
                "hint": f"Ya existe como '{dup}': reutilizalo (run_generated_script / list_generated_scripts)."}
    meta = parse_contract_header(code)
    text = code if meta.get("SCRIPT_ID") else contract_header(sid, description, lang) + code
    dest = folder / f"{sid}.{lang}"
    folder.mkdir(parents=True, exist_ok=True)
    if dest.is_file():
        try:                      # misma plantilla (solo cambian los parametros): no se reescribe ni se versiona
            if normalized_hash(dest.read_text(encoding="utf-8", errors="replace")) == normalized_hash(text):
                return {"saved": False, "unchanged": True, "script_id": sid, "path": str(dest)}
        except OSError:
            pass
    previous = archive_previous(dest, text)
    if dest.is_file() and previous is None:
        return {"saved": False, "unchanged": True, "script_id": sid, "path": str(dest)}
    dest.write_text(text, encoding="utf-8")
    out: dict[str, Any] = {"saved": True, "script_id": sid, "path": str(dest), "lang": lang}
    if previous is not None:
        out["replaced_version"] = str(previous)
    try:
        record_created(sid, server, replaced=previous is not None)
    except Exception:  # noqa: BLE001 - la metrica no debe impedir guardar
        pass
    if register:
        with contextlib.suppress(Exception):     # el cerebro es un indice: el script ya quedo guardado
            out["brain"] = remember(dest, server)
    return out


# ------------------------------------------------------------------ Uso (metrica)


def usage_path() -> Path:
    from atlasgeo_ai.paths import scripts_usage_path

    return scripts_usage_path()


def _load(path: Path, *, quarantine: bool = False) -> dict[str, Any]:
    """Lee el archivo de uso. Con `quarantine=True` (camino de escritura) un JSON corrupto se
    renombra a `.corrupt` en vez de resetearse a vacio y perderse al siguiente guardado."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        if quarantine:
            with contextlib.suppress(OSError):
                os.replace(path, path.with_name(path.name + ".corrupt"))
        return {"scripts": {}}
    except OSError:
        return {"scripts": {}}
    if not isinstance(data, dict):
        return {"scripts": {}}
    if not isinstance(data.get("scripts"), dict):
        data["scripts"] = {}
    return data


def _usage_key(scripts: dict[str, Any], script_id: str, server: str) -> str:
    """Clave del registro: el id a secas (compatible con lo ya guardado) salvo que ese id ya
    pertenezca a OTRO servidor; entonces `servidor/id`, para que no se colapsen."""
    prev = scripts.get(script_id)
    if prev is None or not server or not prev.get("server") or prev.get("server") == server:
        return script_id
    return f"{server}/{script_id}"


def _update(script_id: str, server: str, mutate) -> None:
    path = usage_path()
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        from atlasgeo_ai.brain.store import _file_lock  # lock entre procesos (gateway, WebUI, CLI)

        with _file_lock(path.with_name(path.name + ".lock")):
            data = _load(path, quarantine=True)
            scripts = data.setdefault("scripts", {})
            key = _usage_key(scripts, script_id, server)
            rec = scripts.setdefault(
                key, {"script_id": script_id, "server": server, "created": None, "runs": 0,
                      "failures": 0, "last_run": None, "versions": 0},
            )
            mutate(rec)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, path)


def record_created(script_id: str, server: str, *, replaced: bool = False) -> None:
    now = datetime.now().isoformat(timespec="seconds")

    def _m(rec: dict[str, Any]) -> None:
        rec["created"] = rec["created"] or now
        if replaced:
            rec["versions"] += 1

    _update(script_id, server, _m)


def record_run(script_id: str, server: str, *, success: bool) -> None:
    now = datetime.now().isoformat(timespec="seconds")

    def _m(rec: dict[str, Any]) -> None:
        rec["runs"] += 1
        rec["failures"] += 0 if success else 1
        rec["last_run"] = now

    _update(script_id, server, _m)


def learning_stats() -> dict[str, Any]:
    """Métrica del ciclo de aprendizaje: scripts creados, reutilizaciones y su ratio."""
    scripts = _load(usage_path()).get("scripts", {})
    # La reutilizacion se mide SOLO sobre scripts con `created` (un script sin fecha de creacion,
    # p. ej. del BASE, no cuenta: asi reuse_pct no puede superar 100).
    made = [r for r in scripts.values() if r.get("created")]
    created = len(made)
    runs = sum(int(r.get("runs", 0)) for r in scripts.values())
    made_runs = sum(int(r.get("runs", 0)) for r in made)
    reused = sum(1 for r in made if int(r.get("runs", 0)) >= 1)
    top = sorted(
        ({"script_id": v.get("script_id", k), "runs": v.get("runs", 0), "server": v.get("server")}
         for k, v in scripts.items()),
        key=lambda x: -x["runs"],
    )[:5]
    return {
        "scripts_created": created,
        "scripts_reused": reused,
        "total_runs": runs,
        "runs_per_script": round(made_runs / created, 2) if created else 0.0,
        "reuse_pct": round(100.0 * reused / created, 1) if created else 0.0,
        "top": [t for t in top if t["runs"]],
    }


# ------------------------------------------------------------------ Cerebro (referencias, sin codigo)


def _contract_names(value: str) -> tuple[str, ...]:
    """Nombres de un INPUTS/OUTPUTS del contrato (`{"dem": "str ruta"}`); vacio si no es un diccionario."""
    for parse in (json.loads, ast.literal_eval):
        with contextlib.suppress(ValueError, SyntaxError, TypeError):
            data = parse(value or "")
            if isinstance(data, dict):
                return tuple(str(k) for k in data)
    return ()


def brain_reference(path: Path, server: str) -> Reference:
    """El script como referencia del cerebro: su contrato y como ejecutarlo; el codigo queda en su archivo."""
    contract = _read_contract(path)
    sid = path.stem
    deps = contract.get("DEPENDENCIES", "")
    return Reference(
        server=server, ref=sid, kind="script",
        summary=contract.get("DESCRIPTION") or f"Script '{sid}' validado ({server})",
        run_with=f"run_generated_script(script_id='{sid}', server='{server}')",
        params=_contract_names(contract.get("INPUTS", "")), outputs=_contract_names(contract.get("OUTPUTS", "")),
        details=(("Dependencias", deps),) if deps else (), source=str(path))


def remember(path: Path, server: str) -> str:
    """Registra (o actualiza) la referencia del script guardado en la carpeta de scripts de la Biblioteca (<carpeta>/<server>/)."""
    return references.register(brain_reference(Path(path), server))


def _is_script_node(node: dict[str, Any]) -> bool:
    return node["meta"].get("kind") == "script"


def sync_brain(runtime_root: Path | None) -> dict[str, Any]:
    """Pone el cerebro al dia con la carpeta de scripts de la Biblioteca: registra los scripts y marca `missing` los borrados por fuera."""
    entries = [e for e in iter_scripts(runtime_root) if e["origin"] == "runtime"]
    for entry in entries:
        remember(Path(entry["path"]), entry["server"])
    servers = {e["server"] for e in entries} | {n["meta"]["server"] for n in references.nodes(
        kind="script", include_missing=True)}
    for server in sorted(servers):
        references.reconcile(server, [e["script_id"] for e in entries if e["server"] == server], where=_is_script_node)
    return {"scripts": len(entries)}
