"""Motor de plantillas Jinja2 para la WebUI de AtlasGeo AI.

Centraliza la configuracion del ``Environment`` (autoescape HTML/XML obligatorio
para prevenir XSS) y expone los helpers de ``helpers.py`` seguros como
``Markup`` para las plantillas de vistas y parciales.
"""

from __future__ import annotations

import functools
from pathlib import Path
from typing import Any, Callable

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

from atlasgeo_ai.views.webui import helpers

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"

_HTML_HELPERS: tuple[Callable[..., str], ...] = (
    helpers.badge,
    helpers.code,
    helpers.empty,
    helpers.stat_bars,
    helpers.filter_input,
    helpers.edit_btn,
    helpers.edit_tpl,
    helpers.icons_svg,
    helpers.render_pending_alerts,
)


def _as_markup(fn: Callable[..., str]) -> Callable[..., Markup]:
    """Envuelve un helper que genera HTML seguro para evitar doble escapado en Jinja2."""

    @functools.wraps(fn)
    def _wrapped(*args: Any, **kwargs: Any) -> Markup:
        return Markup(fn(*args, **kwargs))

    return _wrapped


def create_environment(templates_dir: Path = TEMPLATES_DIR) -> Environment:
    """Crea el entorno Jinja2 de la WebUI con autoescape activo y helpers registrados.
    
    Nota: trim_blocks=False y lstrip_blocks=False para que {% include %} no consuma
    el resto de la plantilla (comportamiento conocido de Jinja2).
    """
    env = Environment(
        loader=FileSystemLoader(str(templates_dir)),
        autoescape=select_autoescape(enabled_extensions=("html", "xml"), default_for_string=True),
        trim_blocks=False,
        lstrip_blocks=False,
    )
    for fn in _HTML_HELPERS:
        env.globals[fn.__name__] = _as_markup(fn)
    env.globals["counts_str"] = helpers.counts_str
    env.globals["esc"] = helpers.esc
    return env


_ENV = create_environment()


def render_template(template_name: str, /, **context: Any) -> str:
    """Renderiza una plantilla relativa a ``TEMPLATES_DIR`` con el contexto dado."""
    return _ENV.get_template(template_name).render(**context)
