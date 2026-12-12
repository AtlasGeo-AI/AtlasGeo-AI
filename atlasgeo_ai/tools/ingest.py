# ==============================================================================
# SCRIPT_ID: tools_ingest
# DESCRIPTION: Ingesta automatica de documentos (F2): convierte Word/PDF/Excel/
#   PowerPoint/HTML a Markdown con MarkItDown, LOCALMENTE y sin LLM (cero
#   tokens), y lo guarda donde corresponde segun su contenido y el modo:
#   - normas/teoria -> Docs del cerebro de APRENDIZAJE (con --base, al BASE),
#   - procedimiento ejecutable -> skill en ~/.atlasgeo/skills/<nombre>/SKILL.md.
#   La clasificacion es heuristica (pasos numerados, encabezados de
#   procedimiento, bloques de codigo). Todo texto pasa antes por la revision de
#   prompt-injection (tools.vetting). En una tanda (carpeta), los [[enlaces]]
#   entre documentos se vuelven conexiones del cerebro. Los formatos pesados
#   (PDF, Office, EPUB) se convierten en un proceso aparte: MarkItDown es Python
#   puro y en un hilo acapara el GIL, lo que congelaba la WebUI y el gateway.
#   Reutilizado por WebUI, CLI y la tool MCP.
# INPUTS: {"path": "str ruta_documento", "destino": "auto|docs|skill", "name": "str opcional", "allow_risky": "bool"}
# OUTPUTS: {"dict": "destino, ruta de salida, nodo creado y enlaces"}
# DEPENDENCIES: [markitdown, brain, tools.vetting]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import logging
import multiprocessing
import re
import threading
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path
from typing import Any, Callable

INGESTIBLE_EXTS = frozenset(
    {".pdf", ".docx", ".pptx", ".xlsx", ".xls", ".html", ".htm", ".csv", ".epub", ".txt", ".md", ".json", ".xml"}
)
VALID_DESTINOS = ("auto", "docs", "skill")
# Conversiones largas que salen del proceso que atiende al usuario (servidor web, gateway).
_SUBPROCESS_EXTS = frozenset({".pdf", ".docx", ".pptx", ".xlsx", ".xls", ".epub"})
_pool: ProcessPoolExecutor | None = None
_pool_lock = threading.Lock()

_STEP_RE = re.compile(r"^\s*(?:\d+[.)]|paso\s+\d+\s*[:.\-)]?)\s+\S", re.IGNORECASE | re.MULTILINE)
_PROC_HEADING_RE = re.compile(
    r"^#{1,4}\s*.*\b(procedimiento|pasos?|flujo de trabajo|workflow|instrucciones|"
    r"tutorial|how[- ]to|guía paso|metodología|receta)\b",
    re.IGNORECASE | re.MULTILINE,
)
_LOGGER = logging.getLogger("atlasgeo.ingest")


class IngestError(RuntimeError):
    """Fallo controlado de ingesta (dependencia, formato, destino inválido o revisión de seguridad).

    ``revision_lines`` trae el reporte legible cuando el documento se rechaza por prompt-injection."""

    def __init__(self, message: str, *, revision_lines: list[str] | None = None) -> None:
        super().__init__(message)
        self.revision_lines = revision_lines or []


def is_ingestible(path: str | Path) -> bool:
    return Path(path).suffix.lower() in INGESTIBLE_EXTS


def classify_markdown(text: str) -> tuple[str, dict[str, int]]:
    """Decide 'skill' (procedimiento ejecutable) o 'docs' (normas/teoria).

    Heuristica sin LLM: muchos pasos numerados + encabezados de procedimiento
    o bloques de codigo => skill. Devuelve tambien las señales usadas."""
    steps = len(_STEP_RE.findall(text))
    headings = len(_PROC_HEADING_RE.findall(text))
    code_blocks = text.count("```") // 2
    signals = {"steps": steps, "proc_headings": headings, "code_blocks": code_blocks}
    is_skill = (steps >= 4 and (headings >= 1 or code_blocks >= 1)) or (headings >= 2 and steps >= 3)
    return ("skill" if is_skill else "docs"), signals


