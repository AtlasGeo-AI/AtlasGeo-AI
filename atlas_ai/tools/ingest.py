# ==============================================================================
# SCRIPT_ID: tools_ingest
# DESCRIPTION: Ingesta automatica de documentos (F2): convierte Word/PDF/Excel/
#   PowerPoint/HTML a Markdown con MarkItDown, LOCALMENTE y sin LLM (cero
#   tokens), y lo guarda donde corresponde segun su contenido y el modo:
#   - normas/teoria -> Docs del cerebro de APRENDIZAJE (con --base y en modo development, al BASE),
#   - procedimiento ejecutable -> skill en ~/.atlasai/skills/<nombre>/SKILL.md.
#   La clasificacion es heuristica (pasos numerados, encabezados de
#   procedimiento, bloques de codigo). Reutilizado por WebUI, CLI y la tool MCP.
# INPUTS: {"path": "str ruta_documento", "destino": "auto|docs|skill", "name": "str opcional"}
# OUTPUTS: {"dict": "destino, ruta de salida, notas creadas"}
# DEPENDENCIES: [markitdown, gateway.vault, tools.knowledge, tools.resources]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Callable

INGESTIBLE_EXTS = frozenset(
    {".pdf", ".docx", ".pptx", ".xlsx", ".xls", ".html", ".htm", ".csv", ".epub", ".txt", ".md", ".json", ".xml"}
)
VALID_DESTINOS = ("auto", "docs", "skill")

_STEP_RE = re.compile(r"^\s*(?:\d+[.)]|paso\s+\d+\s*[:.\-)]?)\s+\S", re.IGNORECASE | re.MULTILINE)
_PROC_HEADING_RE = re.compile(
    r"^#{1,4}\s*.*\b(procedimiento|pasos?|flujo de trabajo|workflow|instrucciones|"
    r"tutorial|how[- ]to|guía paso|metodología|receta)\b",
    re.IGNORECASE | re.MULTILINE,
)
_LOGGER = logging.getLogger("atlas.ingest")


class IngestError(RuntimeError):
    """Fallo controlado de ingesta (dependencia, formato o destino inválido)."""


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


def _default_converter(path: Path) -> str:
    try:
        from markitdown import MarkItDown
    except ImportError as exc:  # pragma: no cover - markitdown es dependencia base
        raise IngestError("falta la dependencia 'markitdown' (uv sync)") from exc
    return MarkItDown().convert(str(path)).text_content


def _slug(text: str) -> str:
    text = re.sub(r"[^a-z0-9_\- ]+", "", text.lower())
    return re.sub(r"[\s\-]+", "_", text.strip()) or "documento"


def _description(text: str) -> str:
    for line in text.splitlines():
        line = line.strip().lstrip("#").strip()
        if len(line) > 8:
            return line[:200]
    return "Documento convertido por AtlasAI"


def _write_skill(markdown: str, slug: str, source: str, skills_dir: Path | None) -> dict[str, Any]:
    from atlas_ai.paths import user_skills_dir
    from atlas_ai.tools.config_store import AtlasConfig

    root = (Path(skills_dir) if skills_dir else user_skills_dir()) / slug
    root.mkdir(parents=True, exist_ok=True)
    skill_md = root / "SKILL.md"
    front = f"---\nname: {slug}\ndescription: {_description(markdown)}\n---\n\n"
    skill_md.write_text(front + markdown, encoding="utf-8")
    if skills_dir is None:  # solo registra en la config real, no en pruebas con carpeta temporal
        AtlasConfig().register_skill(slug, path=str(root), source=source)
        from atlas_ai.brain.hooks import learn_installed

        learn_installed("skill", slug, source=source, description=_description(markdown), body=markdown)
    return {"skill": slug, "path": str(skill_md)}


def _write_docs(markdown: str, name: str, source: str, vault: Any, mode: str, docs_root: Path | None,
                base: bool = False) -> dict[str, Any]:
    if vault is None:
        # Por defecto el documento entra al CEREBRO (capa segun el modo); la ruta con
        # `vault` explícito es la vieja bóveda de Obsidian (solo para exportar/compat).
        from atlas_ai.brain.vault_adapter import BrainVault

        return BrainVault(_LOGGER).ingest_text(markdown, name, source=source, layer="base" if base else None)
    if mode == "production":
        from atlas_ai.paths import brain_learning_dir

        return vault.ingest_text(
            markdown, name, source=source,
            dest_root=Path(docs_root) if docs_root else brain_learning_dir() / "docs",
            update_index=False,
        )
    return vault.ingest_text(markdown, name, source=source, dest_root=Path(docs_root) if docs_root else None)


