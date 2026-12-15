"""Lectura de Markdown para el cerebro: cabecera `---`, enlaces [[...]] y secciones por titulo."""

from __future__ import annotations

import re

WIKILINK = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")
_FRONT = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.DOTALL)
_HEADING_RE = re.compile(r"^(#{2,6})\s+(.+?)\s*$", re.MULTILINE)


def front_matter(text: str) -> tuple[dict[str, str], str]:
    """Cabecera `---` simple (clave: valor) y el cuerpo sin ella; sin cabecera devuelve ({}, texto)."""
    m = _FRONT.match(text)
    if not m:
        return {}, text
    meta: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    return meta, text[m.end():]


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