def _markitdown_text(path: str) -> str:
    try:
        from markitdown import MarkItDown
    except ImportError as exc:  # pragma: no cover - markitdown es dependencia base
        raise IngestError("falta la dependencia 'markitdown' (uv sync)") from exc
    return MarkItDown().convert(path).text_content


def _converter_pool() -> ProcessPoolExecutor:
    """Un solo proceso conversor, creado al primer uso y reutilizado (importar MarkItDown cuesta segundos)."""
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))
        return _pool


def _discard_pool() -> None:
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.shutdown(wait=False, cancel_futures=True)
        _pool = None


def _default_converter(path: Path) -> str:
    if path.suffix.lower() not in _SUBPROCESS_EXTS:
        return _markitdown_text(str(path))
    try:
        return _converter_pool().submit(_markitdown_text, str(path)).result()
    except BrokenProcessPool as exc:   # el conversor murió (memoria, archivo corrupto): el siguiente arranca otro
        _discard_pool()
        raise IngestError(f"el conversor se detuvo procesando '{path.name}'") from exc


def _slug(text: str) -> str:
    text = re.sub(r"[^a-z0-9_\- ]+", "", text.lower())
    return re.sub(r"[\s\-]+", "_", text.strip()) or "documento"


def _description(text: str) -> str:
    for line in text.splitlines():
        line = line.strip().lstrip("#").strip()
        if len(line) > 8:
            return line[:200]
    return "Documento convertido por AtlasGeo AI"


def read_markdown(
    path: str | Path, *, converter: Callable[[Path], str] | None = None, allow_risky: bool = False,
) -> str:
    """Convierte UN documento a Markdown (MarkItDown, local) y lo revisa antes de entregarlo.

    Punto único de conversión de convertir, ingerir y destilar: el texto que va a leer el LLM pasa
    siempre por la revisión de prompt-injection (`tools.vetting`). Con hallazgos y sin
    ``allow_risky`` (decisión del usuario, nunca del LLM) lanza IngestError con el reporte."""
    from atlasgeo_ai.tools import vetting

    src = Path(path)
    if not src.is_file():
        raise IngestError(f"archivo no encontrado: {src}")
    if not is_ingestible(src):
        raise IngestError(f"formato '{src.suffix}' no soportado (soportados: {', '.join(sorted(INGESTIBLE_EXTS))})")
    try:
        markdown = (converter or _default_converter)(src)
    except IngestError:
        raise
    except Exception as exc:  # noqa: BLE001 - MarkItDown lanza errores variados por formato
        raise IngestError(f"no se pudo convertir '{src.name}': {type(exc).__name__}: {exc}") from exc
    if not markdown or not markdown.strip():
        raise IngestError(f"'{src.name}' no produjo texto (¿PDF escaneado sin OCR?)")
    review = vetting.vet_text(markdown, src.name)
    if review["verdict"] != "ok" and not allow_risky:
        raise IngestError(
            f"'{src.name}' no se guardó: tiene frases sospechosas de prompt-injection "
            "(permite hallazgos sospechosos solo si confías en el origen)",
            revision_lines=vetting.format_report(review),
        )
    return markdown


def _skill_markdown(markdown: str, slug: str) -> str:
    """SKILL.md con UNA sola cabecera: conserva la del documento y agrega solo `name`/`description` si faltan."""
    from atlasgeo_ai.brain.importer import front_matter

    meta, body = front_matter(markdown)
    missing = [f"{key}: {value}" for key, value in (("name", slug), ("description", _description(body)))
               if not meta.get(key)]
    if not meta:
        return "---\n" + "\n".join(missing) + "\n---\n\n" + markdown
    if not missing:
        return markdown
    first_break = markdown.index("\n") + 1   # tras el '---' de apertura
    return markdown[:first_break] + "\n".join(missing) + "\n" + markdown[first_break:]


