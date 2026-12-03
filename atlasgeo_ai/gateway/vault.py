# ==============================================================================
# SCRIPT_ID: gateway_vault
# DESCRIPTION: Gestión de la bóveda de Obsidian (Fase 3 - Memoria del agente).
#   VaultManager: crea automáticamente la estructura AtlasGeo AI/{Logs,Scripts,
#   Memoria, Docs} registra ejecuciones (lineage), fichas de scripts y
#   documentos ingeridos (MarkItDown -> markdown -> notas pequeñas por sección).
# INPUTS: {"logger": "Logger", "vault_path": "str ruta_vault (opcional)"}
# OUTPUTS: {"VaultManager": "métodos ensure_structure/log_execution/log_script/ingest_document"}
# DEPENDENCIES: [markitdown, gateway.config]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import json
import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from atlasgeo_ai.gateway.config import OBSIDIAN_VAULT_PATH

# Estructura de carpetas creada automáticamente dentro del vault.
STRUCTURE: dict[str, tuple[str, ...]] = {
    "logs": ("AtlasGeo AI", "Logs"),
    "scripts": ("AtlasGeo AI", "Scripts"),
    "memoria": ("AtlasGeo AI", "Memoria"),
    "docs": ("AtlasGeo AI", "Docs"),
}

# Notas índice creadas junto a cada carpeta (persisten en git).
INDEX_NOTES: dict[str, tuple[str, str]] = {
    "logs": ("_indice_logs.md", "Índice de ejecuciones (lineage)"),
    "scripts": ("_indice_scripts.md", "Índice de fichas de scripts"),
    "memoria": ("_indice_memoria.md", "Índice de lecciones y memoria"),
    "docs": ("_indice_docs.md", "Índice de documentos ingeridos"),
}

_MD_MIN_SECTION = 40  # longitud mínima de una sección para crear nota propia


def _slugify(text: str) -> str:
    text = re.sub(r"[^a-z0-9_\- ]+", "", text.lower())
    text = re.sub(r"[\s\-]+", "_", text.strip())
    return text or "sin_titulo"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


