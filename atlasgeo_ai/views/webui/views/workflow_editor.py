"""La pestaña Workflows como una aplicacion de dibujo (al estilo draw.io): barra de menus (Archivo, Editar, Ver,
Receta) con el nombre de la receta, Ejecutar y Guardar, barra de iconos, panel izquierdo con buscador y las
herramientas por servidor (fichas que se arrastran al lienzo), el lienzo al centro, panel derecho de
propiedades (pestañas Receta y Parámetros) y barra de estado. Mis workflows, registrar, la carpeta y ejecutar
se abren en ventanas emergentes; mientras corre una receta, cada caja muestra su estado. Solo el esqueleto y
los estilos: la interaccion vive en static/js/workflow_editor.js (Drawflow vendorizado) y la API en
routes/workflow_editor.py."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui import templates
from atlasgeo_ai.views.webui.registry import view


def _item(icon: str, label: str, attrs: str) -> str:
    return f'<button {attrs}><span class="material-symbols-outlined">{icon}</span>{label}</button>'


def _menu(label: str, *items: str) -> str:
    return (f'<div class="wfa-menu"><button data-wfa-menu>{label}</button>'
            f'<div class="wfa-drop">{"".join(items)}</div></div>')


def _tb(icon: str, title: str, act: str, extra: str = "") -> str:
    return (f'<button class="wfa-tb" data-wfe-act="{act}" title="{title}">'
            f'<span class="material-symbols-outlined">{icon}</span>{extra}</button>')


_SEP = '<span class="wfa-sep"></span>'


def _build_menus_and_toolbar() -> dict[str, str]:
    """Construye los menús y la barra de herramientas para el editor de workflows."""
    archivo = _menu(
        "Archivo",
        _item("note_add", "Nueva receta", 'data-wfe-act="new"'),
        _item("folder_open", "Abrir…", 'data-wfe-act="openfile"'),
        _item("save", "Guardar", 'data-wfe-act="save"'),
        "<hr>",
        _item("list_alt", "Mis workflows…", 'data-modal-tpl="tpl-wf-list" data-modal-title="Mis workflows" data-modal-size="wide"'),
        _item("upload_file", "Registrar workflow…", 'data-modal-tpl="tpl-wf-register" data-modal-title="Registrar workflow"'),
        _item("folder_special", "Carpeta de workflows…",
              'data-modal-tpl="tpl-wf-folder" data-modal-title="Carpeta de workflows"'))
    editar = _menu(
        "Editar",
        _item("tune", "Configurar paso", 'data-wfe-act="config"'),
        _item("content_copy", "Duplicar paso", 'data-wfe-act="duplicate"'),
        _item("delete", "Eliminar paso", 'data-wfe-act="delete"'),
        "<hr>",
        _item("fact_check", "Validar receta", 'data-wfe-act="validate"'))
    ver = _menu(
        "Ver",
        _item("zoom_in", "Acercar", 'data-wfe-act="zoom_in"'),
        _item("zoom_out", "Alejar", 'data-wfe-act="zoom_out"'),
        _item("fit_screen", "Ajustar a la vista", 'data-wfe-act="fit"'),
        _item("crop_free", "Tamaño normal (100 %)", 'data-wfe-act="zoom_reset"'),
        "<hr>",
        _item("left_panel_open", "Panel de herramientas", 'data-wfe-act="left"'),
        _item("right_panel_open", "Panel de propiedades", 'data-wfe-act="right"'))
    receta = _menu(
        "Receta",
        _item("play_arrow", "Ejecutar…", 'data-wfe-act="run"'),
        _item("stop_circle", "Cancelar ejecución", 'data-wfe-act="cancel"'),
        "<hr>",
        _item("login", "Entradas", 'data-wfe-act="inputs"'),
        _item("logout", "Salidas", 'data-wfe-act="outputs"'),
        _item("report", "Problemas", 'data-wfe-act="problems"'))
    toolbar = "".join([
        _tb("left_panel_open", "Panel de herramientas", "left"),
        '<button class="wfa-tb wide" data-wfe-act="zoom_reset" title="Tamaño normal" id="wfe-zoom">100 %</button>',
        _tb("zoom_in", "Acercar", "zoom_in"), _tb("zoom_out", "Alejar", "zoom_out"),
        _tb("fit_screen", "Ajustar a la vista", "fit"), _SEP,
        _tb("tune", "Configurar paso", "config"), _tb("content_copy", "Duplicar paso", "duplicate"),
        _tb("delete", "Eliminar paso", "delete"),
        '<button class="wfa-tb" data-wfe-act="unlink" id="wfe-unlink" title="Eliminar conexión seleccionada (primero haz clic en la línea)" aria-label="Eliminar conexión seleccionada" disabled><span class="material-symbols-outlined">link_off</span></button>', _SEP,
        _tb("login", "Entradas", "inputs"), _tb("logout", "Salidas", "outputs"),
        _tb("report", "Problemas", "problems", '<span class="wfa-badge" id="wfe-nprob" hidden></span>'),
        _tb("fact_check", "Validar", "validate"), _SEP,
        _tb("play_arrow", "Ejecutar la receta", "run"), _tb("stop_circle", "Cancelar la ejecución", "cancel"),
        '<span class="wfa-spacer"></span>',
        _tb("right_panel_open", "Panel de propiedades", "right"),
    ])
    return {
        "menus": {
            "archivo": archivo,
            "editar": editar,
            "ver": ver,
            "receta": receta,
        },
        "toolbar": toolbar,
    }


@view("workflow_editor", "Workflows", "workflows", "Workflows",
      "Arma, guarda y ejecuta tus recetas de procesamiento (AtlasGeo, Metashape, QGIS, ArcGIS Pro, ENVI)", order=56)
def render(state: dict[str, Any]) -> str:
    menus_and_toolbar = _build_menus_and_toolbar()
    return templates.render_template(
        "views/workflow_editor.html",
        state=state,
        menus=menus_and_toolbar["menus"],
        toolbar=menus_and_toolbar["toolbar"],
    )