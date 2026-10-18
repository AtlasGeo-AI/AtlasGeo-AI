# ==============================================================================
# SCRIPT_ID: tools_distill
# DESCRIPTION: Destilado de documentos: de TODO el contenido de un documento (ya en
#   Markdown) conserva solo lo relevante (tablas con cifras, requisitos normativos,
#   definiciones, parametros y umbrales, procedimientos, formulas) y lo vuelca al
#   cerebro de APRENDIZAJE. Heuristico y determinista, SIN LLM (cero tokens). El
#   experto `atlasgeo-documentalista` puede refinar el resultado con su criterio.
# INPUTS: {"markdown": "str", "focus": "str opcional (temas de interes)", "max_chars": "int"}
# OUTPUTS: {"distilled": "str", "kept": "int", "total": "int", "ratio": "float", "nodes": "list[str]"}
# DEPENDENCIES: [stdlib, atlasgeo_ai.brain, atlasgeo_ai.tools.ingest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_NUM_UNIT_RE = re.compile(
    r"\d+(?:[.,]\d+)?\s*(?:%|°|m²|m2|km²|km2|ha|mm|cm|km|m|kg|t|mg|µg|ug|l|s|min|h|días|años|pts?/m²|dB|nm|µm|pixeles|píxeles|m/s|k)\b",
    re.IGNORECASE,
)
_NORMATIVE_RE = re.compile(
    r"\b(debe|deber[aá]n?|deben|obligatori[oa]s?|prohib\w+|no se permite|m[aá]xim[oa]s?|m[ií]nim[oa]s?|l[ií]mite|umbral|"
    r"tolerancia|requisit\w+|se requiere|valor(?:es)? de|shall|must|required|maximum|minimum|threshold|limit|tolerance)\b",
    re.IGNORECASE,
)
_DEFINITION_RE = re.compile(
    r"\b(se define como|se entiende por|se denomina|es el|es la|consiste en|means|is defined as|refers to)\b", re.IGNORECASE
)
_STEP_RE = re.compile(r"^\s*(?:\d+[.)]|paso\s+\d+)\s+\S", re.IGNORECASE)
_FORMULA_RE = re.compile(r"(\$[^$]+\$|\b\w+\s*=\s*[\w(][^=]{2,}|\\frac|\\sum)")
_BOILERPLATE_HEADING_RE = re.compile(
    r"\b(índice|indice|contenido|tabla de contenido|table of contents|agradecimientos|acknowledg\w+|bibliograf\w+|"
    r"referencias|references|derechos reservados|copyright|aviso legal|disclaimer|colof[oó]n|portada)\b",
    re.IGNORECASE,
)
_KEY_HEADING_RE = re.compile(
    r"\b(resumen|abstract|conclusi\w+|requisit\w+|requirements?|metodolog\w+|method\w*|par[aá]metros?|resultados?|results?|"
    r"criterios?|especificaci\w+|alcance|scope|definiciones|terms)\b",
    re.IGNORECASE,
)
_PAGE_NOISE_RE = re.compile(r"^\s*(p[aá]gina|page)\s+\d+(\s+(de|of)\s+\d+)?\s*$", re.IGNORECASE)
MIN_SCORE = 3


@dataclass
class Block:
    heading: str
    text: str
    kind: str          # texto | tabla | codigo | lista
    index: int
    score: float = 0.0


def split_blocks(markdown: str) -> list[Block]:
    """Parte el Markdown en bloques (parrafo, tabla, lista, codigo) con su encabezado vigente."""
    blocks: list[Block] = []
    heading = ""
    buf: list[str] = []
    in_code = False

    def flush(kind_hint: str | None = None) -> None:
        nonlocal buf
        text = "\n".join(buf).strip()
        buf = []
        if not text:
            return
        lines = text.splitlines()
        if kind_hint:
            kind = kind_hint
        elif sum(1 for ln in lines if ln.lstrip().startswith("|")) >= 2:
            kind = "tabla"
        elif sum(1 for ln in lines if re.match(r"^\s*(?:[-*+]|\d+[.)])\s+", ln)) >= max(2, len(lines) // 2):
            kind = "lista"
        else:
            kind = "texto"
        blocks.append(Block(heading, text, kind, len(blocks)))

    for line in markdown.splitlines():
        if line.strip().startswith("```"):
            if in_code:
                buf.append(line)
                in_code = False
                flush("codigo")
            else:
                flush()
                in_code = True
                buf.append(line)
            continue
        if in_code:
            buf.append(line)
            continue
        m = _HEADING_RE.match(line)
        if m:
            flush()
            heading = m.group(2).strip()
            continue
        if not line.strip():
            flush()
            continue
        buf.append(line)
    flush("codigo" if in_code else None)
    return blocks


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"\w{4,}", text.lower())}


def score_block(b: Block, focus_tokens: set[str]) -> float:
    text = b.text
    s = 0.0
    if _BOILERPLATE_HEADING_RE.search(b.heading):
        return -10.0
    if _PAGE_NOISE_RE.match(text):
        return -10.0
    nums = len(_NUM_UNIT_RE.findall(text))
    s += min(nums, 4)
    if b.kind == "tabla":
        rows = [ln for ln in text.splitlines() if ln.lstrip().startswith("|")]
        numeric = sum(1 for ln in rows if re.search(r"\d", ln))
        s += 3 + min(numeric, 4)
    if b.kind == "codigo":
        s += 3
    norm = len(_NORMATIVE_RE.findall(text))
    s += min(norm * 2, 6)
    if _DEFINITION_RE.search(text):
        s += 3
    if sum(1 for ln in text.splitlines() if _STEP_RE.match(ln)) >= 3:
        s += 4
    if _FORMULA_RE.search(text):
        s += 2
    if _KEY_HEADING_RE.search(b.heading):
        s += 2
    if focus_tokens:
        hits = len(focus_tokens & _tokens(text + " " + b.heading))
        s += min(hits * 4, 12)
    if b.kind == "texto" and len(text) < 40:
        s -= 3
    return s


