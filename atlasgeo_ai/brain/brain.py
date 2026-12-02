# ==============================================================================
# SCRIPT_ID: brain_facade
# DESCRIPTION: Fachada del cerebro propio de AtlasGeo. Dos capas sobre GraphStore:
#   - BASE: conocimiento del desarrollador, viaja con el paquete
#     (atlasgeo_ai/brain_base/). Solo lectura en una instalacion del paquete; el LLM la consulta
#     pero la WebUI NO la dibuja.
#   - APRENDIZAJE: lo que AtlasGeo aprende en el equipo del usuario
#     (~/.atlasgeo/brain_learning/graph/). Es el que la WebUI muestra en 3D
#     creciendo en tiempo real.
#   Lo aprendido se escribe SIEMPRE en APRENDIZAJE; el BASE solo guarda skills y
#   documentos (y solo desde un checkout del repo, de forma explicita). Reemplaza a Obsidian como almacen de memoria: scripts,
#   lecciones, errores, documentos y jobs son nodos enlazados del grafo.
# INPUTS: {"tipo/titulo/cuerpo": "nodos", "src/dst/rel": "aristas"}
# OUTPUTS: {"nodos": "dict", "search": "resultados con capa y score"}
# DEPENDENCIES: [brain.store, paths, tools.knowledge (modo)]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any, Iterable

from atlasgeo_ai.brain.store import MAX_BODY, GraphStore, slugify


ENV_BRAIN_BASE = "ATLASGEO_BRAIN_BASE"
MAX_HISTORY = 20
MAX_SECTIONS = 500         # secciones por documento (antes 40, y en silencio)


def base_root() -> Path:
    """Raiz del grafo BASE. `ATLASGEO_BRAIN_BASE` la redirige (los tests usan una copia temporal
    para no ensuciar el cerebro versionado del repo)."""
    override = os.environ.get(ENV_BRAIN_BASE, "").strip()
    if override:
        return Path(override)
    return Path(__file__).resolve().parent.parent / "brain_base"


def learning_root() -> Path:
    from atlasgeo_ai.paths import user_home

    return user_home() / "brain_learning" / "graph"


def _base_writable() -> bool:
    try:
        from atlasgeo_ai.tools.knowledge import base_writable

        return base_writable()
    except Exception:  # noqa: BLE001
        return False


# El cerebro BASE solo guarda conocimiento de SKILLS y DOCUMENTOS (y sus conceptos/secciones). Lecciones, errores,
# jobs, scripts y notas de uso van SIEMPRE a APRENDIZAJE, tambien en modo desarrollo.
BASE_TYPES = frozenset({"skill", "concept", "doc", "note"})


