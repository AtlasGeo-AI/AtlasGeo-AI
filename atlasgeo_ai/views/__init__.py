"""Contenedor de las capas de presentacion de AtlasGeo AI: - cli/ : vista CLI (common, ux, parser, handlers,
main), dividida por responsabilidad. - webui/ : panel FastAPI (dashboard + consola en vivo), dividido en
vistas modulares que se auto-registran con @view(...). Sin LLM. No importa nada en tiempo de import para
evitar ciclos."""

from __future__ import annotations

__all__ = ["cli", "webui"]