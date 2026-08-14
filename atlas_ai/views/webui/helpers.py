# ==============================================================================
# SCRIPT_ID: views_webui_helpers
# DESCRIPTION: Helpers de renderizado para las vistas de la WebUI (escapado,
#   badges, tablas, código, conteos). Sin dependencias.
# INPUTS: {"obj": "cualquier valor"}
# OUTPUTS: {"str": "html seguras"}
# DEPENDENCIES: [stdlib]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from typing import Any

_ESCAPE = {  # noqa: C408
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
}


def esc(value: Any) -> str:
    s = "" if value is None else str(value)
    return "".join(_ESCAPE.get(c, c) for c in s)


def badge(active: bool) -> str:
    return ('<span class="badge ok">activo</span>' if active
            else '<span class="badge off">inactivo</span>')


def pw_badge(has: bool) -> str:
    return '<span class="badge ok">set</span>' if has else '<span class="badge no">no</span>'


def code(value: Any) -> str:
    return f'<code>{esc(value or "-")}</code>'


def counts_str(counts: dict[str, Any]) -> str:
    items = ", ".join(f"{k}:{v}" for k, v in sorted(counts.items()) if v)
    return items or "-"


def empty(text: str) -> str:
    return f'<div class="empty">{esc(text)}</div>'


def icons_svg(name: str) -> str:
    from atlas_ai.views.webui.icons import SVG_BODY

    body = SVG_BODY.get(name, SVG_BODY.get("system", ""))
    return ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
            f"{body}</svg>")