class Brain:
    """Cerebro = capa BASE (skills y documentos) + capa APRENDIZAJE (todo lo demas)."""

    def __init__(
        self,
        *,
        learning: GraphStore | None = None,
        base: GraphStore | None = None,
        base_writable: bool | None = None,
    ) -> None:
        self.learning = learning or GraphStore(learning_root(), "learning", writable=True)
        # El BASE solo es escribible desde un checkout del código y solo con skills y documentos (ver BASE_TYPES).
        writable = _base_writable() if base_writable is None else base_writable
        self.base = base or GraphStore(base_root(), "base", writable=writable)

    # ------------------------------------------------------------- capas

    @property
    def write_store(self) -> GraphStore:
        """Capa de escritura por defecto: SIEMPRE aprendizaje (el BASE solo se escribe pidiendolo con layer='base')."""
        return self.learning

    def layer(self, name: str) -> GraphStore:
        return self.base if name == "base" else self.learning

    # ------------------------------------------------------------- escritura

    def add(self, type: str, title: str, **kw: Any) -> dict[str, Any]:
        layer = kw.pop("layer", None)
        store = self.layer(layer) if layer else self.write_store
        if store is self.base and type not in BASE_TYPES:
            raise PermissionError(
                f"el cerebro BASE solo guarda skills y documentos; '{type}' va al cerebro de aprendizaje"
            )
        return store.upsert_node(type=type, title=title, **kw)

    def link(
        self, src: str, dst: str, rel: str, *, weight: float = 1.0, layer: str | None = None,
        accumulate: bool = True,
    ) -> dict[str, Any]:
        """`accumulate=False` fija el peso (sincronizaciones idempotentes: no infla la arista)."""
        store = self.layer(layer) if layer else self.write_store
        return store.add_edge(src, dst, rel, weight=weight, accumulate=accumulate)

    def _history_meta(self, node_id: str, summary: str, status: str = "") -> dict[str, Any]:
        """Historial acumulado de un nodo recurrente (leccion/error por tarea): cada repeticion se SUMA
        en meta en vez de pisar a la anterior. Conserva las ultimas MAX_HISTORY."""
        prev = self.write_store.get_node(node_id)
        old = (prev or {}).get("meta", {}) or {}
        hist = list(old.get("history") or [])
        hist.append({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "status": status, "summary": summary[:300]})
        return {"history": hist[-MAX_HISTORY:], "occurrences": int(old.get("occurrences", 0)) + 1}

    def _ensure(self, node_id: str, type: str, title: str) -> str:
        """Garantiza que exista un nodo destino (p. ej. el MCP de un script) y devuelve su id."""
        store = self.write_store
        if store.get_node(node_id) is None:
            store.upsert_node(type=type, title=title, node_id=node_id)
        return node_id

    def note(
        self, title: str, body: str, *, tags: Iterable[str] = (), links: Iterable[str] = (),
        type: str = "lesson", source: str = "", meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Una leccion/idea explicita (lo que antes iba a AtlasGeo AI/Memoria/)."""
        node = self.add(type, title, body=body, summary=body.strip().splitlines()[0][:300] if body.strip() else "",
                        tags=tags, source=source, meta=meta)
        for target in links:
            if self.write_store.get_node(target) is not None and target != node["id"]:
                self.link(node["id"], target, "related", accumulate=False)
        return node

    def learn_script(
        self, script_id: str, server: str, *, description: str = "", inputs: str = "", outputs: str = "",
        dependencies: str = "", code: str = "", path: str = "", similar: Iterable[str] = (), tool_id: str = "",
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Script o tool aprendida. Con `tool_id` es una tool del toolbox AtlasGeo-AI de su programa: el nodo guarda
        como ejecutarla (`tool_id`), no su codigo, que vive en el toolbox. `meta`: datos extra del nodo."""
        body = f"{description}\n\n**Entradas:** {inputs}\n**Salidas:** {outputs}\n**Dependencias:** {dependencies}\n"
        if tool_id:
            body += f"**Tool:** `{tool_id}` (toolbox AtlasGeo-AI de {server})\n"
        if code:
            body += f"\n```python\n{code.rstrip()}\n```\n"
        node = self.add(
            "script", script_id, node_id=f"script:{slugify(script_id)}", summary=description, body=body,
            tags=[server, "tool" if tool_id else "script"], source=path,
            meta={"server": server, "path": path, **({"tool_id": tool_id} if tool_id else {}), **(meta or {})},
        )
        mcp = self._ensure(f"mcp:{slugify(server)}", "mcp", server)
        self.link(node["id"], mcp, "part_of", accumulate=False)
        for other in similar:
            oid = f"script:{slugify(other)}"
            if oid != node["id"] and self.write_store.get_node(oid) is not None:
                self.link(node["id"], oid, "similar_to", accumulate=False)
        return node

    def script_used(self, script_id: str) -> dict[str, Any] | None:
        """Un script se reutilizo: sube su contador (el nodo crece/late en la vista)."""
        return self.write_store.touch(f"script:{slugify(script_id)}")

    def record_execution(
        self, task: str, status: str, summary: str, *, sources: Iterable[str] = (), params: dict[str, Any] | None = None,
        script: str | None = None, duration_seconds: float | None = None, tags: Iterable[str] = (),
        memory_note: str | None = None, script_id: str | None = None,
    ) -> dict[str, Any]:
        """Linaje de una tarea (antes AtlasGeo AI/Logs/) como nodo `job`; su leccion, como nodo `lesson`."""
        stamp = time.strftime("%Y%m%d_%H%M%S")
        job_id = f"job:{stamp}_{slugify(task)[:40]}"
        # Dos ejecuciones de la misma tarea en el mismo segundo no deben pisarse.
        n_dup = 1
        while self.write_store.get_node(job_id) is not None:
            n_dup += 1
            job_id = f"job:{stamp}_{slugify(task)[:40]}_{n_dup}"
        lines = [f"**Estado:** {status}", "", summary, ""]
        if sources:
            lines += ["**Fuentes:**", *[f"- {s}" for s in sources], ""]
        if params:
            lines += ["**Parámetros:**", *[f"- {k}: {v}" for k, v in params.items()], ""]
        if duration_seconds is not None:
            lines.append(f"**Duración:** {duration_seconds:.2f} s")
        if script:
            lines += ["", "```", script.rstrip(), "```"]
        job = self.add(
            "job", task, node_id=job_id, summary=summary, body="\n".join(lines),
            tags=[status, *tags], meta={"status": status, "duration_s": duration_seconds},
        )
        if script_id and self.write_store.get_node(f"script:{slugify(script_id)}"):
            self.link(job["id"], f"script:{slugify(script_id)}", "uses", accumulate=False)
        if status == "error":
            err_title = f"Fallo: {task}"
            err_meta = self._history_meta(f"error:{slugify(err_title)}", summary, status)
            err = self.add("error", err_title, body=summary, tags=["error", *tags], meta=err_meta)
            self.link(err["id"], job["id"], "learned_from", accumulate=False)
        if memory_note:
            les_title = f"Lección: {task}"
            les_meta = self._history_meta(f"lesson:{slugify(les_title)}", memory_note, status)
            les = self.note(les_title, memory_note, tags=tags, meta=les_meta)
            self.link(les["id"], job["id"], "learned_from", accumulate=False)
        return job

    def record_document(
        self, name: str, content: str, *, source: str = "", sections: list[tuple[str, str]] | None = None,
        type: str = "doc", layer: str | None = None,
    ) -> dict[str, Any]:
        """Guarda un documento como nodo. Si supera `MAX_BODY` NO se trunca en silencio: se trocea en
        nodos `note` encadenados (`related`) y enlazados al documento (`part_of`).

        El dict devuelto es el nodo mas `truncated` (True = el cuerpo se troceo), `parts`, `section_ids`
        y `sections_dropped` (secciones por encima de `MAX_SECTIONS`)."""
        parts = _chunks(content, MAX_BODY)
        meta = {"parts": len(parts)} if len(parts) > 1 else None
        doc = self.add(type, name, node_id=f"{type}:{slugify(name)}",
                       summary=content.strip().splitlines()[0][:300] if content.strip() else "",
                       body=parts[0], tags=["documento"], source=source, meta=meta, layer=layer)
        prev = doc["id"]
        for i, chunk in enumerate(parts[1:], start=2):
            part = self.add("note", f"{name} · parte {i}", node_id=f"note:{slugify(name)}_parte_{i}",
                            body=chunk, tags=["parte", slugify(name)], layer=layer)
            self.link(part["id"], doc["id"], "part_of", accumulate=False, layer=layer)
            self.link(prev, part["id"], "related", accumulate=False, layer=layer)
            prev = part["id"]
        section_ids: list[str] = []
        all_sections = list(sections or [])
        for title, body in all_sections[:MAX_SECTIONS]:
            sec = self.add("note", f"{name} · {title}", body=body, tags=["seccion", slugify(name)], layer=layer)
            self.link(sec["id"], doc["id"], "part_of", accumulate=False, layer=layer)
            section_ids.append(sec["id"])
        return {**doc, "truncated": len(parts) > 1, "parts": len(parts), "section_ids": section_ids,
                "sections_dropped": max(0, len(all_sections) - MAX_SECTIONS)}

    # ------------------------------------------------------------- lectura

    def search(
        self, query: str, *, layers: Iterable[str] = ("learning", "base"), limit: int = 10, types: Iterable[str] | None = None,
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for name in layers:
            out.extend(self.layer(name).search(query, limit=limit, types=types))
        out.sort(key=lambda n: -n["score"])
        return out[:limit]

    def recent(self, *, limit: int = 10, layers: Iterable[str] = ("learning", "base")) -> list[dict[str, Any]]:
        nodes = [n for name in layers for n in self.layer(name).nodes()]
        nodes.sort(key=lambda n: -int(n.get("seq", 0)))
        return nodes[:limit]

    def stats(self) -> dict[str, Any]:
        return {"base_writable": self.base.writable, "write_layer": self.write_store.layer,
                "learning": self.learning.stats(), "base": self.base.stats()}


def _chunks(text: str, size: int) -> list[str]:
    """Parte `text` en trozos de a lo sumo `size` caracteres, preferiblemente en salto de linea."""
    if len(text) <= size:
        return [text]
    out: list[str] = []
    i = 0
    while i < len(text):
        j = min(i + size, len(text))
        if j < len(text):
            k = text.rfind("\n", i + size // 2, j)
            if k > i:
                j = k + 1
        out.append(text[i:j])
        i = j
    return out


_BRAIN_CACHE: dict[tuple[str, str, str], Brain] = {}
_BRAIN_CACHE_MAX = 8
_BRAIN_LOCK = threading.Lock()


def get_brain() -> Brain:
    """Cerebro del perfil actual.

    Se cachea por (carpeta del grafo de aprendizaje, carpeta BASE, modo): evita crear dos GraphStore y
    releer el grafo entero en cada llamada; los stores se ponen al dia solos con `refresh()` incremental.
    Si cambian ATLASGEO_HOME o ATLASGEO_BRAIN_BASE, la clave cambia y se construye otro."""
    writable = _base_writable()
    key = (str(learning_root()), str(base_root()), writable)
    with _BRAIN_LOCK:
        brain = _BRAIN_CACHE.get(key)
        if brain is None:
            if len(_BRAIN_CACHE) >= _BRAIN_CACHE_MAX:
                _BRAIN_CACHE.clear()
            brain = _BRAIN_CACHE[key] = Brain(base_writable=writable)
        return brain


def clear_brain_cache() -> None:
    """Olvida los cerebros cacheados (tests, o tras reemplazar el grafo por fuera)."""
    with _BRAIN_LOCK:
        _BRAIN_CACHE.clear()
