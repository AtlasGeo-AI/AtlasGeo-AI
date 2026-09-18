# ==============================================================================
# SCRIPT_ID: brain_external
# DESCRIPTION: Fuentes de notas EXTERNAS opcionales (p. ej. la boveda de Obsidian
#   del usuario). El usuario conecta una carpeta de apuntes .md y Atlas puede
#   CONSULTARLA (buscar y leer) — nunca la escribe ni la copia al cerebro. Sin
#   conectar nada, Atlas no depende de Obsidian. Busqueda lexica en caliente
#   (mismo ranking que el cerebro) con cache por mtime.
# INPUTS: {"path": "carpeta de notas .md", "query": "str"}
# OUTPUTS: {"list[dict]": "resultados con id external:<carpeta>/<ruta>, titulo, extracto, score"}
# DEPENDENCIES: [tools.config_store, brain.store]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from atlas_ai.brain.store import tokens

CONFIG_KEY = "external_notes"
MAX_FILES = 5000
MAX_BYTES = 400_000
_SKIP = {".obsidian", ".trash", ".git", "node_modules"}
_cache: dict[str, tuple[float, str, str]] = {}      # ruta -> (mtime, titulo, texto)


def _cfg():
    from atlas_ai.tools.config_store import AtlasConfig

    return AtlasConfig()


def connected() -> list[str]:
    return list(_cfg().load().get(CONFIG_KEY, []))


def connect(path: str) -> dict[str, Any]:
    p = Path(path).expanduser()
    if not p.is_dir():
        return {"estado": "no_existe", "path": str(p)}
    if not any(True for _ in p.rglob("*.md")):
        return {"estado": "sin_notas", "path": str(p), "aviso": "la carpeta no contiene archivos .md"}
    cfg = _cfg()
    data = cfg.load()
    lst = list(data.get(CONFIG_KEY, []))
    resolved = str(p.resolve())
    if resolved not in lst:
        lst.append(resolved)
    data[CONFIG_KEY] = lst
    cfg.save(data)
    return {"estado": "conectada", "path": resolved, "notas": sum(1 for _ in _iter_md(Path(resolved)))}


def disconnect(path: str) -> dict[str, Any]:
    cfg = _cfg()
    data = cfg.load()
    resolved = str(Path(path).expanduser().resolve())
    lst = [p for p in data.get(CONFIG_KEY, []) if p != resolved]
    if len(lst) == len(data.get(CONFIG_KEY, [])):
        return {"estado": "no_conectada", "path": resolved}
    data[CONFIG_KEY] = lst
    cfg.save(data)
    return {"estado": "desconectada", "path": resolved}


def _iter_md(root: Path):
    n = 0
    for p in root.rglob("*.md"):
        if any(part in _SKIP for part in p.relative_to(root).parts):
            continue
        n += 1
        if n > MAX_FILES:
            return
        yield p


def _key(root: Path) -> str:
    return hashlib.sha1(str(root).encode("utf-8")).hexdigest()[:8]


def _load(path: Path) -> tuple[str, str] | None:
    try:
        st = path.stat()
        if st.st_size > MAX_BYTES:
            return None
        hit = _cache.get(str(path))
        if hit and hit[0] == st.st_mtime:
            return hit[1], hit[2]
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    title = next((ln[2:].strip() for ln in text.splitlines() if ln.startswith("# ")), path.stem)
    _cache[str(path)] = (st.st_mtime, title, text)
    return title, text


def search_external(query: str, *, limit: int = 10, roots: list[str] | None = None) -> list[dict[str, Any]]:
    q = tokens(query)
    if not q:
        return []
    out: list[dict[str, Any]] = []
    for r in roots if roots is not None else connected():
        root = Path(r)
        if not root.is_dir():
            continue
        for p in _iter_md(root):
            loaded = _load(p)
            if not loaded:
                continue
            title, text = loaded
            t_title, t_body, t_name = tokens(title), tokens(text), tokens(p.stem)
            score = sum(5 * t_title.count(t) + 2 * t_name.count(t) + min(t_body.count(t), 10) for t in q)
            if not score:
                continue
            first = next((ln.strip() for ln in text.splitlines() if ln.strip() and not ln.startswith(("#", "---"))), "")
            out.append({
                "id": f"external:{_key(root)}/{p.relative_to(root).as_posix()}", "type": "external", "layer": "external",
                "title": title, "summary": first[:200], "score": score, "path": str(p),
            })
    out.sort(key=lambda n: -n["score"])
    return out[:limit]


def read_external(node_id: str) -> dict[str, Any] | None:
    """Lee una nota externa por su id (solo dentro de las carpetas conectadas)."""
    if not node_id.startswith("external:"):
        return None
    key, _, rel = node_id[len("external:"):].partition("/")
    for r in connected():
        root = Path(r)
        if _key(root) != key:
            continue
        target = (root / rel).resolve()
        try:
            target.relative_to(root.resolve())
        except ValueError:
            return None
        loaded = _load(target) if target.is_file() else None
        if loaded:
            return {"id": node_id, "type": "external", "layer": "external", "title": loaded[0],
                    "body": loaded[1], "summary": "", "tags": [], "uses": 0, "updated": ""}
    return None
