# ==============================================================================
# SCRIPT_ID: brain_vault_adapter
# DESCRIPTION: BrainVault: sustituto directo de gateway.vault.VaultManager que
#   guarda en el cerebro propio (grafo) en vez de escribir notas .md en una
#   boveda de Obsidian. Mantiene la MISMA interfaz que usan el gateway, el
#   JobOrchestrator y la ingesta (log_execution, log_script, ingest_text,
#   ensure_structure, ...), asi Atlas deja de depender de Obsidian sin reescribir
#   a sus llamadores. Cada llamada agrega nodos/aristas en vivo al cerebro.
# INPUTS: {"logger": "Logger", "brain": "Brain opcional"}
# OUTPUTS: {"ids de nodo": "en lugar de rutas de notas"}
# DEPENDENCIES: [brain.brain]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from atlas_ai.brain import brain as _brain_mod
from atlas_ai.brain.brain import Brain

_HEADING_RE = re.compile(r"^(#{2,6})\s+(.+?)\s*$", re.MULTILINE)


def split_markdown(content: str) -> list[tuple[str, str]]:
    """Divide un Markdown por cabeceras H2+ en (titulo, cuerpo) con contenido util."""
    matches = list(_HEADING_RE.finditer(content))
    sections: list[tuple[str, str]] = []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(content)
        body = content[m.end():end].strip()
        if len(body) >= 20:
            sections.append((m.group(2).strip(), body))
    return sections


class BrainVault:
    """Misma interfaz que VaultManager, respaldada por el grafo del cerebro."""

    def __init__(self, logger: Any = None, brain: Brain | None = None) -> None:
        self.logger = logger
        self._brain = brain

    @property
    def brain(self) -> Brain:
        # Se resuelve en cada uso: respeta el modo actual y el perfil (ATLAS_AI_HOME).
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
        memory_note: str | None = None, script_id: str | None = None,
    ) -> str:
        node = self.brain.record_execution(
            task, status, summary, sources=sources or [], params=params, script=script,
            duration_seconds=duration_seconds, tags=tags or [], memory_note=memory_note, script_id=script_id,
        )
        self._log(f"[brain] ejecución registrada: {node['id']}")
        return node["id"]

    def log_script(
        self, *, script_id: str, server: str, script_path: str, description: str,
        dependencies: list[str] | None = None, code: str | None = None,
        inputs: str = "", outputs: str = "", similar: list[str] | None = None,
    ) -> str:
        node = self.brain.learn_script(
            script_id, server, description=description, inputs=inputs, outputs=outputs,
            dependencies=", ".join(dependencies or []), code=code or "", path=script_path,
            similar=similar or [],
        )
        self._log(f"[brain] script aprendido: {node['id']}")
        return node["id"]

    def script_used(self, script_id: str) -> None:
        self.brain.script_used(script_id)

    def record_report(self, title: str, path: str, *, job_node: str | None = None) -> str:
        b = self.brain
        node = b.add("report", title, node_id=f"report:{Path(path).stem}", summary=title,
                     body=f"Reporte generado: {path}", tags=["reporte"], source=path, meta={"path": path})
        if job_node and b.write_store.get_node(job_node):
            b.link(job_node, node["id"], "produced", accumulate=False)
        return node["id"]

    def note(self, title: str, body: str, **kw: Any) -> str:
        return self.brain.note(title, body, **kw)["id"]

    def ingest_text(
        self, content: str, doc_name: str, *, source: str = "", **_vault_compat: Any,
    ) -> dict[str, Any]:
        """`**_vault_compat` absorbe `dest_root`/`update_index` de la interfaz de VaultManager: el
        cerebro no escribe archivos ni indices, asi que no tienen efecto aqui."""
        sections = split_markdown(content)
        doc = self.brain.record_document(doc_name, content, source=source, sections=sections)
        self._log(f"[brain] documento '{doc['title']}' ingerido ({len(sections)} secciones"
                  f"{', troceado en ' + str(doc['parts']) + ' partes' if doc['truncated'] else ''})")
        return {
            "doc_name": doc["title"], "source": source, "full_doc": doc["id"],
            "section_notes": doc["section_ids"],
            "index": doc["id"], "section_count": len(doc["section_ids"]),
            "sections_dropped": doc["sections_dropped"],
            "truncated": doc["truncated"], "parts": doc["parts"],
            "layer": self.brain.write_store.layer,
        }

    def ingest_document(self, file_path: str, doc_name: str | None = None) -> dict[str, Any]:
        src = Path(file_path)
        if not src.is_file():
            raise FileNotFoundError(f"archivo no encontrado: {src}")
        from markitdown import MarkItDown

        return self.ingest_text(MarkItDown().convert(str(src)).text_content, doc_name or src.stem, source=str(src))

    # ------------------------------------------------------------ lectura

    def read_recent(self, limit: int = 10) -> dict[str, list[dict[str, Any]]]:
        """Últimos nodos por familia (lo que antes devolvían los índices de Memoria/Logs/Scripts)."""
        groups = {"memoria": ("lesson", "error", "note"), "logs": ("job",), "scripts": ("script",)}
        b = self.brain
        out: dict[str, list[dict[str, Any]]] = {}
        for key, types in groups.items():
            nodes = [n for layer in ("learning", "base") for n in b.layer(layer).nodes() if n.get("type") in types]
            nodes.sort(key=lambda n: -int(n.get("seq", 0)))
            out[key] = [{"id": n["id"], "title": n["title"], "summary": n.get("summary", ""),
                         "layer": n.get("layer"), "updated": n.get("updated")} for n in nodes[:limit]]
        return out
