"""Servicio de conocimiento del gateway: lo que el gateway, el JobOrchestrator y la ingesta guardan y leen del cerebro.

Cada llamada agrega nodos y aristas en vivo al grafo; no escribe archivos sueltos."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from atlasgeo_ai.brain import brain as _brain_mod
from atlasgeo_ai.brain.brain import Brain
from atlasgeo_ai.brain.markdown import split_markdown


class KnowledgeService:
    """Escribe y lee el conocimiento del gateway en el cerebro: linaje y lecciones, documentos y lo reciente."""

    def __init__(self, logger: Any = None, brain: Brain | None = None) -> None:
        self.logger = logger
        self._brain = brain

    @property
    def brain(self) -> Brain:
        # Se resuelve en cada uso: respeta el modo actual y el perfil (ATLASGEO_HOME).
        return self._brain or _brain_mod.get_brain()

    def _log(self, msg: str) -> None:
        if self.logger is not None:
            self.logger.info(msg)

    # ------------------------------------------------------------ estructura

    def ensure_structure(self) -> dict[str, Any]:
        b = self.brain
        b.learning.root.mkdir(parents=True, exist_ok=True)
        return {"estado": "ok", "cerebro": b.stats()}

    # ------------------------------------------------------------ escritura

    def log_execution(
        self, *, task: str, status: str, summary: str, sources: list[str] | None = None,
        params: dict[str, Any] | None = None, script: str | None = None,
        duration_seconds: float | None = None, tags: list[str] | None = None,
        memory_note: str | None = None, script_id: str | None = None, server: str | None = None,
    ) -> str | None:
        """Registra el linaje de la tarea; devuelve el id del nodo que aprendio el cerebro (leccion o error), o None
        si no hubo nada que aprender."""
        node = self.brain.record_execution(
            task, status, summary, sources=sources or [], params=params, script=script,
            duration_seconds=duration_seconds, tags=tags or [], memory_note=memory_note, script_id=script_id,
            server=server,
        )
        learned = node["id"] if node else None
        self._log(f"[brain] ejecución registrada en el linaje; cerebro: {learned or 'sin leccion ni error'}")
        return learned

    def note(self, title: str, body: str, **kw: Any) -> str:
        return self.brain.note(title, body, **kw)["id"]

    def ingest_text(
        self, content: str, doc_name: str, *, source: str = "", layer: str | None = None,
    ) -> dict[str, Any]:
        """Guarda un documento Markdown como nodo `doc` con un nodo por seccion (capa de aprendizaje por defecto)."""
        sections = split_markdown(content)
        doc = self.brain.record_document(doc_name, content, source=source, sections=sections, layer=layer)
        self._log(f"[brain] documento '{doc['title']}' ingerido ({len(sections)} secciones"
                  f"{', troceado en ' + str(doc['parts']) + ' partes' if doc['truncated'] else ''})")
        return {
            "doc_name": doc["title"], "source": source, "full_doc": doc["id"],
            "section_notes": doc["section_ids"],
            "index": doc["id"], "section_count": len(doc["section_ids"]),
            "sections_dropped": doc["sections_dropped"],
            "truncated": doc["truncated"], "parts": doc["parts"],
            "layer": layer or self.brain.write_store.layer,
        }

    def ingest_document(self, file_path: str, doc_name: str | None = None) -> dict[str, Any]:
        src = Path(file_path)
        if not src.is_file():
            raise FileNotFoundError(f"archivo no encontrado: {src}")
        from markitdown import MarkItDown

        return self.ingest_text(MarkItDown().convert(str(src)).text_content, doc_name or src.stem, source=str(src))

    # ------------------------------------------------------------ lectura

    def read_recent(self, limit: int = 10) -> dict[str, list[dict[str, Any]]]:
        """Últimos nodos por familia: lecciones/errores y scripts. Los trabajos (linaje) no entran: son historial, no
        contexto para empezar, y cargarlos en cada sesion gastaria tokens; se consultan con buscar_en_cerebro."""
        groups = {"memoria": ("lesson", "error", "note"), "scripts": ("script",)}
        b = self.brain
        out: dict[str, list[dict[str, Any]]] = {}
        for key, types in groups.items():
            nodes = [n for layer in ("learning", "base") for n in b.layer(layer).nodes() if n.get("type") in types]
            nodes.sort(key=lambda n: -int(n.get("seq", 0)))
            out[key] = [{"id": n["id"], "title": n["title"], "summary": n.get("summary", ""),
                         "layer": n.get("layer"), "updated": n.get("updated")} for n in nodes[:limit]]
        return out
