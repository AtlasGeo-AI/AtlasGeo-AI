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
MAX_SECTIONS = 500


def base_root() -> Path:
    """Raiz del grafo BASE. `ATLASGEO_BRAIN_BASE` la redirige (los tests usan una copia temporal
    para no ensuciar el cerebro versionado del repo)."""
    override = os.environ.get(ENV_BRAIN_BASE, "").strip()
    if override:
        return Path(override)
    return Path(__file__).resolve().parent.parent / "brain_base"


def learning_root() -> Path:
    from atlasgeo_ai.paths import brain_graph_dir

    return brain_graph_dir()


def _base_writable() -> bool:
    try:
        from atlasgeo_ai.tools.knowledge import base_writable

        return base_writable()
    except Exception:  # noqa: BLE001
        return False


# El cerebro BASE solo guarda conocimiento de SKILLS y DOCUMENTOS (y sus conceptos/secciones). Lecciones, errores,
# jobs, scripts y notas de uso van SIEMPRE a APRENDIZAJE, tambien en modo desarrollo.
BASE_TYPES = frozenset({"skill", "concept", "doc", "note"})
REFERENCE_TYPES = ("script", "workflow", "native")   # nodos de lo que se ejecuta (references.py)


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
        """`accumulate=False` fija el peso (sincronizaciones idempotentes: no infla la arista).

        Los dos nodos deben existir: en la capa de la arista o, para una arista de APRENDIZAJE, tambien en el BASE
        (lo aprendido puede apuntar a una skill o un documento de fabrica). Una arista del BASE solo une nodos del
        BASE: al publicarlo no puede quedar apuntando a datos del usuario. ValueError si falta alguno."""
        store = self.layer(layer) if layer else self.write_store
        missing = [n for n in (src, dst) if not self._linkable(store, n)]
        if missing:
            raise ValueError(f"no se puede enlazar en la capa '{store.layer}': no existe {', '.join(missing)}")
        return store.add_edge(src, dst, rel, weight=weight, accumulate=accumulate)

    def _linkable(self, store: GraphStore, node_id: str) -> bool:
        if store.get_node(node_id) is not None:
            return True
        return store is not self.base and self.base.get_node(node_id) is not None

    def _history_meta(self, node_id: str, summary: str, status: str = "") -> dict[str, Any]:
        """Historial de un nodo recurrente (leccion/error por tarea): cada repeticion se agrega en meta en vez de
        pisar a la anterior. Conserva las ultimas MAX_HISTORY."""
        prev = self.write_store.get_node(node_id)
        old = (prev or {}).get("meta", {}) or {}
        hist = list(old.get("history") or [])
        hist.append({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "status": status, "summary": summary[:300]})
        return {"history": hist[-MAX_HISTORY:]}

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

    def reusable_id(self, ref: str) -> str | None:
        """Id del nodo de un reutilizable (tool, script, analisis, workflow o nativo) por su nombre o ruta."""
        for type_ in REFERENCE_TYPES:
            for node in self.write_store.nodes(type=type_):
                if (node.get("meta") or {}).get("ref") == ref:
                    return node["id"]
        return None

    def subject_id(self, about: str | None) -> str | None:
        """Nodo del que trata una leccion o un error: su id, un reutilizable (tool, script, analisis o workflow, por
        su nombre o ruta) o un programa (`gee`, `qgis`...) ya presente en el cerebro; None si no hay ninguno."""
        if not about:
            return None
        if self.write_store.get_node(about) is not None:
            return about
        program = f"mcp:{slugify(about)}"
        return self.reusable_id(about) or (program if self.write_store.get_node(program) is not None else None)

    def learn(self, type: str, title: str, text: str, *, about: str | None = None, tags: Iterable[str] = (),
              status: str = "", resolves: str | None = None) -> dict[str, Any]:
        """Un error o una leccion, conectado a lo que trata (`about`) y, si es la leccion de un error, a ese error.
        El mismo titulo se repite en el mismo nodo: su historial guarda cada vez."""
        node_id = f"{type}:{slugify(title)}"
        node = self.add(type, title, node_id=node_id, body=text, summary=text.strip().splitlines()[0][:300],
                        tags=[type, *tags] if type == "error" else list(tags),
                        meta=self._history_meta(node_id, text, status))
        for target in (self.subject_id(about), resolves):
            if target and target != node["id"]:
                self.link(node["id"], target, "learned_from", accumulate=False)
        return node

    def record_execution(
        self, task: str, status: str, summary: str, *, sources: Iterable[str] = (), params: dict[str, Any] | None = None,
        script: str | None = None, duration_seconds: float | None = None, tags: Iterable[str] = (),
        memory_note: str | None = None, script_id: str | None = None, server: str | None = None,
    ) -> dict[str, Any] | None:
        """Una tarea terminada: su linaje va al registro (bitacora, fuera del grafo); al cerebro solo lo que se
        aprendio: el error (si fallo) y la leccion, conectados a lo que tratan (`script_id`: tool, script, analisis,
        workflow o programa; si no esta en el cerebro, su programa `server`). Devuelve la leccion, o el error, o
        None si no hubo nada que aprender."""
        from atlasgeo_ai.brain import lineage

        lineage.record(task, status, server=server or "", summary=summary, sources=sources, params=params,
                       script=script, duration_s=duration_seconds, error=summary if status == "error" else None)
        about = self.subject_id(script_id) or self.subject_id(server)
        error = self.learn("error", f"Fallo: {task}", summary, about=about, tags=tags,
                           status=status) if status == "error" else None
        lesson = self.learn("lesson", f"Lección: {task}", memory_note, about=about, tags=tags, status=status,
                            resolves=error["id"] if error else None) if memory_note else None
        return lesson or error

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