def _write_skill(markdown: str, slug: str, source: str, skills_dir: Path | None) -> dict[str, Any]:
    from atlasgeo_ai.brain.importer import front_matter
    from atlasgeo_ai.paths import user_skills_dir
    from atlasgeo_ai.tools.config_store import AtlasConfig

    root = (Path(skills_dir) if skills_dir else user_skills_dir()) / slug
    root.mkdir(parents=True, exist_ok=True)
    skill_md = root / "SKILL.md"
    updated = skill_md.is_file()   # misma skill subida de nuevo: se reemplaza, no se duplica
    skill_md.write_text(_skill_markdown(markdown, slug), encoding="utf-8")
    node_id = None
    if skills_dir is None:  # solo registra en la config real, no en pruebas con carpeta temporal
        AtlasConfig().register_skill(slug, path=str(root), source=source)
        from atlasgeo_ai.brain.hooks import learn_installed

        meta, body = front_matter(markdown)
        node_id = learn_installed("skill", slug, source=source,
                                  description=meta.get("description") or _description(body), body=body)
    return {"skill": slug, "path": str(skill_md), "node_id": node_id, "actualizada": updated}


def _write_docs(markdown: str, name: str, source: str, vault: Any, docs_root: Path | None,
                base: bool = False) -> dict[str, Any]:
    if vault is None:
        # Por defecto el documento entra al CEREBRO (aprendizaje; al BASE solo con base=True); la ruta con
        # `vault` explícito es la vieja bóveda de notas (solo para exportar/compat).
        from atlasgeo_ai.brain.vault_adapter import BrainVault

        out = BrainVault(_LOGGER).ingest_text(markdown, name, source=source, layer="base" if base else None)
        return {**out, "node_id": out["full_doc"]}
    return vault.ingest_text(markdown, name, source=source, dest_root=Path(docs_root) if docs_root else None)


def ingest_file(
    path: str | Path,
    *,
    destino: str = "auto",
    name: str | None = None,
    fallback_name: str | None = None,
    vault: Any = None,
    converter: Callable[[Path], str] | None = None,
    skills_dir: Path | None = None,
    docs_root: Path | None = None,
    base: bool = False,
    allow_risky: bool = False,
) -> dict[str, Any]:
    """Convierte, revisa y guarda UN documento. Lanza IngestError si no se puede.

    Nombre: `name` (el usuario lo eligió) > `name:` de la cabecera, solo en skills (su identidad: subirla de
    nuevo la actualiza aunque el archivo se llame distinto) > `fallback_name` (nombre único de una tanda) >
    nombre del archivo.

    `base=True` (solo desde un checkout del código) lo guarda en el cerebro BASE; por defecto va al de aprendizaje.
    El resultado trae `node_id` (nodo creado en el cerebro) y `links` (destinos de sus [[enlaces]])."""
    from atlasgeo_ai.brain.importer import WIKILINK, front_matter

    if destino not in VALID_DESTINOS:
        raise IngestError(f"destino inválido '{destino}' (usa: {', '.join(VALID_DESTINOS)})")
    src = Path(path)
    markdown = read_markdown(src, converter=converter, allow_risky=allow_risky)

    signals: dict[str, int] = {}
    resolved = destino
    if destino == "auto":
        resolved, signals = classify_markdown(markdown)

    if resolved == "skill":
        declared = front_matter(markdown)[0].get("name")
        out = _write_skill(markdown, _slug(name or declared or fallback_name or src.stem), str(src), skills_dir)
    else:
        out = _write_docs(markdown, _slug(name or fallback_name or src.stem), str(src), vault, docs_root, base)

    return {
        "file": src.name,
        "destino": resolved,
        "clasificado_auto": destino == "auto",
        "signals": signals,
        "caracteres": len(markdown),
        "links": sorted({t.strip() for t in WIKILINK.findall(markdown)}),
        **out,
    }


def convert_to_markdown(
    path: str | Path,
    out_dir: str | Path,
    *,
    name: str | None = None,
    converter: Callable[[Path], str] | None = None,
    allow_risky: bool = False,
) -> dict[str, Any]:
    """Convierte UN documento a Markdown y lo guarda en `out_dir` SIN tocar el cerebro.

    Para cuando el usuario solo quiere el texto (el LLM lee el .md, no el binario). Lanza IngestError."""
    src = Path(path)
    markdown = read_markdown(src, converter=converter, allow_risky=allow_risky)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    dest = out / f"{_slug(name or src.stem)}.md"
    dest.write_text(markdown, encoding="utf-8")
    return {
        "file": src.name, "destino": "markdown", "path": str(dest), "caracteres": len(markdown),
        "tokens_aprox": len(markdown) // 4,   # criterio practico: ~4 caracteres por token
        "preview": markdown[:3000],
    }


