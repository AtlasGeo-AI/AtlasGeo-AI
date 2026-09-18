# ==============================================================================
# SCRIPT_ID: brain_store
# DESCRIPTION: Almacen del cerebro propio de Atlas: un GRAFO de conocimiento
#   (nodos + aristas) persistido como JSONL append-only (nodes.jsonl y
#   edges.jsonl) — legible, versionable en git y sin dependencias. Cada registro
#   lleva un `seq` (microsegundos) monotono, asi cualquier proceso (gateway, WebUI,
#   CLI) puede leer SOLO lo nuevo desde un offset y mostrarlo en tiempo real.
#   Event-sourcing: el ultimo registro de un id gana; nunca se reescribe el
#   archivo (solo se agrega), por eso varios procesos pueden escribir a la vez.
# INPUTS: {"root": "Path carpeta del cerebro", "layer": "learning|base"}
# OUTPUTS: {"nodes/edges": "dicts", "changes(since)": "registros nuevos", "search()": "ranking lexico"}
# DEPENDENCIES: [json, re, threading]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import re
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, Iterable

NODE_TYPES = (
    "script", "skill", "lesson", "error", "doc", "job", "workspace",
    "mcp", "tool", "report", "note", "concept", "external",
)
EDGE_RELS = (
    "uses", "produced", "learned_from", "fixes", "mentions", "related",
    "part_of", "similar_to", "installed",
)
MAX_BODY = 200_000
NODES_FILE = "nodes.jsonl"
EDGES_FILE = "edges.jsonl"

_TOKEN_RE = re.compile(r"[a-z0-9_]+")


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text).lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9_]+", "_", text).strip("_")[:64] or "sin_titulo"


