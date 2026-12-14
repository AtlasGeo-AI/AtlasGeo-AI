"""Normalizacion de texto para buscar: minusculas sin tildes y palabras clave comparables.

Lo comparten el cerebro, el catalogo de tareas y el registro de tools; no depende de ningun otro modulo de AtlasGeo.
"""

from __future__ import annotations

import re
import unicodedata

STEM_CHARS = 5          # raiz tosca: 'recortar', 'recorte' y 'recortes' coinciden


def fold(text: str) -> str:
    """`text` en minusculas y sin tildes ni otros diacriticos ('Área' -> 'area')."""
    text = unicodedata.normalize("NFKD", str(text).lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def search_tokens(text: str) -> set[str]:
    """Raices de las palabras de mas de dos letras de `text`, para comparar una consulta con una descripcion."""
    return {w[:STEM_CHARS] for w in re.split(r"\W+", fold(text)) if len(w) > 2}