def expand_paths(paths: list[str | Path]) -> list[Path]:
    """Archivos a ingerir: los sueltos tal cual y, de cada carpeta, sus documentos legibles (recursivo),
    sin carpetas ni archivos ocultos (`.obsidian`, `.git`, `.trash`)."""
    out: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if not p.is_dir():
            out.append(p)
            continue
        for f in sorted(p.rglob("*")):
            rel = f.relative_to(p).parts
            if f.is_file() and is_ingestible(f) and not any(part.startswith(".") for part in rel):
                out.append(f)
    return out


def unique_names(paths: list[Path]) -> list[str]:
    """Nombre de salida por archivo: su nombre, o `<carpeta>_<nombre>` si otro archivo de la tanda se llama igual
    (dos README.md de subcarpetas distintas no deben pisarse en el cerebro)."""
    stems = [_slug(p.stem) for p in paths]
    repeated = {s for s in stems if stems.count(s) > 1}
    return [_slug(f"{p.parent.name}_{p.stem}") if s in repeated else s for p, s in zip(paths, stems)]


def link_results(results: list[dict[str, Any]], *, base: bool = False) -> int:
    """Convierte los [[enlaces]] entre documentos de una misma tanda en conexiones `related` del cerebro.

    Un enlace se resuelve por el nombre del archivo destino (sin extensión ni carpeta); los que apuntan
    fuera de la tanda se ignoran. Anota en cada resultado cuántas conexiones salieron de él."""
    from atlasgeo_ai.brain import get_brain
    from atlasgeo_ai.brain.store import slugify

    by_key: dict[str, str] = {}
    for r in results:
        if r.get("ok") and r.get("node_id"):
            by_key[slugify(Path(r["file"]).stem)] = r["node_id"]
            for key in ("nombre", "skill"):
                if r.get(key):
                    by_key[slugify(r[key])] = r["node_id"]
    if len(by_key) < 2:
        return 0
    brain = get_brain()
    total = 0
    for r in results:
        src = r.get("node_id") if r.get("ok") else None
        made = 0
        for target in r.get("links") or []:
            dst = by_key.get(slugify(target.split("/")[-1]))
            if not (src and dst and dst != src):
                continue
            # La arista va a la capa del nodo origen: en una tanda al BASE los docs van al BASE y las skills a
            # APRENDIZAJE, y una arista del BASE hacia una skill de APRENDIZAJE quedaria colgando.
            layer = "base" if base and brain.layer("base").get_node(src) is not None else None
            try:
                brain.link(src, dst, "related", accumulate=False, layer=layer)
            except ValueError:
                continue
            made += 1
        if made:
            r["enlaces"] = made
        total += made
    return total


def ingest_many(paths: list[str | Path], **kw: Any) -> list[dict[str, Any]]:
    """Ingiere varios archivos y une sus [[enlaces]] en el cerebro; un fallo no detiene a los demás.

    Con un solo archivo respeta `name`; con varios, cada uno recibe un nombre único (`unique_names`)."""
    files = [Path(p) for p in paths]
    name = kw.pop("name", None)
    explicit = bool(name) and len(files) == 1
    names = [name] if explicit else unique_names(files)
    results: list[dict[str, Any]] = []
    for p, out_name in zip(files, names):
        naming = {"name": out_name} if explicit else {"fallback_name": out_name}
        try:
            results.append({"ok": True, "nombre": out_name, **ingest_file(p, **naming, **kw)})
        except IngestError as exc:
            results.append({"ok": False, "file": p.name, "error": str(exc), "revision_lines": exc.revision_lines})
    if kw.get("vault") is None and kw.get("skills_dir") is None:
        link_results(results, base=bool(kw.get("base")))
    return results