def tokens(text: str) -> list[str]:
    text = unicodedata.normalize("NFKD", str(text).lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return [t for t in _TOKEN_RE.findall(text) if len(t) > 2]


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


class GraphStore:
    """Grafo JSONL de una capa (learning o base)."""

    def __init__(self, root: Path, layer: str, *, writable: bool = True) -> None:
        self.root = Path(root)
        self.layer = layer
        self.writable = writable
        self._lock = threading.Lock()
        self._nodes: dict[str, dict[str, Any]] = {}
        self._edges: dict[tuple[str, str, str], dict[str, Any]] = {}
        self._offsets = {NODES_FILE: 0, EDGES_FILE: 0}
        self._last_seq = 0
        self.refresh()

    # ------------------------------------------------------------------ lectura

    def refresh(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Lee lo agregado por cualquier proceso desde la ultima lectura. Devuelve (nodos, aristas) nuevos."""
        new_nodes: list[dict[str, Any]] = []
        new_edges: list[dict[str, Any]] = []
        with self._lock:
            # Aristas ANTES que nodos: el escritor agrega el nodo y luego su arista, asi una arista
            # leida siempre encuentra sus nodos ya escritos (lo contrario dejaba aristas huerfanas).
            for fname, sink in ((EDGES_FILE, new_edges), (NODES_FILE, new_nodes)):
                path = self.root / fname
                if not path.is_file():
                    continue
                try:
                    with path.open("rb") as fh:
                        fh.seek(self._offsets[fname])
                        chunk = fh.read()
                except OSError:
                    continue
                # Solo consume lineas completas (una escritura a medias no se pierde: se lee luego).
                last_nl = chunk.rfind(b"\n")
                if last_nl < 0:
                    continue
                self._offsets[fname] += last_nl + 1
                for line in chunk[: last_nl + 1].decode("utf-8", errors="replace").splitlines():
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(rec, dict):
                        continue
                    self._last_seq = max(self._last_seq, int(rec.get("seq", 0) or 0))
                    if fname == NODES_FILE and "id" in rec:
                        self._nodes[rec["id"]] = rec
                        sink.append(rec)
                    elif fname == EDGES_FILE and {"src", "dst", "rel"} <= rec.keys():
                        self._edges[(rec["src"], rec["dst"], rec["rel"])] = rec
                        sink.append(rec)
        return new_nodes, new_edges

    def get_node(self, node_id: str) -> dict[str, Any] | None:
        self.refresh()
        return self._nodes.get(node_id)

    def nodes(self, *, type: str | None = None) -> list[dict[str, Any]]:
        self.refresh()
        return [n for n in self._nodes.values() if type is None or n.get("type") == type]

    def edges(self) -> list[dict[str, Any]]:
        self.refresh()
        return list(self._edges.values())

    def changes(self, since: int = 0) -> dict[str, Any]:
        """Nodos y aristas con seq > since (para el tiempo real de la WebUI)."""
        self.refresh()
        nodes = sorted((n for n in self._nodes.values() if int(n.get("seq", 0)) > since), key=lambda n: n["seq"])
        edges = sorted((e for e in self._edges.values() if int(e.get("seq", 0)) > since), key=lambda e: e["seq"])
        top = max([since, *(int(n["seq"]) for n in nodes), *(int(e["seq"]) for e in edges)])
        return {"seq": top, "nodes": nodes, "edges": edges}

    def stats(self) -> dict[str, Any]:
        self.refresh()
        by_type: dict[str, int] = {}
        for n in self._nodes.values():
            by_type[n.get("type", "?")] = by_type.get(n.get("type", "?"), 0) + 1
        return {"layer": self.layer, "nodes": len(self._nodes), "edges": len(self._edges), "by_type": by_type}

    def search(self, query: str, *, limit: int = 10, types: Iterable[str] | None = None) -> list[dict[str, Any]]:
        """Ranking lexico: titulo x5, etiquetas x3, resumen x2, cuerpo x1 (por ocurrencias)."""
        q = tokens(query)
        if not q:
            return []
        self.refresh()
        wanted = set(types) if types else None
        scored: list[tuple[int, dict[str, Any]]] = []
        for n in self._nodes.values():
            if wanted and n.get("type") not in wanted:
                continue
            title, tags = tokens(n.get("title", "")), tokens(" ".join(n.get("tags", [])))
            summary, body = tokens(n.get("summary", "")), tokens(n.get("body", ""))
            score = 0
            for t in q:
                score += 5 * title.count(t) + 3 * tags.count(t) + 2 * summary.count(t) + min(body.count(t), 10)
            if score:
                scored.append((score, n))
        scored.sort(key=lambda p: (-p[0], -int(p[1].get("seq", 0))))
        return [{**n, "score": s} for s, n in scored[:limit]]

    # ---------------------------------------------------------------- escritura

    def _next_seq(self) -> int:
        """Microsegundos estrictamente crecientes. NO nanosegundos: la WebUI (JavaScript) pierde
        precision por encima de 2**53 y reenviaria nodos ya vistos. Ademas en Windows el reloj
        tiene granularidad ~15 ms, de ahi el max(..., ultimo + 1)."""
        with self._lock:
            self._last_seq = max(time.time_ns() // 1000, self._last_seq + 1)
            return self._last_seq

    def _append(self, fname: str, rec: dict[str, Any]) -> None:
        if not self.writable:
            raise PermissionError(f"la capa '{self.layer}' es de solo lectura")
        self.root.mkdir(parents=True, exist_ok=True)
        line = json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n"
        with self._lock, (self.root / fname).open("ab") as fh:
            fh.write(line.encode("utf-8"))

    def upsert_node(
        self,
        *,
        type: str,
        title: str,
        node_id: str | None = None,
        summary: str = "",
        body: str = "",
        tags: Iterable[str] = (),
        source: str = "",
        meta: dict[str, Any] | None = None,
        merge_tags: bool = True,
    ) -> dict[str, Any]:
        """Crea o actualiza un nodo (id estable `tipo:slug`). Conserva `created` y suma etiquetas."""
        if type not in NODE_TYPES:
            raise ValueError(f"tipo de nodo desconocido '{type}' (validos: {', '.join(NODE_TYPES)})")
        nid = node_id or f"{type}:{slugify(title)}"
        prev = self.get_node(nid)
        tag_list = sorted({str(t).strip().lower() for t in tags if str(t).strip()})
        if prev and merge_tags:
            tag_list = sorted(set(prev.get("tags", [])) | set(tag_list))
        rec = {
            "id": nid, "type": type, "title": title.strip()[:200] or nid,
            "summary": summary.strip()[:600], "body": body[:MAX_BODY],
            "tags": tag_list, "layer": self.layer, "source": source,
            "created": prev["created"] if prev else _now(), "updated": _now(),
            "uses": int(prev.get("uses", 0)) if prev else 0,
            "meta": {**(prev.get("meta", {}) if prev else {}), **(meta or {})},
            "seq": self._next_seq(),
        }
        self._append(NODES_FILE, rec)
        self._nodes[nid] = rec
        return rec

    def touch(self, node_id: str, *, uses: int = 1) -> dict[str, Any] | None:
        """Suma usos a un nodo (p. ej. un script reutilizado) y lo re-emite (aparece en vivo)."""
        node = self.get_node(node_id)
        if node is None:
            return None
        rec = {**node, "uses": int(node.get("uses", 0)) + uses, "updated": _now(), "seq": self._next_seq()}
        self._append(NODES_FILE, rec)
        self._nodes[node_id] = rec
        return rec

    def add_edge(self, src: str, dst: str, rel: str, *, weight: float = 1.0) -> dict[str, Any]:
        if rel not in EDGE_RELS:
            raise ValueError(f"relacion desconocida '{rel}' (validas: {', '.join(EDGE_RELS)})")
        if src == dst:
            raise ValueError("una arista no puede unir un nodo consigo mismo")
        self.refresh()
        prev = self._edges.get((src, dst, rel))
        rec = {"src": src, "dst": dst, "rel": rel,
               "weight": round((prev["weight"] if prev else 0.0) + weight, 3),
               "seq": self._next_seq()}
        self._append(EDGES_FILE, rec)
        self._edges[(src, dst, rel)] = rec
        return rec
