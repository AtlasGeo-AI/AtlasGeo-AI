# ==============================================================================
# SCRIPT_ID: brain_store
# DESCRIPTION: Almacen del cerebro propio de AtlasGeo: un GRAFO de conocimiento
#   (nodos + aristas) persistido como JSONL append-only (nodes.jsonl y
#   edges.jsonl) — legible, versionable en git y sin dependencias. Cada registro
#   lleva un `seq` (microsegundos) monotono, asi cualquier proceso (gateway, WebUI,
#   CLI) puede leer SOLO lo nuevo desde un offset y mostrarlo en tiempo real.
#   Event-sourcing: el ultimo registro de un id gana; nunca se reescribe el
#   archivo (solo se agrega), por eso varios procesos pueden escribir a la vez.
# INPUTS: {"root": "Path carpeta del cerebro", "layer": "learning|base"}
# OUTPUTS: {"nodes/edges": "dicts", "changes(since)": "registros nuevos", "search()": "ranking lexico"}
# DEPENDENCIES: [json, re, threading, msvcrt|fcntl]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import threading
import time
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Iterator

try:  # Windows
    import msvcrt  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]
    import fcntl  # type: ignore[import-not-found]

_log = logging.getLogger(__name__)

NODE_TYPES = (
    "script", "skill", "lesson", "error", "doc", "job", "workspace",
    "mcp", "tool", "report", "note", "concept", "external", "workflow",
    "folder",      # contenedor que ordena lo de un servidor: repositorio, carpeta o grupo de su caja de tools
    "native",      # algoritmo nativo de un programa que el usuario usa (tools/native_registry.py)
)
EDGE_RELS = (
    "uses", "produced", "learned_from", "fixes", "mentions", "related",
    "part_of", "similar_to", "installed",
)
MAX_BODY = 200_000
NODES_FILE = "nodes.jsonl"
EDGES_FILE = "edges.jsonl"
LOCK_FILE = ".graph.lock"
_HEAD_BYTES = 256          # huella del inicio del archivo para detectar reemplazo (git pull, import)
_LOCK_TIMEOUT = 15.0       # segundos esperando el lock entre procesos

_TOKEN_RE = re.compile(r"[a-z0-9_]+")


MAX_SLUG = 64


def slugify(text: str) -> str:
    """Id estable y legible. Si el titulo pierde informacion (alfabeto no latino, truncado a 64) se
    agrega un sufijo corto de hash del original para que dos titulos distintos NO colapsen en el mismo id."""
    raw = str(text)
    norm = unicodedata.normalize("NFKD", raw.lower())
    norm = "".join(c for c in norm if not unicodedata.combining(c))
    slug = re.sub(r"[^a-z0-9_]+", "_", norm).strip("_")
    lossy = any(c.isalnum() and not c.isascii() for c in norm)
    if not slug and not raw.strip():
        return "sin_titulo"
    if lossy or len(slug) > MAX_SLUG or not slug:
        digest = hashlib.sha1(raw.strip().encode("utf-8")).hexdigest()[:6]
        head = slug[: MAX_SLUG - 7].rstrip("_") or "sin_titulo"
        return f"{head}_{digest}"
    return slug