def distill_markdown(
    markdown: str, *, focus: str = "", max_chars: int | None = None, name: str = "documento",
) -> dict[str, Any]:
    """Selecciona los bloques relevantes (sin LLM). `focus`: temas de interes separados por coma/espacios."""
    blocks = split_blocks(markdown)
    focus_tokens = _tokens(focus)
    seen: set[str] = set()
    unique: list[Block] = []
    for b in blocks:
        key = hashlib.sha1(re.sub(r"\s+", " ", b.text.lower()).encode("utf-8")).hexdigest()
        if key in seen:
            continue
        seen.add(key)
        b.score = score_block(b, focus_tokens)
        unique.append(b)

    total_chars = len(markdown)
    budget = max_chars or max(1500, min(8000, int(total_chars * 0.3)))
    chosen: list[Block] = []
    used = 0
    for b in sorted((x for x in unique if x.score >= MIN_SCORE), key=lambda x: (-x.score, x.index)):
        if used + len(b.text) > budget and chosen:
            continue
        chosen.append(b)
        used += len(b.text)
    chosen.sort(key=lambda x: x.index)

    parts = [f"# {name} (destilado)", ""]
    last_heading = None
    for b in chosen:
        if b.heading and b.heading != last_heading:
            parts += [f"## {b.heading}", ""]
            last_heading = b.heading
        parts += [b.text, ""]
    distilled = "\n".join(parts).strip() + "\n"
    return {
        "distilled": distilled,
        "kept": len(chosen),
        "total": len(unique),
        "original_chars": total_chars,
        "distilled_chars": len(distilled),
        "ratio": round(len(distilled) / total_chars, 3) if total_chars else 0.0,
        "blocks": [{"heading": b.heading, "kind": b.kind, "score": round(b.score, 1), "text": b.text} for b in chosen],
    }


def save_distilled(
    result: dict[str, Any], name: str, *, source: str = "", focus: str = "", brain: Any = None, max_notes: int = 8,
) -> dict[str, Any]:
    """Vuelca el destilado al cerebro de APRENDIZAJE (siempre esa capa, en cualquier modo)."""
    from atlasgeo_ai.brain import get_brain
    from atlasgeo_ai.brain.store import slugify

    brain = brain or get_brain()
    slug = slugify(name)[:60] or "documento"
    tags = ["documento", "destilado", *(t for t in re.findall(r"\w{4,}", focus.lower())[:6])]
    doc = brain.add(
        "doc", f"{name} (destilado)", node_id=f"doc:{slug}_destilado", layer="learning",
        summary=(result["blocks"][0]["text"][:300] if result["blocks"] else "Sin bloques relevantes"),
        body=result["distilled"], tags=tags, source=source,
        meta={"original_chars": result["original_chars"], "distilled_chars": result["distilled_chars"],
              "ratio": result["ratio"], "focus": focus},
    )
    nodes = [doc["id"]]
    top = sorted(result["blocks"], key=lambda b: -b["score"])[:max_notes]
    for i, b in enumerate(top, 1):
        title = f"{name} · {b['heading'] or b['kind']} ({i})"
        note = brain.add("note", title, layer="learning", body=b["text"], summary=b["text"].splitlines()[0][:300],
                         tags=["destilado", slug], source=source)
        brain.link(note["id"], doc["id"], "part_of", layer="learning", accumulate=False)
        nodes.append(note["id"])
    return {"doc": doc["id"], "nodes": nodes, "layer": "learning"}


def distill_file(
    path: str | Path, *, focus: str = "", max_chars: int | None = None, save: bool = True,
    converter: Any = None, brain: Any = None,
) -> dict[str, Any]:
    """Convierte (MarkItDown, local) + destila + (opcional) guarda en el cerebro de aprendizaje."""
    from atlasgeo_ai.tools.ingest import IngestError, _default_converter, is_ingestible

    src = Path(path)
    if not src.is_file():
        raise IngestError(f"archivo no encontrado: {src}")
    if not is_ingestible(src):
        raise IngestError(f"formato '{src.suffix}' no soportado")
    try:
        markdown = (converter or _default_converter)(src)
    except IngestError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise IngestError(f"no se pudo convertir '{src.name}': {type(exc).__name__}: {exc}") from exc
    if not markdown or not markdown.strip():
        raise IngestError(f"'{src.name}' no produjo texto (¿PDF escaneado sin OCR?)")
    res = distill_markdown(markdown, focus=focus, max_chars=max_chars, name=src.stem)
    out: dict[str, Any] = {
        "file": src.name, "destino": "destilado", "caracteres": res["original_chars"],
        "caracteres_destilados": res["distilled_chars"], "ratio": res["ratio"], "bloques_conservados": res["kept"],
        "bloques_totales": res["total"], "tokens_aprox": res["distilled_chars"] // 4,
        "preview": res["distilled"][:3000],
        "distilled": res["distilled"],
    }
    if save:
        out.update(save_distilled(res, src.stem, source=str(src), focus=focus, brain=brain))
    return out
