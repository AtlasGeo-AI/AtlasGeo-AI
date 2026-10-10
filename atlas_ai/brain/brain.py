# ==============================================================================
# SCRIPT_ID: brain_facade
# DESCRIPTION: Fachada del cerebro propio de Atlas. Dos capas sobre GraphStore:
#   - BASE: conocimiento del desarrollador, viaja con el paquete
#     (atlas_ai/brain_base/). Solo lectura en produccion; el LLM la consulta
#     pero la WebUI NO la dibuja.
#   - APRENDIZAJE: lo que Atlas aprende en el equipo del usuario
#     (~/.atlasai/brain_learning/graph/). Es el que la WebUI muestra en 3D
#     creciendo en tiempo real.
#   La capa de escritura depende del modo (development -> BASE, production ->
#   APRENDIZAJE). Reemplaza a Obsidian como almacen de memoria: scripts,
#   lecciones, errores, documentos y jobs son nodos enlazados del grafo.
# INPUTS: {"tipo/titulo/cuerpo": "nodos", "src/dst/rel": "aristas"}
# OUTPUTS: {"nodos": "dict", "search": "resultados con capa y score"}
# DEPENDENCIES: [brain.store, paths, tools.knowledge (modo)]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import time
import os
from pathlib import Path
from typing import Any, Iterable

from atlas_ai.brain.store import GraphStore, slugify


ENV_BRAIN_BASE = "ATLAS_AI_BRAIN_BASE"


def base_root() -> Path:
    """Raiz del grafo BASE. `ATLAS_AI_BRAIN_BASE` la redirige (los tests usan una copia temporal
    para no ensuciar el cerebro versionado del repo)."""
    override = os.environ.get(ENV_BRAIN_BASE, "").strip()
    if override:
        return Path(override)
    return Path(__file__).resolve().parent.parent / "brain_base"


def learning_root() -> Path:
    from atlas_ai.paths import user_home

    return user_home() / "brain_learning" / "graph"


def _mode() -> str:
    try:
        from atlas_ai.tools.knowledge import get_mode

        return get_mode()
    except Exception:  # noqa: BLE001
        return "production"


class Brain:
    """Cerebro = capa BASE + capa APRENDIZAJE (+ notas externas opcionales, ver external.py)."""

    def __init__(
        self,
        *,
        learning: GraphStore | None = None,
        base: GraphStore | None = None,
        mode: str | None = None,
    ) -> None:
        self.mode = mode or _mode()
        self.learning = learning or GraphStore(learning_root(), "learning", writable=True)
        # BASE solo es escribible en desarrollo (el desarrollador la entrena).
        self.base = base or GraphStore(base_root(), "base", writable=(self.mode == "development"))

    # ------------------------------------------------------------- capas

    @property
    def write_store(self) -> GraphStore:
        return self.base if self.mode == "development" else self.learning

    def layer(self, name: str) -> GraphStore:
        return self.base if name == "base" else self.learning

    # ------------------------------------------------------------- escritura

    def add(self, type: str, title: str, **kw: Any) -> dict[str, Any]:
        layer = kw.pop("layer", None)
        store = self.layer(layer) if layer else self.write_store
        return store.upsert_node(type=type, title=title, **kw)

    def link(self, src: str, dst: str, rel: str, *, weight: float = 1.0, layer: str | None = None) -> dict[str, Any]:
        store = self.layer(layer) if layer else self.write_store
        return store.add_edge(src, dst, rel, weight=weight)

    def _ensure(self, node_id: str, type: str, title: str) -> str:
        """Garantiza que exista un nodo destino (p. ej. el MCP de un script) y devuelve su id."""
        store = self.write_store
        if store.get_node(node_id) is None:
            store.upsert_node(type=type, title=title, node_id=node_id)
        return node_id

    def note(
        self, title: str, body: str, *, tags: Iterable[str] = (), links: Iterable[str] = (),
        type: str = "lesson", source: str = "",
    ) -> dict[str, Any]:
        """Una leccion/idea explicita (lo que antes iba a AtlasAI/Memoria/)."""
        node = self.add(type, title, body=body, summary=body.strip().splitlines()[0][:300] if body.strip() else "",
                        tags=tags, source=source)
        for target in links:
            if self.write_store.get_node(target) is not None and target != node["id"]:
                self.link(node["id"], target, "related")
        return node

    def learn_script(
        self, script_id: str, server: str, *, description: str = "", inputs: str = "", outputs: str = "",
        dependencies: str = "", code: str = "", path: str = "", similar: Iterable[str] = (),
    ) -> dict[str, Any]:
        body = f"{description}\n\n**Entradas:** {inputs}\n**Salidas:** {outputs}\n**Dependencias:** {dependencies}\n"
        if code:
            body += f"\n```python\n{code.rstrip()}\n```\n"
        node = self.add(
            "script", script_id, node_id=f"script:{slugify(script_id)}", summary=description, body=body,
            tags=[server, "script"], source=path, meta={"server": server, "path": path},
        )
        mcp = self._ensure(f"mcp:{slugify(server)}", "mcp", server)
        self.link(node["id"], mcp, "part_of")
        for other in similar:
            oid = f"script:{slugify(other)}"
            if oid != node["id"] and self.write_store.get_node(oid) is not None:
                self.link(node["id"], oid, "similar_to")
        return node

    def script_used(self, script_id: str) -> dict[str, Any] | None:
        """Un script se reutilizo: sube su contador (el nodo crece/late en la vista)."""
        return self.write_store.touch(f"script:{slugify(script_id)}")

    def record_execution(
        self, task: str, status: str, summary: str, *, sources: Iterable[str] = (), params: dict[str, Any] | None = None,
        script: str | None = None, duration_seconds: float | None = None, tags: Iterable[str] = (),
        memory_note: str | None = None, script_id: str | None = None,
    ) -> dict[str, Any]:
        """Linaje de una tarea (antes AtlasAI/Logs/) como nodo `job`; su leccion, como nodo `lesson`."""
        stamp = time.strftime("%Y%m%d_%H%M%S")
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
            "job", task, node_id=f"job:{stamp}_{slugify(task)[:40]}", summary=summary, body="\n".join(lines),
            tags=[status, *tags], meta={"status": status, "duration_s": duration_seconds},
        )
        if script_id and self.write_store.get_node(f"script:{slugify(script_id)}"):
            self.link(job["id"], f"script:{slugify(script_id)}", "uses")
        if status == "error":
            err = self.add("error", f"Fallo: {task}", body=summary, tags=["error", *tags])
            self.link(err["id"], job["id"], "learned_from")
        if memory_note:
            les = self.note(f"Lección: {task}", memory_note, tags=tags)
            self.link(les["id"], job["id"], "learned_from")
        return job

    def record_document(
        self, name: str, content: str, *, source: str = "", sections: list[tuple[str, str]] | None = None,
        type: str = "doc",
    ) -> dict[str, Any]:
        doc = self.add(type, name, node_id=f"{type}:{slugify(name)}", summary=content.strip().splitlines()[0][:300] if content.strip() else "",
                       body=content, tags=["documento"], source=source)
        for title, body in (sections or [])[:40]:
            sec = self.add("note", f"{name} · {title}", body=body, tags=["seccion", slugify(name)])
            self.link(sec["id"], doc["id"], "part_of")
        return doc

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
        return {"mode": self.mode, "write_layer": self.write_store.layer,
                "learning": self.learning.stats(), "base": self.base.stats()}


def get_brain() -> Brain:
    """Cerebro del perfil actual (se resuelve en cada llamada: respeta ATLAS_AI_HOME y el modo)."""
    return Brain()
