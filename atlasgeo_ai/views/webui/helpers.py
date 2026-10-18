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


def stat_bars(rows: list[tuple[str, float, float, str]], tone: str = "") -> str:
    """Barras horizontales de estadística: (etiqueta, valor, parte_con_error, texto).
    Mismo marcado que static/js/stats.js, para vistas que se renderizan en servidor."""
    if not rows:
        return empty("Aún sin datos registrados.")
    top = max([r[1] for r in rows] + [1])
    out = []
    for label, val, bad, txt in rows:
        w = max(3, round(100 * val / top))
        wb = round(100 * min(bad, val) / val) if val else 0
        fill = f"bar-fill {tone}".strip()
        bad_html = f'<i class="bar-bad" style="width:{wb}%"></i>' if wb else ""
        out.append(
            f'<div class="bar-row" title="{esc(label)}"><span class="bar-label">{esc(label)}</span>'
            f'<span class="bar-track"><span class="{fill}" style="width:{w}%">{bad_html}</span></span>'
            f'<span class="bar-val">{esc(txt)}</span></div>'
        )
    return f'<div class="bars">{"".join(out)}</div>'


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
        fname = esc(f["name"])
        label = f.get("label", fname)
        if f["type"] == "select":
            opts = "".join(
                f'<option value="{esc(o[0])}">{esc(o[1])}</option>' for o in f["options"]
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
    note_html = f'<p class="sub">{esc(note)}</p>' if note else ""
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
    from atlasgeo_ai.views.webui.icons import GLYPHS, SVG_BODY

    if name in GLYPHS:
        return f'<span class="material-symbols-outlined">{GLYPHS[name]}</span>'
    body = SVG_BODY.get(name, SVG_BODY.get("system", ""))
    return ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
            f"{body}</svg>")


def pending_alerts(state: dict[str, Any]) -> list[dict[str, str]]:
    """Calcula la lista de elementos pendientes de configuración o instalación."""
    s = state.get("system") or {}
    g = state.get("graphify") or {}
    pgs = state.get("postgis_conns") or []
    alerts: list[dict[str, str]] = []

    # 1. Git / GitHub
    if not s.get("git"):
        alerts.append({
            "key": "git",
            "icon": "terminal",
            "title": "Git / GitHub no detectado",
            "desc": (
                'Git no está instalado o no se encuentra en el PATH. Instale Git para esta operación '
                '(<a href="https://git-scm.com/" target="_blank" class="alert-link">git-scm.com</a> '
                'o GitHub Desktop) para clonar y actualizar MCPs y Skills remotos.'
            ),
            "level": "warn",
        })

    # 2. (Obsidian ya NO es requisito: la memoria vive en el cerebro propio de AtlasGeo.)

    # 3. PostGIS
    if not pgs:
        alerts.append({
            "key": "postgis",
            "icon": "database",
            "title": "PostGIS: Conexión y credenciales pendientes",
            "desc": (
                'Sin conexiones PostGIS configuradas. Registre una conexión con host, usuario, '
                'contraseña y base de datos en la pestaña <b>Bases de datos</b> o con '
                '<code>atlasgeo postgis add</code> para habilitar consultas espaciales en PostgreSQL.'
            ),
            "level": "info",
        })
    else:
        missing_pw = [p["name"] for p in pgs if not p.get("password_set")]
        if missing_pw:
            alerts.append({
                "key": "postgis_pw",
                "icon": "password",
                "title": f"PostGIS: Contraseña pendiente ({', '.join(missing_pw)})",
                "desc": (
                    f'La(s) conexión(es) <code>{esc(", ".join(missing_pw))}</code> no tienen contraseña '
                    'configurada. Edítelas en la pestaña <b>Bases de datos</b> para permitir consultas.'
                ),
                "level": "warn",
            })

    # 4. Graphify
    if not g.get("available") and not s.get("graphify_bin"):
        alerts.append({
            "key": "graphify",
            "icon": "hub",
            "title": "Graphify CLI no instalado",
            "desc": (
                'Graphify no está disponible en el PATH. Instálelo con <code>uv tool install graphifyy</code> '
                'para indexar y consultar el grafo de conocimiento.'
            ),
            "level": "info",
        })

    # 5. uv
    if not s.get("uv"):
        alerts.append({
            "key": "uv",
            "icon": "bolt",
            "title": "Gestor uv no detectado",
            "desc": (
                'Se recomienda instalar uv (<a href="https://docs.astral.sh/uv/" target="_blank" '
                'class="alert-link">docs.astral.sh/uv</a>) para sincronizar dependencias de forma ultrarrápida.'
            ),
            "level": "info",
        })

    return alerts


def render_pending_alerts(state: dict[str, Any]) -> str:
    """Renderiza el bloque de avisos de configuraciones o instalaciones pendientes."""
    alerts = pending_alerts(state)
    if not alerts:
        return ""

    items_html = "".join(
        f"""<li class="alert-item {a['level']}">
          <span class="material-symbols-outlined">{esc(a['icon'])}</span>
          <div class="alert-content">
            <strong>{esc(a['title'])}:</strong> <span class="desc">{a['desc']}</span>
          </div>
        </li>"""
        for a in alerts
    )

    has_warn = any(a["level"] == "warn" for a in alerts)
    cls = "warn" if has_warn else "info"

    return f"""
<div class="alert-box {cls}">
  <div class="alert-title">
    <span class="material-symbols-outlined">{'warning' if has_warn else 'info'}</span>
    Configuración / Instalaciones pendientes ({len(alerts)})
  </div>
  <ul class="alert-list">
    {items_html}
  </ul>
</div>
"""