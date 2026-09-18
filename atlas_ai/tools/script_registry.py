# ==============================================================================
# SCRIPT_ID: tools_script_registry
# DESCRIPTION: Registro unificado de scripts reutilizables (F5). Une los scripts
#   del runtime (~/.atlasai/generated_scripts/<servidor>/), del cerebro de
#   APRENDIZAJE y del cerebro BASE (el que el desarrollador entrena y se
#   distribuye), con su contrato (descripcion/entradas/salidas). Permite
#   buscarlos, detectar duplicados al guardar, versionar al reemplazar y medir el
#   uso (scripts creados vs reutilizados): la metrica del ciclo de aprendizaje.
# INPUTS: {"runtime_root": "Path generated_scripts", "script_id": "str"}
# OUTPUTS: {"list[dict]": "scripts con path/origen/contrato", "stats": "dict de uso"}
# DEPENDENCIES: [executor.sandbox.parse_contract_header, tools.knowledge, paths]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import re
import shutil
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from atlas_ai.executor.sandbox import parse_contract_header

_ORIGIN_PRIORITY = {"runtime": 0, "learning": 1, "base": 2}
_lock = threading.Lock()


def brain_script_dirs() -> list[tuple[str, Path]]:
    """Carpetas con copias .py de scripts en cada cerebro: [(origen, ruta)]."""
    from atlas_ai.tools import knowledge

    out: list[tuple[str, Path]] = []
    for brain in ("learning", "base"):
        try:
            out.append((brain, Path(knowledge._brain_scripts_dir(brain))))  # noqa: SLF001
        except Exception:  # noqa: BLE001 - un cerebro sin inicializar no debe romper el catálogo
            continue
    return out


def _read_contract(path: Path) -> dict[str, str]:
    try:
        return parse_contract_header(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return {}


def iter_scripts(runtime_root: Path, *, server: str | None = None) -> list[dict[str, Any]]:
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

    root = Path(runtime_root)
    if root.is_dir():
        for sub in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("_")):
            if server and sub.name != server:
                continue
            for path in sorted(sub.glob("*.py")):
                _add("runtime", sub.name, path)
    if server is None:
        for origin, folder in brain_script_dirs():
            if folder.is_dir():
                for path in sorted(folder.glob("*.py")):
                    _add(origin, "brain", path)
    return list(found.values())


def find_script(script_id: str, runtime_root: Path, server: str | None = None) -> dict[str, Any] | None:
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
    script_id: str, description: str, runtime_root: Path, *, threshold: float = 0.5, limit: int = 3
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
    target = versions / f"{dest.stem}.{datetime.now():%Y%m%d_%H%M%S}.py"
    shutil.copy2(dest, target)
    return target


# ------------------------------------------------------------------ Uso (metrica)


def usage_path() -> Path:
    from atlas_ai.paths import user_home

    return user_home() / "brain_learning" / "scripts" / "_uso_scripts.json"


def _load(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"scripts": {}}
    except (OSError, json.JSONDecodeError):
        return {"scripts": {}}


def _update(script_id: str, server: str, mutate) -> None:
    path = usage_path()
    with _lock:
        data = _load(path)
        rec = data.setdefault("scripts", {}).setdefault(
            script_id, {"server": server, "created": None, "runs": 0, "failures": 0,
                        "last_run": None, "versions": 0},
        )
        mutate(rec)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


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
    created = sum(1 for r in scripts.values() if r.get("created"))
    runs = sum(int(r.get("runs", 0)) for r in scripts.values())
    reused = sum(1 for r in scripts.values() if int(r.get("runs", 0)) >= 1)
    top = sorted(
        ({"script_id": k, "runs": v.get("runs", 0), "server": v.get("server")} for k, v in scripts.items()),
        key=lambda x: -x["runs"],
    )[:5]
    return {
        "scripts_created": created,
        "scripts_reused": reused,
        "total_runs": runs,
        "runs_per_script": round(runs / created, 2) if created else 0.0,
        "reuse_pct": round(100.0 * reused / created, 1) if created else 0.0,
        "top": [t for t in top if t["runs"]],
    }
