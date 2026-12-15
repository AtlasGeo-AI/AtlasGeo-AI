"""La pestaña Workflows como una aplicacion de dibujo (al estilo draw.io): barra de menus (Archivo, Editar, Ver,
Receta) con el nombre de la receta, Ejecutar y Guardar, barra de iconos, panel izquierdo con buscador y las
herramientas por servidor (fichas que se arrastran al lienzo), el lienzo al centro, panel derecho de
propiedades (pestañas Receta y Parámetros) y barra de estado. Mis workflows, registrar, la carpeta y ejecutar
se abren en ventanas emergentes; mientras corre una receta, cada caja muestra su estado. Solo el esqueleto y
los estilos: la interaccion vive en static/js/workflow_editor.js (Drawflow vendorizado) y la API en
routes/workflow_editor.py."""

from __future__ import annotations


def _item(icon: str, label: str, attrs: str) -> str:
    return f'<button {attrs}><span class="material-symbols-outlined">{icon}</span>{label}</button>'


def _menu(label: str, *items: str) -> str:
    return (f'<div class="wfa-menu"><button data-wfa-menu>{label}</button>'
            f'<div class="wfa-drop">{"".join(items)}</div></div>')


def _tb(icon: str, title: str, act: str, extra: str = "") -> str:
    return (f'<button class="wfa-tb" data-wfe-act="{act}" title="{title}">'
            f'<span class="material-symbols-outlined">{icon}</span>{extra}</button>')


_SEP = '<span class="wfa-sep"></span>'


def editor_html(templates: str = "") -> str:
    """La aplicacion de workflows. `templates`: las <template> de las ventanas que abre el menu Archivo (mis
    workflows, registrar, carpeta), que arma la vista con los datos del estado."""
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
    return f"""
<div class="wfa" id="wfe-root">
  <div class="wfa-menubar">
    <span class="material-symbols-outlined wfa-logo">account_tree</span>
    <span class="wfa-title" id="wfe-title">Receta sin título</span>
    {archivo}{editar}{ver}{receta}
    <span class="wfa-spacer"></span>
    <button class="ghost sm" data-wfe-act="run"><span class="material-symbols-outlined">play_arrow</span> Ejecutar</button>
    <button class="primary sm" data-wfe-act="save"><span class="material-symbols-outlined">save</span> Guardar</button>
  </div>
  <div class="wfa-toolbar">{toolbar}</div>
  <div class="wfa-body" id="wfe-body">
    <div class="wfa-left" id="wfe-pal">
      <label class="wfa-search"><input id="wfe-search" placeholder="Buscar herramienta…">
        <span class="material-symbols-outlined">search</span></label>
      <div class="wfa-left-list" id="wfe-palette"></div>
    </div>
    <div class="wfa-canvas" id="wfe-canvas" title="Usa la rueda del mouse para acercar o alejar">
      <div id="wfe-drawflow"></div>
      <div class="wfe-empty" id="wfe-empty">Arrastra una herramienta del panel izquierdo (o haz clic en ella).<br>
        Une la salida de una caja con la entrada de otra para usar su resultado.</div>
      <div class="wfe-menu" id="wfe-menu" hidden>
        <button data-wfe-menu="config"><span class="material-symbols-outlined">tune</span>Configurar</button>
        <button data-wfe-menu="resume"><span class="material-symbols-outlined">resume</span>Retomar desde aquí</button>
        <button data-wfe-menu="duplicate"><span class="material-symbols-outlined">content_copy</span>Duplicar</button>
        <button data-wfe-menu="delete" class="danger"><span class="material-symbols-outlined">delete</span>Eliminar</button>
      </div>
    </div>
    <div class="wfa-right wfe-props" id="wfe-right">
      <div class="wfa-ptabs"><button class="on" data-ptab="recipe">Receta</button><button data-ptab="step">Parámetros</button></div>
      <div class="wfa-pane" data-pane="recipe">
        <div><label for="wfe-name">Nombre</label><input id="wfe-name" maxlength="60" placeholder="Nombre de la receta"></div>
        <div><label for="wfe-desc">Descripción</label><input id="wfe-desc" maxlength="300" placeholder="Qué hace"></div>
        <details class="wfa-sec" id="wfe-sec-inputs" open><summary>Datos que se piden al ejecutar</summary><div id="wfe-inputs"></div></details>
        <details class="wfa-sec" id="wfe-sec-outputs" open><summary>Salidas</summary><div id="wfe-outputs"></div></details>
        <details class="wfa-sec" id="wfe-sec-problems" open><summary>Problemas</summary><div id="wfe-problems"></div></details>
        <details class="wfa-sec" id="wfe-sec-run" open><summary>Última corrida</summary><div id="wfe-run"></div></details>
      </div>
      <div class="wfa-pane" data-pane="step" hidden><div id="wfe-props" style="display:grid;gap:10px"></div></div>
    </div>
  </div>
  <div class="wfa-status"><span id="wfe-status">Cargando herramientas…</span><span id="wfe-folder"></span>
    <span id="wfe-count"></span></div>
</div>
{templates}
"""