def ingest_file(
    path: str | Path,
    *,
    destino: str = "auto",
    name: str | None = None,
    vault: Any = None,
    mode: str | None = None,
    converter: Callable[[Path], str] | None = None,
    skills_dir: Path | None = None,
    docs_root: Path | None = None,
    base: bool = False,
) -> dict[str, Any]:
    """Convierte y guarda UN documento. Lanza IngestError si no se puede.

    `base=True` (solo desarrollo) lo guarda en el cerebro BASE; por defecto va al de aprendizaje."""
    src = Path(path)
    if destino not in VALID_DESTINOS:
        raise IngestError(f"destino inválido '{destino}' (usa: {', '.join(VALID_DESTINOS)})")
    if not src.is_file():
        raise IngestError(f"archivo no encontrado: {src}")
    if not is_ingestible(src):
        raise IngestError(
            f"formato '{src.suffix}' no soportado (soportados: {', '.join(sorted(INGESTIBLE_EXTS))})"
        )

    try:
        markdown = (converter or _default_converter)(src)
    except IngestError:
        raise
    except Exception as exc:  # noqa: BLE001 - MarkItDown lanza errores variados por formato
        raise IngestError(f"no se pudo convertir '{src.name}': {type(exc).__name__}: {exc}") from exc
    if not markdown or not markdown.strip():
        raise IngestError(f"'{src.name}' no produjo texto (¿PDF escaneado sin OCR?)")

    signals: dict[str, int] = {}
    resolved = destino
    if destino == "auto":
        resolved, signals = classify_markdown(markdown)

    if mode is None:
        from atlas_ai.tools.knowledge import get_mode

        mode = get_mode()

    stem = _slug(name or src.stem)
    if resolved == "skill":
        out = _write_skill(markdown, stem, str(src), skills_dir)
    else:
        out = _write_docs(markdown, stem, str(src), vault, mode, docs_root, base)

    return {
        "file": src.name,
        "destino": resolved,
        "clasificado_auto": destino == "auto",
        "signals": signals,
        "modo": mode,
        "caracteres": len(markdown),
        **out,
    }


def convert_to_markdown(
    path: str | Path,
    out_dir: str | Path,
    *,
    name: str | None = None,
    converter: Callable[[Path], str] | None = None,
) -> dict[str, Any]:
    """Convierte UN documento a Markdown y lo guarda en `out_dir` SIN tocar el cerebro.

    Para cuando el usuario solo quiere el texto (el LLM lee el .md, no el binario). Lanza IngestError."""
    src = Path(path)
    if not src.is_file():
        raise IngestError(f"archivo no encontrado: {src}")
    if not is_ingestible(src):
        raise IngestError(f"formato '{src.suffix}' no soportado (soportados: {', '.join(sorted(INGESTIBLE_EXTS))})")
    try:
        markdown = (converter or _default_converter)(src)
    except IngestError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise IngestError(f"no se pudo convertir '{src.name}': {type(exc).__name__}: {exc}") from exc
    if not markdown or not markdown.strip():
        raise IngestError(f"'{src.name}' no produjo texto (¿PDF escaneado sin OCR?)")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    dest = out / f"{_slug(name or src.stem)}.md"
    dest.write_text(markdown, encoding="utf-8")
    return {
        "file": src.name, "destino": "markdown", "path": str(dest), "caracteres": len(markdown),
        "tokens_aprox": len(markdown) // 4,   # criterio practico: ~4 caracteres por token
        "preview": markdown[:3000],
    }


def ingest_many(paths: list[str | Path], **kw: Any) -> list[dict[str, Any]]:
    """Ingiere varios archivos; un fallo no detiene a los demás (queda en 'error')."""
    results: list[dict[str, Any]] = []
    for p in paths:
        try:
            results.append({"ok": True, **ingest_file(p, **kw)})
        except IngestError as exc:
            results.append({"ok": False, "file": Path(p).name, "error": str(exc)})
    return results
