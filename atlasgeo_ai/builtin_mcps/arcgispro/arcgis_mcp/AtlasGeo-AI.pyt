# -*- coding: utf-8 -*-
"""Parte de AtlasGeo AI -- caja de herramientas "AtlasGeo-AI" de ArcGIS Pro (alias ``atlasgeoai``).

AtlasGeo la copia a ``<perfil AtlasGeo>/tools/arcgispro/`` y carga como herramientas los ``.py`` de esa carpeta:
cada uno define UNA clase con el mismo nombre que el archivo, con ``getParameterInfo`` y ``execute`` (la forma de
una herramienta de una caja de Python). Se ejecutan como ``arcpy.atlasgeoai.<nombre>(...)``. Un archivo roto se
salta (``ERRORS``) sin tumbar la caja. El worker de AtlasGeo usa ``load_tools`` para validar una tool nueva.
"""

import importlib.util
import inspect
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REQUIRED_METHODS = ("getParameterInfo", "execute")


def load_tool(path):
    """(clase, None) si el archivo define una herramienta valida; (None, motivo) si no."""
    keep_bytecode = sys.dont_write_bytecode
    sys.dont_write_bytecode = True        # sin __pycache__ dentro de la carpeta de tools del usuario
    try:
        spec = importlib.util.spec_from_file_location("atlasgeoai_tool_" + path.stem, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001 - un archivo roto se informa, no rompe la caja
        return None, "no se pudo importar: {}: {}".format(type(exc).__name__, exc)
    finally:
        sys.dont_write_bytecode = keep_bytecode
    tool = getattr(module, path.stem, None)
    if not inspect.isclass(tool):
        return None, "debe definir una clase llamada como el archivo: {}".format(path.stem)
    missing = [m for m in REQUIRED_METHODS if not callable(getattr(tool, m, None))]
    if missing:
        return None, "a la clase {} le falta: {}".format(path.stem, ", ".join(missing))
    _group_as_toolset(tool)
    return tool, None


def _group_as_toolset(tool):
    """`group` de la tool -> conjunto de herramientas de la caja (`category` de Pro). La plantilla lo pone en
    __init__ (self.group): Pro lee la categoria de la instancia, asi que se copia al crearla."""
    group = getattr(tool, "group", "")
    if group and not getattr(tool, "category", None):
        tool.category = group.strip()
    init = tool.__init__

    def __init__(self, *args, **kwargs):
        init(self, *args, **kwargs)
        own = getattr(self, "group", "")
        if own and not getattr(self, "category", None):
            self.category = own.strip()

    tool.__init__ = __init__


def load_tools(folder):
    """Herramientas validas de la carpeta y los archivos con error: ([clases], {archivo: motivo})."""
    tools, errors = [], {}
    for path in sorted(Path(folder).glob("*.py")):
        tool, error = load_tool(path)
        if error:
            errors[path.name] = error
        else:
            tools.append(tool)
    return tools, errors


TOOLS, ERRORS = load_tools(HERE)
# arcpy busca cada herramienta de la lista por su nombre entre los globales de la caja.
globals().update({tool.__name__: tool for tool in TOOLS})


class Toolbox(object):
    def __init__(self):
        self.label = "AtlasGeo-AI"
        self.alias = "atlasgeoai"
        self.description = "Tools reutilizables creadas por AtlasGeo AI."
        self.tools = list(TOOLS)