class VaultManager:
    """Acceso local a la bóveda: estructura, lineage, fichas e ingesta."""

    def __init__(self, logger: Any, vault_path: str | None = None) -> None:
        self.logger = logger
        self.vault = Path(vault_path or OBSIDIAN_VAULT_PATH).resolve()

    def _is_learning_vault(self) -> bool:
        from atlasgeo_ai.paths import brain_learning_dir
        return self.vault == brain_learning_dir().resolve()

    # ------------------------------------------------------------- Rutas

    def _key_parts(self, key: str) -> tuple[str, ...]:
        if self._is_learning_vault():
            return (key.lower(),)
        # Bóveda personalizada (vault_path del config): estructura AtlasGeo AI/<Seccion>
        sub_name = {"logs": "Logs", "scripts": "Scripts", "memoria": "Memoria", "docs": "Docs"}.get(key, key.capitalize())
        return ("AtlasGeo AI", sub_name)

    @property
    def logs_dir(self) -> Path:
        if self._is_learning_vault():
            from atlasgeo_ai.paths import logs_dir
            return logs_dir()
        return self.vault.joinpath(*self._key_parts("logs"))

    @property
    def scripts_dir(self) -> Path:
        return self.vault.joinpath(*self._key_parts("scripts"))

    @property
    def memoria_dir(self) -> Path:
        return self.vault.joinpath(*self._key_parts("memoria"))

    @property
    def docs_dir(self) -> Path:
        return self.vault.joinpath(*self._key_parts("docs"))

    def _key_dir(self, key: str) -> Path:
        if key == "logs" and self._is_learning_vault():
            from atlasgeo_ai.paths import logs_dir
            return logs_dir()
        return self.vault.joinpath(*self._key_parts(key))

    def _index_path(self, key: str) -> Path:
        fname, _ = INDEX_NOTES[key]
        return self._key_dir(key) / fname

    # ---------------------------------------------------- Estructura

    def ensure_structure(self) -> dict[str, Any]:
        """Crea carpetas e índices faltantes (idempotente). Devuelve reporte."""
        created_dirs: list[str] = []
        created_notes: list[str] = []
        keys = ("scripts", "memoria", "docs") if self._is_learning_vault() else list(INDEX_NOTES)
        for key in keys:
            fname, title = INDEX_NOTES[key]
            d = self._key_dir(key)
            if not d.exists():
                d.mkdir(parents=True, exist_ok=True)
                created_dirs.append(str(d))
            index = self._index_path(key)
            if not index.exists():
                index.write_text(f"# {title}\n\n", encoding="utf-8")
                created_notes.append(str(index))
        if created_dirs or created_notes:
            self.logger.info(
                "[vault] estructura asegurada en %s (dirs: %s, índices: %s)", self.vault, len(created_dirs), len(created_notes)
            )
        return {
            "vault": str(self.vault),
            "created_dirs": created_dirs,
            "created_index_notes": created_notes,
            "structure": {k: "/".join(v) for k, v in STRUCTURE.items()},
        }

    def _append_index(self, key: str, line: str) -> None:
        index = self._index_path(key)
        index.parent.mkdir(parents=True, exist_ok=True)
        if not index.exists():
            _, title = INDEX_NOTES[key]
            index.write_text(f"# {title}\n\n", encoding="utf-8")
        with index.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    # ---------------------------------------------------- Lineage (REGLA 3.1)

    def log_execution(
        self,
        *,
        task: str,
        status: str,
        summary: str,
        sources: list[str] | None = None,
        params: dict[str, Any] | None = None,
        script: str | None = None,
        duration_seconds: float | None = None,
        tags: list[str] | None = None,
        memory_note: str | None = None,
        script_id: str | None = None,      # sin grafo no hay nodo de script al que enlazar (lo usa el cerebro)
        server: str | None = None,         # idem: programa del que trata la leccion o el error
    ) -> str:
        """Escribe una nota de ejecución en AtlasGeo AI/Logs/ y la indexa.

        Cumple REGLA 3.1: fuentes, parámetros, script exacto, métricas.
        Si memory_note se da, también se guarda en AtlasGeo AI/Memoria/.
        """
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        stem = f"{stamp}_{_slugify(task)[:48]}"
        note_path = self.logs_dir / f"{stem}.md"
        note_path.parent.mkdir(parents=True, exist_ok=True)

        lines = [
            "---",
            f"fecha: {_now()}",
            f"tarea: {task}",
            f"estado: {status}",
            f"tags: [{', '.join(tags or [])}]",
            "---",
            "",
            f"# {task}",
            "",
            "## Resumen",
            f"{summary}",
            "",
        ]
        if sources:
            lines += ["## Fuentes", ""] + [f"- {s}" for s in sources] + [""]
        if params:
            lines += ["## Parámetros", "", "| clave | valor |", "| --- | --- |"]
            lines += [f"| {k} | {json.dumps(v, ensure_ascii=False)} |" for k, v in params.items()]
            lines += [""]
        if script:
            lines += ["## Script / Consulta exacta", "", "```", script.rstrip(), "```", ""]
        if duration_seconds is not None:
            lines += ["## Métricas", "", f"- Duración: {duration_seconds:.2f} s", ""]
        if memory_note:
            lines += ["## Contexto para próximas sesiones", "", memory_note, ""]

        note_path.write_text("\n".join(lines), encoding="utf-8")
        self._append_index(
            "logs",
            f"- [[{stem}]] — {task} ({status}) · {_now()}",
        )
        self.logger.info("[vault] ejecución registrada en %s", note_path)

        if memory_note:
            self._append_memory(task, memory_note, tags)

        return str(note_path)

    def _append_memory(self, topic: str, note: str, tags: list[str] | None) -> str:
        stem = _slugify(topic)[:48]
        mem_path = self.memoria_dir / f"{stem}.md"
        mem_path.parent.mkdir(parents=True, exist_ok=True)
        block = (
            f"\n## {_now()} — {topic}\n\n{note}\n"
        )
        if mem_path.exists():
            with mem_path.open("a", encoding="utf-8") as fh:
                fh.write(block)
        else:
            mem_path.write_text(f"# {topic}\n\n> {', '.join(tags or [])}\n\n{note}\n", encoding="utf-8")
        self._append_index("memoria", f"- [[{stem}]] — {topic}")
        return str(mem_path)

    # ------------------------------------------------ Fichas de scripts (REGLA 4.2)

    def log_script(
        self,
        *,
        script_id: str,
        server: str,
        script_path: str,
        description: str,
        dependencies: list[str] | None = None,
        code: str | None = None,
    ) -> str:
        """Crea la ficha de un script persistido en AtlasGeo AI/Scripts/<server>/."""
        ficha_dir = self.scripts_dir / server
        ficha_dir.mkdir(parents=True, exist_ok=True)
        ficha = ficha_dir / f"{script_id}.md"

        lines = [
            f"# {script_id}",
            "",
            f"- servidor: `{server}`",
            f"- fecha: {_now()}",
            f"- ruta: `{script_path}`",
            f"- descripción: {description}",
            f"- dependencias: {', '.join(dependencies or [])}",
            "",
        ]
        if code:
            lines += ["## Código", "", "```python", code.rstrip(), "```", ""]
        ficha.write_text("\n".join(lines), encoding="utf-8")
        self._append_index(
            "scripts", f"- [[{server}/{script_id}]] — {script_id} ({server})"
        )
        self.logger.info("[vault] ficha de script '%s' en %s", script_id, ficha)
        return str(ficha)

    # ------------------------------------------------- Ingesta de documentos

    def ingest_document(self, file_path: str, doc_name: str | None = None) -> dict[str, Any]:
        """Convierte un documento a Markdown y lo parte en notas pequeñas.

        Salida en AtlasGeo AI/Docs/<stem>/: el documento completo (<stem>.md) y una
        nota por sección importante (NN_<slug>.md), más un índice local.
        """
        src = Path(file_path)
        if not src.is_file():
            raise FileNotFoundError(f"archivo no encontrado: {src}")

        from markitdown import MarkItDown

        md = MarkItDown()
        content = md.convert(str(src)).text_content
        return self.ingest_text(content, doc_name or src.stem, source=str(src))

    def ingest_text(
        self,
        content: str,
        doc_name: str,
        *,
        source: str = "",
        dest_root: Path | None = None,
        update_index: bool = True,
    ) -> dict[str, Any]:
        """Guarda un Markdown ya convertido como documento + notas por sección.

        ``dest_root`` permite escribir en otra carpeta de docs (p. ej. la del
        cerebro de APRENDIZAJE, ya que el BASE es solo lectura en una instalación del paquete);
        por defecto usa AtlasGeo AI/Docs/ de la bóveda.
        """
        stem = _slugify(doc_name)
        doc_dir = (Path(dest_root) if dest_root else self.docs_dir) / stem
        doc_dir.mkdir(parents=True, exist_ok=True)

        full_note = doc_dir / f"{stem}.md"
        full_note.write_text(content, encoding="utf-8")

        sections = self._split_markdown(content)
        created: list[str] = []
        for i, (title, body) in enumerate(sections, start=1):
            note = doc_dir / f"{i:02d}_{_slugify(title)[:48]}.md"
            note.write_text(f"# {title}\n\n{body}", encoding="utf-8")
            created.append(str(note))

        index = doc_dir / "_indice.md"
        idx_lines = [
            f"# {stem} — notas",
            "",
            f"- [[{stem}]] — documento completo",
        ] + [f"- [[{i:02d}_{_slugify(t)[:48]}]] — {t}" for i, (t, _) in enumerate(sections, start=1)]
        index.write_text("\n".join(idx_lines) + "\n", encoding="utf-8")

        if update_index:
            self._append_index("docs", f"- [[{stem}/_indice]] — {stem} ({len(sections)} notas)")
        self.logger.info("[vault] documento '%s' ingerido (%s secciones) en %s", stem, len(sections), doc_dir)
        return {
            "doc_name": stem,
            "source": source,
            "full_doc": str(full_note),
            "section_notes": created,
            "index": str(index),
            "section_count": len(sections),
        }

    # ------------------------------------------------- Archivado (Fase 8.1)

    async def archive_old_logs(self, older_than_days: int = 30) -> int:
        """Comprime logs antiguos de Logs/ a un .zip en Logs/_archivo/.

        Recorre `self.logs_dir` (notas .md de nivel superior, excluye índices
        `_indice_*` y la propia carpeta `_archivo/`) y selecciona las que su
        `mtime` supera `older_than_days`. Las agrupa en un único
        `archive_YYYYMMDD.zip` (fecha de ejecución; si ya existe de una corrida
        anterior el mismo día, se le añaden entradas) y SOLO borra los .md
        originales después de confirmar que el zip quedó íntegro
        (`zipfile.is_zipfile` + `testzip`). Actualiza `_indice_logs.md`
        quitando las entradas `[[stem]]` ya archivadas y deja una nota con la
        ruta del zip (nunca deja wikilinks rotos).

        Idempotente: si no hay nada que archivar retorna 0 sin tocar el disco.
        Nunca toca `Memoria/` ni `Scripts/` — solo `Logs/`.

        Retorna el número de archivos comprimidos.
        """
        logs_dir = self.logs_dir
        if not logs_dir.is_dir():
            return 0

        cutoff = datetime.now().timestamp() - older_than_days * 86400
        candidates = sorted(
            p for p in logs_dir.glob("*.md")
            if p.is_file() and not p.name.startswith("_") and p.stat().st_mtime < cutoff
        )
        if not candidates:
            return 0

        archive_subdir = logs_dir / "_archivo"
        archive_subdir.mkdir(parents=True, exist_ok=True)
        zip_path = archive_subdir / f"archive_{datetime.now().strftime('%Y%m%d')}.zip"
        mode = "a" if zip_path.exists() else "w"

        with zipfile.ZipFile(zip_path, mode, zipfile.ZIP_DEFLATED) as zf:
            already = set(zf.namelist()) if mode == "a" else set()
            for p in candidates:
                if p.name not in already:
                    zf.write(p, arcname=p.name)

        # Nunca borrar sin antes confirmar que el zip quedó íntegro.
        if not zipfile.is_zipfile(zip_path):
            self.logger.error("[vault] archivado abortado: zip inválido en %s", zip_path)
            return 0
        with zipfile.ZipFile(zip_path) as zf:
            bad_entry = zf.testzip()
            archived_names = set(zf.namelist())
        if bad_entry is not None:
            self.logger.error("[vault] archivado abortado: entrada corrupta '%s' en %s", bad_entry, zip_path)
            return 0

        archived_stems: list[str] = []
        for p in candidates:
            if p.name in archived_names:
                archived_stems.append(p.stem)
                p.unlink(missing_ok=True)

        if archived_stems:
            self._prune_log_index(archived_stems, zip_path)
            self.logger.info(
                "[vault] archivado %s logs (> %s días) en %s", len(archived_stems), older_than_days, zip_path
            )
        return len(archived_stems)

    def _prune_log_index(self, archived_stems: list[str], zip_path: Path) -> None:
        """Quita del índice de Logs las entradas ya archivadas (sin wikilinks
        rotos) y deja una nota apuntando al .zip."""
        index = self._index_path("logs")
        if not index.exists():
            return
        lines = index.read_text(encoding="utf-8").splitlines()
        kept = [ln for ln in lines if not any(f"[[{stem}]]" in ln for stem in archived_stems)]
        try:
            rel_zip = zip_path.relative_to(self.logs_dir).as_posix()
        except ValueError:
            rel_zip = str(zip_path)
        kept.append(f"- Archivado: {len(archived_stems)} notas -> `{rel_zip}` ({_now()})")
        index.write_text("\n".join(kept) + "\n", encoding="utf-8")

    @staticmethod
    def _split_markdown(content: str) -> list[tuple[str, str]]:
        """Divide el markdown por cabeceras H2+ en secciones con contenido útil."""
        lines = content.splitlines()
        sections: list[tuple[str, list[str]]] = []
        current: tuple[str, list[str]] | None = None
        for line in lines:
            m = re.match(r"^(#{1,6})\s+(.*)$", line)
            if m and int(len(m.group(1))) > 1:
                if current:
                    sections.append(current)
                current = (m.group(2).strip() or "Sección", [])
            elif current is not None:
                current[1].append(line)
        if current:
            sections.append(current)

        kept: list[tuple[str, str]] = []
        for title, body in sections:
            text = "\n".join(body).strip()
            if len(text) >= _MD_MIN_SECTION:
                kept.append((title, text))
        return kept
