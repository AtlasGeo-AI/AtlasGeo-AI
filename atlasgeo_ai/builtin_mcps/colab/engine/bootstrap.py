# ==============================================================================
# SCRIPT_ID: colab_bootstrap
# DESCRIPTION: Codigo que AtlasGeo ejecuta en cada kernel nuevo de Colab antes que el del usuario: carpeta de
#   trabajo, graficos en linea, secretos de Colab leidos de variables de entorno (fuera de la interfaz web
#   `google.colab.userdata.get` se queda esperando y rompe geemap), widgets (ipywidgets, ipyleaflet, geemap.Map)
#   mostrados como HTML embebido con su estado y Earth Engine inicializado con un token de acceso temporal de la
#   sesion GEE local (nunca la credencial de refresco). No queda en el historial del usuario.
# INPUTS: {"ee_token": "token de acceso de 1 h", "project": "proyecto de Google Cloud"}
# OUTPUTS: {"str": "codigo Python para el kernel"}
# DEPENDENCIES: [stdlib; earthengine-api solo en el proceso que pide el token]
# EPSG_TARGET: n/a
# ==============================================================================
"""Preparacion del kernel de Colab."""

from __future__ import annotations

import logging
from string import Template
from typing import Any

from atlasgeo_ai.builtin_mcps.colab.engine.outputs import WIDGET_MIME
from atlasgeo_ai.builtin_mcps.colab.engine.settings import WORKDIR
from atlasgeo_ai.tools import gee_auth

log = logging.getLogger(__name__)

EE_REFRESH_S = 45 * 60              # el token de acceso dura 1 h: se renueva antes
WIDGET_VIEW_VERSION = (2, 0)        # version del esquema widget-view+json que escribe ipywidgets 7
WIDGET_TEXT_CHARS = 110             # texto plano de respaldo del widget (repr recortado)

# Fuera de la interfaz de Colab nadie dibuja un widget a partir de sus mensajes `comm`: cada widget se publica tambien
# como HTML autonomo (estado embebido + gestor de widgets desde la CDN). Se ve y se maneja en la pestaña (zoom, capas,
# controles enlazados en el navegador), pero no ejecuta callbacks de Python.
WIDGETS_SETUP = Template("""
try:
    import ipywidgets as _atlas_widgets
    from ipywidgets import embed as _atlas_embed

    def _atlas_widget_html(widget):
        try:
            return ('<!DOCTYPE html><html><head><meta charset="utf-8"></head><body style="margin:0">'
                    + _atlas_embed.embed_snippet(views=[widget]) + '</body></html>')
        except Exception:
            return None

    if hasattr(_atlas_widgets.Widget, '_repr_mimebundle_'):          # ipywidgets 8
        _atlas_widget_repr = _atlas_widgets.Widget._repr_mimebundle_

        def _atlas_repr_mimebundle_(self, **kwargs):
            bundle = _atlas_widget_repr(self, **kwargs)
            data, meta = bundle if isinstance(bundle, tuple) else (bundle, None)
            html = _atlas_widget_html(self) if data else None
            if html:
                data = {**data, 'text/html': html}
            return (data, meta) if meta is not None else data

        _atlas_widgets.Widget._repr_mimebundle_ = _atlas_repr_mimebundle_
    else:                                                              # ipywidgets 7 (el de Colab)
        from IPython.display import display as _atlas_display
        _atlas_widget_show = _atlas_widgets.Widget._ipython_display_

        def _atlas_ipython_display_(self, **kwargs):
            html = _atlas_widget_html(self) if getattr(self, '_view_name', None) is not None else None
            if html is None:
                return _atlas_widget_show(self, **kwargs)
            _atlas_display({'text/plain': repr(self)[:$text_chars], 'text/html': html,
                            '$widget_mime': {
                                'version_major': $version_major, 'version_minor': $version_minor,
                                'model_id': self._model_id}}, raw=True)

        _atlas_widgets.Widget._ipython_display_ = _atlas_ipython_display_
except Exception:
    pass
""").substitute(widget_mime=WIDGET_MIME, text_chars=WIDGET_TEXT_CHARS, version_major=WIDGET_VIEW_VERSION[0],
                version_minor=WIDGET_VIEW_VERSION[1])

KERNEL_SETUP = f"""
import os as _os
_os.makedirs({WORKDIR!r}, exist_ok=True)
_os.chdir({WORKDIR!r})
try:
    get_ipython().run_line_magic('matplotlib', 'inline')
except Exception:
    pass
try:
    from google.colab import userdata as _atlas_userdata
    _atlas_userdata.get = lambda key, *args, **kwargs: _os.environ.get(key)
except Exception:
    pass
""" + WIDGETS_SETUP

_EE_INIT = """
import ee as _atlas_ee
import google.oauth2.credentials as _atlas_gcred
_atlas_ee.Initialize(credentials=_atlas_gcred.Credentials({token!r}), project={project!r})
del _atlas_gcred
"""


def ee_init_code(token: str, project: str) -> str:
    return _EE_INIT.format(token=token, project=project)


def local_ee_token() -> tuple[str, str] | None:
    """(token de acceso, proyecto) de la sesion de Earth Engine de este equipo, o None si GEE no esta listo.

    Solo viaja a la maquina el token de acceso (1 h); la credencial de refresco se queda en el equipo."""
    project = gee_auth.project_id()
    if not (gee_auth.installed() and gee_auth.credentials_path().is_file() and project):
        return None
    try:
        import ee
        from google.auth.transport.requests import Request

        creds: Any = ee.data.get_persistent_credentials()
        creds.refresh(Request())
    except Exception as exc:  # noqa: BLE001 - sin sesion GEE valida, Colab funciona igual sin `ee`
        log.warning("no se pudo obtener el token de Earth Engine para Colab: %s", exc)
        return None
    return str(creds.token), project
