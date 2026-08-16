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


def filter_input(target: str, placeholder: str) -> str:
    """Input de filtro en vivo para una tabla (`data-filter` -> selector de la
    tabla). app.js oculta las filas que no contengan el término."""
    return (f'<input class="filter-input" data-filter="{esc(target)}" '
            f'placeholder="{esc(placeholder)}">')


def edit_btn(kind: str, name: str, label: str = "Editar") -> str:
    """Botón que abre el modal de edición de `name` (usa la plantilla
    `<template data-edit-tpl="kind">` de la misma vista)."""
    return (f'<button class="ghost sm" data-edit="{esc(kind)}" '
            f'data-edit-name="{esc(name)}">{esc(label)}</button>')


def edit_tpl(kind: str, title: str, fields: list[dict[str, Any]], note: str = "") -> str:
    """Plantilla `<template>` de edición. `fields`: lista de dicts con
    {name, label, type('text'|'select'|'password'), placeholder, options}."""
    inputs = []
    for f in fields:
        fname = f["name"]
        label = f.get("label", fname)
        if f["type"] == "select":
            opts = "".join(
                f'<option value="{o[0]}">{esc(o[1])}</option>' for o in f["options"]
            )
            inputs.append(
                f'<label class="edit-field"><span>{esc(label)}</span>'
                f'<select name="{fname}">{opts}</select></label>'
            )
        elif f["type"] == "password":
            inputs.append(
                f'<label class="edit-field"><span>{esc(label)}</span>'
                f'<input type="password" name="{fname}" '
                f'placeholder="{esc(f.get("placeholder", ""))}" autocomplete="off"></label>'
            )
        else:
            inputs.append(
                f'<label class="edit-field"><span>{esc(label)}</span>'
                f'<input name="{fname}" data-edit-field="{fname}" '
                f'placeholder="{esc(f.get("placeholder", ""))}"></label>'
            )
    note_html = f'<p class="sub">{note}</p>' if note else ""
    return (
        f'<template data-edit-tpl="{esc(kind)}">'
        f'<form data-kind="{esc(kind)}" class="edit-form">{note_html}'
        f'<input type="hidden" name="name">'
        f'{"".join(inputs)}'
        f'<button class="primary" style="margin-top:4px">{esc(title)}</button>'
        f'</form></template>'
    )


def icons_svg(name: str) -> str:
    """Ícono del nav: glifo Material Symbols (diseño Stitch) con fallback SVG."""
    from atlas_ai.views.webui.icons import GLYPHS, SVG_BODY

    if name in GLYPHS:
        return f'<span class="material-symbols-outlined">{GLYPHS[name]}</span>'
    body = SVG_BODY.get(name, SVG_BODY.get("system", ""))
    return ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
            f"{body}</svg>")