def tokens(text: str) -> list[str]:
    text = unicodedata.normalize("NFKD", str(text).lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return [t for t in _TOKEN_RE.findall(text) if len(t) > 2]


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


MAX_QUERY_TOKENS = 64      # tope de terminos por consulta (una consulta gigante no debe colgar la busqueda)


def _as_int(value: Any) -> int:
    """Entero seguro: un `seq`/`uses` corrupto (texto, lista, None, NaN) vale 0 en vez de romper la lectura."""
    try:
        return int(value or 0)
    except (TypeError, ValueError, OverflowError):
        return 0


def _sanitize_node(rec: dict[str, Any], layer: str) -> None:
    """Normaliza in situ un registro de nodo leido del disco (archivo editado a mano, git merge, corrupcion):
    los tipos erroneos NO deben tumbar `search`/`changes`/la WebUI mas adelante."""
    for k in ("title", "summary", "body", "source"):
        if not isinstance(rec.get(k, ""), str):
            rec[k] = str(rec[k])
    rec.setdefault("type", "note")
    rec.setdefault("title", rec["id"])
    rec.setdefault("layer", layer)
    if not isinstance(rec.get("type"), str):
        rec["type"] = "note"
    tags = rec.get("tags", [])
    if isinstance(tags, str):
        tags = [tags]
    rec["tags"] = [str(t) for t in tags if isinstance(t, (str, int, float))] if isinstance(tags, list) else []
    if not isinstance(rec.get("meta", {}), dict):
        rec["meta"] = {}
    rec["uses"] = _as_int(rec.get("uses", 0))


@contextlib.contextmanager
def _file_lock(path: Path, timeout: float = _LOCK_TIMEOUT) -> Iterator[None]:
    """Lock exclusivo ENTRE PROCESOS sobre un archivo auxiliar (msvcrt en Windows, fcntl en POSIX).

    Si no se logra en `timeout`, se continua sin lock (mejor escribir que perder el nodo)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = path.open("a+b")
    locked = False
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                if msvcrt is not None:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    _log.warning("lock del grafo %s no obtenido en %.0fs; se escribe sin lock", path, timeout)
                    break
                time.sleep(0.02)
        yield
    finally:
        if locked:
            with contextlib.suppress(OSError):
                if msvcrt is not None:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        fh.close()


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
        self._heads: dict[str, bytes] = {NODES_FILE: b"", EDGES_FILE: b""}
        self.skipped_lines = 0     # registros ilegibles descartados (diagnostico)
        self._last_seq = 0
        # Cache de tokens por nodo: id -> (huella, titulo, etiquetas, resumen, cuerpo). `search` ya no
        # re-tokeniza el cuerpo de TODOS los nodos en cada consulta; se invalida por `seq` (cada
        # escritura/patch trae uno nuevo) y se descarta con los tombstones/reemplazos del archivo.
        self._tok_cache: dict[str, tuple[Any, Counter, Counter, Counter, Counter]] = {}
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
                    if self._offsets[fname]:
                        self._reset(fname)     # el archivo desaparecio (reemplazo en curso)
                    continue
                try:
                    with path.open("rb") as fh:
                        size = os.fstat(fh.fileno()).st_size
                        # Truncado o reemplazo (git pull, brains import): el offset ya no vale.
                        if self._offsets[fname] and (size < self._offsets[fname] or not self._same_head(fh, fname)):
                            self._reset(fname)
                        fh.seek(self._offsets[fname])
                        chunk = fh.read()
                        if self._offsets[fname] == 0 or len(self._heads[fname]) < _HEAD_BYTES:
                            fh.seek(0)
                            self._heads[fname] = fh.read(_HEAD_BYTES)
                except OSError:
                    continue
                # Solo consume lineas completas (una escritura a medias no se pierde: se lee luego).
                last_nl = chunk.rfind(b"\n")
                if last_nl < 0:
                    continue
                self._offsets[fname] += last_nl + 1
                # split("\n") y NO splitlines(): este ultimo parte tambien en U+2028/U+2029/U+0085/\x0b,
                # que json.dumps(ensure_ascii=False) no escapa, y partiria un registro valido en dos.
                for line in chunk[: last_nl + 1].decode("utf-8", errors="replace").split("\n"):
                    if not line.strip():
                        continue
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        self.skipped_lines += 1
                        _log.warning("cerebro %s/%s: registro ilegible descartado (%.80r)", self.layer, fname, line)
                        continue
                    if not isinstance(rec, dict):
                        self.skipped_lines += 1
                        continue
                    rec["seq"] = _as_int(rec.get("seq", 0))
                    self._last_seq = max(self._last_seq, rec["seq"])
                    if fname == NODES_FILE and "id" in rec:
                        if not isinstance(rec["id"], str):     # id no hasheable/no texto: registro invalido
                            self.skipped_lines += 1
                            continue
                        if rec.get("deleted"):     # tombstone: el nodo (y sus aristas) dejan de existir
                            self._nodes.pop(rec["id"], None)
                            self._tok_cache.pop(rec["id"], None)
                            # Solo las aristas ANTERIORES al borrado: las aristas se leen antes que los nodos, asi
                            # que aqui ya estan tambien las de un nodo recreado despues (esas siguen vivas).
                            for key in [k for k, e in self._edges.items()
                                        if rec["id"] in (k[0], k[1]) and _as_int(e.get("seq")) < rec["seq"]]:
                                del self._edges[key]
                            sink.append(rec)
                            continue
                        if rec.get("patch"):       # parche ligero (touch): solo cambia usos/updated/seq
                            base = self._nodes.get(rec["id"])
                            if base is None:
                                continue
                            rec = {**base, **{k: v for k, v in rec.items() if k != "patch"}}
                        _sanitize_node(rec, self.layer)
                        self._nodes[rec["id"]] = rec
                        sink.append(rec)
                    elif fname == EDGES_FILE and {"src", "dst", "rel"} <= rec.keys():
                        if not all(isinstance(rec[k], str) for k in ("src", "dst", "rel")):
                            self.skipped_lines += 1
                            continue
                        if rec.get("deleted"):     # tombstone de una arista
                            self._edges.pop((rec["src"], rec["dst"], rec["rel"]), None)
                            sink.append(rec)
                            continue
                        try:
                            rec["weight"] = float(rec.get("weight", 1.0))
                        except (TypeError, ValueError):
                            rec["weight"] = 1.0
                        self._edges[(rec["src"], rec["dst"], rec["rel"])] = rec
                        sink.append(rec)
        return new_nodes, new_edges

    def _same_head(self, fh: Any, fname: str) -> bool:
        """El inicio del archivo sigue siendo el que leimos (los appends no lo cambian)."""
        head = self._heads[fname]
        if not head:
            return True
        fh.seek(0)
        return fh.read(len(head)) == head

    def _reset(self, fname: str) -> None:
        """Descarta lo leido de un archivo (fue truncado/reemplazado) para releerlo desde cero."""
        _log.info("cerebro %s/%s cambio por fuera (truncado/reemplazado); se relee completo", self.layer, fname)
        self._offsets[fname] = 0
        self._heads[fname] = b""
        if fname == NODES_FILE:
            self._nodes.clear()
            self._tok_cache.clear()
        else:
            self._edges.clear()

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
        nodes = sorted((n for n in self._nodes.values() if _as_int(n.get("seq")) > since), key=lambda n: _as_int(n.get("seq")))
        edges = sorted((e for e in self._edges.values() if _as_int(e.get("seq")) > since), key=lambda e: _as_int(e.get("seq")))
        top = max([since, *(_as_int(n.get("seq")) for n in nodes), *(_as_int(e.get("seq")) for e in edges)])
        return {"seq": top, "nodes": nodes, "edges": edges}

    def stats(self) -> dict[str, Any]:
        self.refresh()
        by_type: dict[str, int] = {}
        for n in self._nodes.values():
            by_type[n.get("type", "?")] = by_type.get(n.get("type", "?"), 0) + 1
        return {"layer": self.layer, "nodes": len(self._nodes), "edges": len(self._edges), "by_type": by_type}

    def search(self, query: str, *, limit: int = 10, types: Iterable[str] | None = None) -> list[dict[str, Any]]:
        """Ranking lexico: titulo x5, etiquetas x3, resumen x2, cuerpo x1 (por ocurrencias)."""
        q = tokens(query)[:MAX_QUERY_TOKENS]
        if not q:
            return []
        self.refresh()
        wanted = set(types) if types else None
        scored: list[tuple[int, dict[str, Any]]] = []
        for n in self._nodes.values():
            if wanted and n.get("type") not in wanted:
                continue
            title, tags, summary, body = self._node_tokens(n)
            score = 0
            for t in q:
                score += 5 * title[t] + 3 * tags[t] + 2 * summary[t] + min(body[t], 10)
            if score:
                scored.append((score, n))
        scored.sort(key=lambda p: (-p[0], -int(p[1].get("seq", 0))))
        return [{**n, "score": s} for s, n in scored[:limit]]

    def _node_tokens(self, n: dict[str, Any]) -> tuple[Counter, Counter, Counter, Counter]:
        """Contadores de tokens (titulo, etiquetas, resumen, cuerpo) del nodo, con cache por huella."""
        nid = n.get("id", "")
        stamp = (n.get("seq", 0), len(n.get("body", "")), len(n.get("title", "")), len(n.get("summary", "")))
        hit = self._tok_cache.get(nid)
        if hit is not None and hit[0] == stamp:
            return hit[1], hit[2], hit[3], hit[4]
        fields = (
            Counter(tokens(n.get("title", ""))), Counter(tokens(" ".join(n.get("tags", [])))),
            Counter(tokens(n.get("summary", ""))), Counter(tokens(n.get("body", ""))),
        )
        self._tok_cache[nid] = (stamp, *fields)
        return fields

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
        data = line.encode("utf-8")
        path = self.root / fname
        # Lock del hilo + lock ENTRE procesos (gateway, WebUI y CLI escriben a la vez).
        with self._lock, _file_lock(self.root / LOCK_FILE):
            with path.open("ab") as fh:
                # Si el archivo no termina en salto de linea (escritura previa cortada), se abre una
                # linea nueva: asi el registro nuevo no se pega al anterior y ambos se pierden.
                if os.fstat(fh.fileno()).st_size > 0:
                    with path.open("rb") as rd:
                        rd.seek(-1, os.SEEK_END)
                        if rd.read(1) != b"\n":
                            data = b"\n" + data
                fh.write(data)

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
        if isinstance(tags, str):      # "a,b" no debe iterarse caracter a caracter
            tags = [tags]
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
        }
        if prev is not None and all(prev.get(k) == rec[k] for k in
                                    ("type", "title", "summary", "body", "tags", "layer", "source", "meta")):
            return prev    # re-sincronizacion identica: no se reescribe (ni se infla el archivo)
        rec["seq"] = self._next_seq()
        self._append(NODES_FILE, rec)
        self._nodes[nid] = rec
        return rec

    def touch(self, node_id: str, *, uses: int = 1) -> dict[str, Any] | None:
        """Suma usos a un nodo (p. ej. un script reutilizado) y lo re-emite (aparece en vivo)."""
        node = self.get_node(node_id)
        if node is None:
            return None
        # Parche ligero: NO se re-emite el cuerpo (hasta 200 KB) por cada reutilizacion.
        patch = {"id": node_id, "patch": True, "uses": int(node.get("uses", 0)) + uses,
                 "updated": _now(), "seq": self._next_seq()}
        self._append(NODES_FILE, patch)
        rec = {**node, **{k: v for k, v in patch.items() if k != "patch"}}
        self._nodes[node_id] = rec
        return rec

    def delete_node(self, node_id: str) -> bool:
        """Borra un nodo (tombstone append-only: `{"id", "deleted": true}`). False si no existia."""
        if self.get_node(node_id) is None:
            return False
        self._append(NODES_FILE, {"id": node_id, "deleted": True, "layer": self.layer, "seq": self._next_seq()})
        self._nodes.pop(node_id, None)
        self._tok_cache.pop(node_id, None)
        for key in [k for k in self._edges if node_id in (k[0], k[1])]:
            del self._edges[key]
        return True

    def add_edge(
        self, src: str, dst: str, rel: str, *, weight: float = 1.0, accumulate: bool = True,
    ) -> dict[str, Any]:
        """Crea/refuerza una arista. `accumulate=True` suma `weight` (refuerzo por uso);
        `accumulate=False` FIJA el peso (re-sincronizaciones idempotentes: no infla ni reescribe)."""
        if rel not in EDGE_RELS:
            raise ValueError(f"relacion desconocida '{rel}' (validas: {', '.join(EDGE_RELS)})")
        if src == dst:
            raise ValueError("una arista no puede unir un nodo consigo mismo")
        self.refresh()
        prev = self._edges.get((src, dst, rel))
        if accumulate:
            new_weight = round((prev["weight"] if prev else 0.0) + weight, 3)
        else:
            new_weight = round(weight, 3)
            if prev is not None and prev.get("weight") == new_weight:
                return prev
        rec = {"src": src, "dst": dst, "rel": rel, "weight": new_weight, "seq": self._next_seq()}
        self._append(EDGES_FILE, rec)
        self._edges[(src, dst, rel)] = rec
        return rec

    def remove_edge(self, src: str, dst: str, rel: str) -> bool:
        """Quita una arista (tombstone append-only: `{"src", "dst", "rel", "deleted": true}`). False si no existia."""
        self.refresh()
        if (src, dst, rel) not in self._edges:
            return False
        self._append(EDGES_FILE, {"src": src, "dst": dst, "rel": rel, "deleted": True, "seq": self._next_seq()})
        self._edges.pop((src, dst, rel), None)
        return True
